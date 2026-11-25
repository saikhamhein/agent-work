#!/usr/bin/env python3
"""Install or update the current user's Agent Work service, without sudo.

Run --check-only first. Updates preserve the database and machine credentials.
"""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

SOURCE = Path(__file__).resolve().parents[1]
USER_DIRECTORY = Path.home()

def load_module(name, path):
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module

PROVISION = load_module('provision_local', SOURCE / 'scripts/provision-local.py')
CLIENT = load_module('install_client', SOURCE / 'deploy/install-client.py')
HELPERS = load_module('deployment_helpers', SOURCE / 'deploy/_helpers.py')
run = HELPERS.run
LAYOUT = {
    'binary': USER_DIRECTORY / '.local/bin/agent-work-server',
    'config': USER_DIRECTORY / '.config/agent-work',
    'state': USER_DIRECTORY / '.local/share/agent-work',
    'unit': USER_DIRECTORY / '.config/systemd/user/agent-work.service',
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def mapping_matches(configuration, hostname, port, backend):
    return (configuration.get('TCP', {}).get(str(port)) == {'HTTPS': True}
            and configuration.get('Web', {}).get(f'{hostname}:{port}', {}).get('Handlers', {})
            == {'/': {'Proxy': backend}})


def preflight(args):
    require(sys.platform.startswith('linux'), 'Linux with systemd is required')
    require(os.geteuid() != 0, 'Run as your ordinary user without sudo')
    require(re.fullmatch(r'[0-9a-f]{40}', args.expected_commit), 'expected commit must be a full Git SHA')
    require(re.fullmatch(r'[0-9a-f]{64}', args.binary_sha256), 'binary SHA256 must be 64 lowercase hex digits')
    require(not (args.update and args.use_existing_database), '--update and --use-existing-database cannot be combined')
    for command in ('git', 'systemctl', 'systemd-analyze', 'tailscale'):
        require(shutil.which(command), f'Required command is missing: {command}')
    git = ['git', '-C', SOURCE]
    require(run([*git, 'rev-parse', 'HEAD']) == args.expected_commit, 'Repository commit differs from --expected-commit')
    require(not run([*git, 'status', '--porcelain']), 'Commit or preserve working tree changes before installation')
    binary = SOURCE / 'target/release/agent-work-server'
    require(hashlib.sha256(binary.read_bytes()).hexdigest() == args.binary_sha256, 'Release binary SHA256 differs')
    database = LAYOUT['state'] / 'work.sqlite'
    machines = None
    legacy_files = []
    if args.update:
        require(args.machines_file is None, '--update reuses existing machine credentials; omit --machines-file')
        for path in (LAYOUT['binary'], LAYOUT['unit'], LAYOUT['config'] / 'server.toml',
                     LAYOUT['config'] / 'client.json', database):
            require(path.is_file() and not path.is_symlink(), f'Missing or unsafe existing installation file: {path}')
        client = json.loads((LAYOUT['config'] / 'client.json').read_text())
        address = client['url']
        require(args.url is None or args.url.rstrip('/') == address.rstrip('/'), '--update preserves the existing URL')
        text = (LAYOUT['config'] / 'server.toml').read_text()
        listen = re.search(r'^listen\s*=\s*"127\.0\.0\.1:(\d+)"\s*$', text, re.MULTILINE)
        require(listen, 'Existing server listen address must be loopback IPv4')
        listen_port = int(listen.group(1))
        stored_database = re.search(r'^database\s*=\s*(".*")\s*$', text, re.MULTILINE)
        require(stored_database and Path(json.loads(stored_database.group(1))) == database,
                'Existing server configuration must use the user database path')
        require(args.listen_port is None or args.listen_port == listen_port, '--update preserves the backend port')
        HELPERS.fingerprint(database)
        run([binary, 'check', '--config', LAYOUT['config'] / 'server.toml'])
    else:
        require(args.machines_file is not None and args.url is not None, 'Fresh installs require --machines-file and --url')
        address = args.url
        listen_port = args.listen_port if args.listen_port is not None else 8790
        require(1024 <= listen_port <= 65535, 'listen port must be between 1024 and 65535')
        machines = PROVISION.load_machines(args.machines_file)
        require(any(item['machine'] == socket.gethostname() for item in machines), 'machines file must include this server hostname')
        for path in (LAYOUT['binary'], LAYOUT['unit']):
            require(not path.exists() and not path.is_symlink(), f'Existing installation path: {path}; use --update for an installed user service')
        if LAYOUT['config'].exists() or LAYOUT['config'].is_symlink():
            require(args.use_existing_database and LAYOUT['config'].is_dir() and not LAYOUT['config'].is_symlink(),
                    'Existing installation path: ' + str(LAYOUT['config']))
            require({path.name for path in LAYOUT['config'].iterdir()} == {'sessions', 'sessions.json'},
                    'Database adoption permits only the known legacy session configuration')
            legacy_directory = LAYOUT['config'] / 'sessions'
            legacy_manifest = LAYOUT['config'] / 'sessions.json'
            require(legacy_directory.is_dir() and not legacy_directory.is_symlink()
                    and legacy_manifest.is_file() and not legacy_manifest.is_symlink(),
                    'Unsafe legacy session configuration')
            legacy_files = list(legacy_directory.iterdir())
            require(all(path.is_file() and not path.is_symlink() and path.suffix == '.json' for path in legacy_files),
                    'Unexpected legacy session credential contents')
            legacy_files.append(legacy_manifest)
        if args.use_existing_database:
            require(database.is_file() and not database.is_symlink(), 'Moved database is missing or unsafe')
            require(database.stat().st_uid == os.geteuid(), 'Moved database must belong to the current user')
            require(all(path.name in ('work.sqlite', 'work.sqlite-wal', 'work.sqlite-shm', 'backups') for path in LAYOUT['state'].iterdir()),
                    'Database adoption permits only the moved SQLite database and backups directory')
            backups = LAYOUT['state'] / 'backups'
            require(not (backups.exists() or backups.is_symlink()) or (backups.is_dir() and not backups.is_symlink() and backups.stat().st_uid == os.geteuid()),
                    'Migration backups must be a directory owned by the current user')
            HELPERS.fingerprint(database)
        else:
            require(not database.exists() and not database.is_symlink(), 'Existing database requires --use-existing-database')
        require(run(['systemctl', '--user', 'show', '--property=LoadState', '--value', 'agent-work.service']) == 'not-found',
                'An agent-work user service already exists; use --update')
        with socket.socket() as probe:
            probe.bind(('127.0.0.1', listen_port))
    require(1024 <= listen_port <= 65535, 'listen port must be between 1024 and 65535')
    url = PROVISION.validate_url(address)
    require(url.scheme == 'https', 'User service installation requires a private HTTPS URL')
    https_port = url.port or 443
    require(https_port != listen_port, 'HTTPS and backend ports must differ')
    tailscale = json.loads(run(['tailscale', 'status', '--json']))
    require(tailscale.get('BackendState') == 'Running', 'Tailscale must be running and authenticated')
    hostname = tailscale.get('Self', {}).get('DNSName', '').rstrip('.')
    require(url.hostname == hostname, '--url hostname must match this machine\'s Tailscale DNS name')
    before = json.loads(run(['tailscale', 'serve', 'status', '--json']) or '{}')
    backend = f'http://127.0.0.1:{listen_port}'
    mapped = mapping_matches(before, hostname, https_port, backend)
    require(str(https_port) not in before.get('TCP', {}) or mapped, 'HTTPS port already has a different Tailscale mapping')
    require(f'{hostname}:{https_port}' not in before.get('Web', {}) or mapped, 'HTTPS endpoint already has a different Tailscale mapping')
    CLIENT.install_client(USER_DIRECTORY, check_only=True, update=True)
    return {'machines': machines, 'address': address.rstrip('/'), 'listen_port': listen_port,
            'https_port': https_port, 'before': before, 'mapped': mapped, 'backend': backend, 'legacy_files': legacy_files}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, new_url):
        return None


def health(address, token=None):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    headers = {'Authorization': 'Bearer ' + token} if token else {}
    request = urllib.request.Request(address + '/v1/health', headers=headers)
    try:
        with opener.open(request, timeout=5) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        with error:
            return error.code, None


def wait_ready(address, token):
    for attempt in range(20):
        try:
            if health(address, token) == (200, {'status': 'ok', 'api_version': 1}):
                return
        except (OSError, urllib.error.URLError):
            pass
        time.sleep(0.2)
    raise RuntimeError('Service did not become ready: ' + address)


def install(args, prepared):
    os.umask(0o077)
    for path, mode in ((LAYOUT['binary'].parent, 0o755), (LAYOUT['state'], 0o700),
                       (LAYOUT['unit'].parent, 0o755)):
        path.mkdir(parents=True, exist_ok=True, mode=mode)
    if not args.update:
        LAYOUT['config'].mkdir(parents=True, exist_ok=bool(prepared['legacy_files']), mode=0o700)
        LAYOUT['config'].chmod(0o700)
        (LAYOUT['config'] / 'machines').mkdir(mode=0o700)
        with tempfile.TemporaryDirectory(prefix='agent-work-install-') as temporary:
            bundle = Path(temporary) / 'bundle'
            manifest = PROVISION.provision(bundle, LAYOUT['state'] / 'work.sqlite', prepared['machines'],
                                           prepared['address'], prepared['listen_port'])
            for item in manifest:
                HELPERS.replace(LAYOUT['config'] / 'machines' / item['client_file'],
                                (bundle / item['client_file']).read_bytes(), 0o600)
            local = next(item for item in manifest if item['machine'] == socket.gethostname())
            for name, contents in (('client.json', (bundle / local['client_file']).read_bytes()),
                                   ('server.toml', (bundle / 'server.toml').read_bytes()),
                                   ('machines.json', (bundle / 'machines.json').read_bytes())):
                HELPERS.replace(LAYOUT['config'] / name, contents, 0o600)
    CLIENT.install_client(USER_DIRECTORY, update=True)
    HELPERS.replace(LAYOUT['binary'], (SOURCE / 'target/release/agent-work-server').read_bytes(), 0o755)
    HELPERS.replace(LAYOUT['unit'], (SOURCE / 'deploy/agent-work.service').read_bytes(), 0o644)
    database = LAYOUT['state'] / 'work.sqlite'
    if not args.update and not args.use_existing_database:
        run([LAYOUT['binary'], 'init', '--database', database])
    database.chmod(0o600)
    run([LAYOUT['binary'], 'check', '--config', LAYOUT['config'] / 'server.toml'])
    runtime_directory = os.environ.get('XDG_RUNTIME_DIR') or f'/run/user/{os.geteuid()}'
    run(['env', 'XDG_RUNTIME_DIR=' + runtime_directory, 'systemd-analyze', '--user', 'verify', LAYOUT['unit']])
    run(['systemctl', '--user', 'daemon-reload'])
    run(['systemctl', '--user', 'enable', '--now', 'agent-work.service'])
    if args.update:
        run(['systemctl', '--user', 'restart', 'agent-work.service'])
    token = json.loads((LAYOUT['config'] / 'client.json').read_text())['token']
    wait_ready(prepared['backend'], token)
    require(health(prepared['backend'])[0] == 401, 'Unauthenticated backend request was not rejected')
    if not prepared['mapped']:
        run(['tailscale', 'serve', '--bg', f"--https={prepared['https_port']}", '--yes', prepared['backend']])
    after = json.loads(run(['tailscale', 'serve', 'status', '--json']))
    for section, entries in prepared['before'].items():
        require(all(after.get(section, {}).get(key) == value for key, value in entries.items()),
                'An existing Tailscale mapping changed; inspect Serve configuration')
    wait_ready(prepared['address'], token)
    require(health(prepared['address'])[0] == 401, 'Unauthenticated HTTPS request was not rejected')
    run(['systemctl', '--user', 'restart', 'agent-work.service'])
    wait_ready(prepared['backend'], token)
    require(run(['systemctl', '--user', 'is-active', 'agent-work.service']) == 'active', 'User service is not active')
    # Legacy chat tokens are retired only after the new machine-auth service and HTTPS endpoint pass checks.
    for path in prepared['legacy_files']:
        path.unlink()
    if prepared['legacy_files']:
        (LAYOUT['config'] / 'sessions').rmdir()
    report = {'host': socket.gethostname(), 'commit': args.expected_commit, 'binary_sha256': args.binary_sha256,
              'url': prepared['address'], 'service': 'agent-work.service', 'service_scope': 'user',
              'authenticated_https': True, 'unauthenticated_status': 401, 'restart_checked': True,
              'existing_tailscale_mappings_preserved': True, 'machine_config': str(LAYOUT['config'] / 'client.json')}
    HELPERS.replace(LAYOUT['state'] / 'deployment.json', (json.dumps(report, indent=2) + '\n').encode(), 0o600)
    print(json.dumps(report, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--machines-file', type=Path, help='Fresh-install machine specifications, without generated tokens')
    parser.add_argument('--url', help='Fresh-install https://NODE.TAILNET.ts.net:PORT URL')
    parser.add_argument('--listen-port', type=int, help='Fresh-install backend port, default 8790')
    parser.add_argument('--expected-commit', required=True)
    parser.add_argument('--binary-sha256', required=True)
    parser.add_argument('--use-existing-database', action='store_true', help='Adopt the database moved into the user state directory')
    parser.add_argument('--update', action='store_true', help='Update the server, CLI and skill while preserving credentials and database')
    parser.add_argument('--check-only', action='store_true', help='Validate prerequisites without changing installation files or services')
    args = parser.parse_args()
    prepared = preflight(args)
    if args.check_only:
        print('Preflight passed. No installation files, credentials, accounts or services were created.')
    else:
        install(args, prepared)


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.TimeoutExpired) as error:
        print(f'Installation stopped: {error}', file=sys.stderr)
        print('If installation started, inspect partial state before retrying. Existing credentials and database are preserved by --update.', file=sys.stderr)
        sys.exit(1)
