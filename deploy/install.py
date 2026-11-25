#!/usr/bin/env python3
"""Install a fresh Linux/systemd Agent Work service with private Tailscale access.

Run --check-only first. Existing installations are never overwritten.
"""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import pwd
import grp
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
SPEC = importlib.util.spec_from_file_location('provision_local', SOURCE / 'scripts/provision-local.py')
PROVISION = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PROVISION)
LAYOUT = {
    'binary': Path('/usr/local/bin/agent-work-server'),
    'cli': Path('/usr/local/bin/agent-work'),
    'library': Path('/usr/local/lib/agent-work'),
    'shared': Path('/usr/local/share/agent-work'),
    'config': Path('/etc/agent-work'),
    'state': Path('/var/lib/agent-work'),
    'unit': Path('/etc/systemd/system/agent-work.service'),
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def run(command):
    result = subprocess.run([str(value) for value in command], cwd='/',
                            capture_output=True, text=True, timeout=60)
    if result.returncode:
        # Commands receive paths/metadata only, never bearer credentials.
        raise RuntimeError(f'{command[0]} failed: {result.stderr[-2000:]}')
    return result.stdout.strip()


def preflight(args):
    require(sys.platform.startswith('linux'), 'Linux with systemd is required')
    require(re.fullmatch(r'[0-9a-f]{40}', args.expected_commit), 'expected commit must be a full Git SHA')
    require(re.fullmatch(r'[0-9a-f]{64}', args.binary_sha256), 'binary SHA256 must be 64 lowercase hex digits')
    require(1024 <= args.listen_port <= 65535, 'listen port must be between 1024 and 65535')
    for command in ('git', 'useradd', 'runuser', 'systemctl', 'systemd-analyze', 'tailscale'):
        require(shutil.which(command), f'Required command is missing: {command}')
    git = ['git', '-c', f'safe.directory={SOURCE}', '-C', SOURCE]
    require(run([*git, 'rev-parse', 'HEAD']) == args.expected_commit, 'Repository commit differs from --expected-commit')
    require(not run([*git, 'status', '--porcelain']), 'Commit or preserve working tree changes before installation')
    binary = SOURCE / 'target/release/agent-work-server'
    require(hashlib.sha256(binary.read_bytes()).hexdigest() == args.binary_sha256, 'Release binary SHA256 differs')
    url = PROVISION.validate_url(args.url)
    require(url.scheme == 'https', 'System installation requires a private HTTPS URL')
    port = url.port or 443
    require(port != args.listen_port, 'HTTPS and backend ports must differ')
    sessions = PROVISION.load_sessions(args.sessions_file)
    operator = pwd.getpwnam(args.client_user)
    require(operator.pw_uid != 0, '--client-user must be an ordinary user')
    home = Path(operator.pw_dir)
    require(home.is_absolute() and home.is_dir(), 'Client user must have an existing absolute home directory')
    client_dir = home / '.config/agent-work'
    links = [home / '.agents/skills/agent-work', home / '.claude/skills/agent-work'] if args.install_skills else []
    for path in [*LAYOUT.values(), client_dir, *links]:
        require(not path.exists() and not path.is_symlink(), f'Existing installation path: {path}; inspect it instead of reinstalling')
    for lookup in (pwd.getpwnam, grp.getgrnam):
        try:
            lookup('agent-work')
        except KeyError:
            continue
        raise ValueError('agent-work account/group already exists; inspect the existing installation')
    require(run(['systemctl', 'show', '--property=LoadState', '--value', 'agent-work.service']) == 'not-found',
            'An agent-work system service already exists')
    # The backend owns a host socket; Tailscale owns the HTTPS listener. Its
    # availability is checked against Serve below (including privileged 443).
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', args.listen_port))
    tailscale = json.loads(run(['tailscale', 'status', '--json']))
    require(tailscale.get('BackendState') == 'Running', 'Tailscale must be running and authenticated')
    require(url.hostname == tailscale.get('Self', {}).get('DNSName', '').rstrip('.'),
            '--url hostname must match this machine\'s Tailscale DNS name')
    before = json.loads(run(['tailscale', 'serve', 'status', '--json']) or '{}')
    require(str(port) not in before.get('TCP', {}), 'HTTPS port already has a Tailscale mapping')
    return operator, client_dir, links, sessions, port, before


def write(path, contents, mode=0o600, owner=None):
    descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, mode)
    with os.fdopen(descriptor, 'w') as handle:
        handle.write(contents)
    os.chmod(path, mode)
    if owner:
        os.chown(path, owner.pw_uid, owner.pw_gid)


def directory(path, mode, owner=None):
    path.mkdir(mode=mode, exist_ok=False)
    os.chmod(path, mode)
    if owner:
        os.chown(path, owner.pw_uid, owner.pw_gid)


def user_parents(path, owner):
    if path.is_dir():
        return
    user_parents(path.parent, owner)
    directory(path, 0o755, owner)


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
    operator, client_dir, links, sessions, https_port, before = prepared
    os.umask(0o077)
    # Reuse the same provisioning code as local installs. Credentials exist only
    # in private files; no ticket, project or chat identity is invented here.
    with tempfile.TemporaryDirectory(prefix='agent-work-install-') as temporary:
        bundle = Path(temporary) / 'bundle'
        manifest = PROVISION.provision(bundle, LAYOUT['state'] / 'work.sqlite', sessions,
                                       args.url, args.listen_port)
        run(['useradd', '--system', '--user-group', '--home-dir', LAYOUT['state'],
             '--shell', '/usr/sbin/nologin', 'agent-work'])
        service = pwd.getpwnam('agent-work')
        directory(LAYOUT['config'], 0o750)
        os.chown(LAYOUT['config'], 0, service.pw_gid)
        directory(LAYOUT['state'], 0o700, service)
        directory(LAYOUT['library'], 0o755)
        directory(LAYOUT['shared'], 0o755)
        user_parents(client_dir.parent, operator)
        directory(client_dir, 0o700, operator)
        directory(client_dir / 'sessions', 0o700, operator)
        for item in manifest:
            write(client_dir / 'sessions' / item['client_file'],
                  (bundle / item['client_file']).read_text(), owner=operator)
        write(client_dir / 'sessions.json', json.dumps(manifest, indent=2) + '\n', owner=operator)
        write(LAYOUT['config'] / 'server.toml', (bundle / 'server.toml').read_text(), 0o640)
        os.chown(LAYOUT['config'] / 'server.toml', 0, service.pw_gid)
        shutil.copyfile(SOURCE / 'target/release/agent-work-server', LAYOUT['binary'])
        LAYOUT['binary'].chmod(0o755)
        shutil.copyfile(SOURCE / 'client/agent_work.py', LAYOUT['library'] / 'agent_work.py')
        (LAYOUT['library'] / 'agent_work.py').chmod(0o644)
        write(LAYOUT['cli'], '#!/usr/bin/python3\nimport sys\nsys.path.insert(0, "/usr/local/lib/agent-work")\nfrom agent_work import main\nraise SystemExit(main())\n', 0o755)
        directory(LAYOUT['shared'] / 'skill', 0o755)
        directory(LAYOUT['shared'] / 'skill/agent-work', 0o755)
        shutil.copyfile(SOURCE / 'skill/agent-work/SKILL.md', LAYOUT['shared'] / 'skill/agent-work/SKILL.md')
        (LAYOUT['shared'] / 'skill/agent-work/SKILL.md').chmod(0o644)
        for link in links:
            user_parents(link.parent, operator)
            link.symlink_to(LAYOUT['shared'] / 'skill/agent-work', target_is_directory=True)
            os.lchown(link, operator.pw_uid, operator.pw_gid)
        shutil.copyfile(SOURCE / 'deploy/agent-work.service', LAYOUT['unit'])
        LAYOUT['unit'].chmod(0o644)
        run(['runuser', '-u', 'agent-work', '--', LAYOUT['binary'], 'init', '--database', LAYOUT['state'] / 'work.sqlite'])
        (LAYOUT['state'] / 'work.sqlite').chmod(0o600)
        run(['runuser', '-u', 'agent-work', '--', LAYOUT['binary'], 'check', '--config', LAYOUT['config'] / 'server.toml'])
        run(['systemd-analyze', 'verify', LAYOUT['unit']])
        run(['systemctl', 'daemon-reload'])
        run(['systemctl', 'enable', '--now', 'agent-work'])
        token = json.loads((bundle / manifest[0]['client_file']).read_text())['token']
        loopback = f'http://127.0.0.1:{args.listen_port}'
        wait_ready(loopback, token)
        require(health(loopback)[0] == 401, 'Unauthenticated backend request was not rejected')
        run(['tailscale', 'serve', '--bg', f'--https={https_port}', '--yes', loopback])
        after = json.loads(run(['tailscale', 'serve', 'status', '--json']))
        for section, entries in before.items():
            require(all(after.get(section, {}).get(key) == value for key, value in entries.items()),
                    'An existing Tailscale mapping changed; inspect Serve configuration')
        wait_ready(args.url.rstrip('/'), token)
        require(health(args.url.rstrip('/'))[0] == 401, 'Unauthenticated HTTPS request was not rejected')
        run(['systemctl', 'restart', 'agent-work'])
        wait_ready(loopback, token)
        require(run(['systemctl', 'is-active', 'agent-work']) == 'active', 'Service is not active')
        report = {'host': socket.gethostname(), 'commit': args.expected_commit,
                  'binary_sha256': args.binary_sha256, 'url': args.url.rstrip('/'),
                  'service': 'agent-work.service', 'authenticated_https': True,
                  'unauthenticated_status': 401, 'restart_checked': True,
                  'existing_tailscale_mappings_preserved': True,
                  'session_directory': str(client_dir / 'sessions'),
                  'skills': [str(path) for path in links]}
        write(LAYOUT['state'] / 'deployment.json', json.dumps(report, indent=2) + '\n')
        print(json.dumps(report, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sessions-file', required=True, type=Path, help='JSON specifications, never generated bearer tokens')
    parser.add_argument('--client-user', required=True, help='Local owner of the private client configs')
    parser.add_argument('--url', required=True, help='This host\'s https://NODE.TAILNET.ts.net:PORT URL')
    parser.add_argument('--listen-port', type=int, default=8790)
    parser.add_argument('--expected-commit', required=True)
    parser.add_argument('--binary-sha256', required=True)
    parser.add_argument('--install-skills', action='store_true', help='Link shared skill into the client user\'s Codex and Claude skill directories')
    parser.add_argument('--check-only', action='store_true', help='Validate prerequisites without creating accounts, credentials, or files')
    args = parser.parse_args()
    if not args.check_only:
        require(os.geteuid() == 0, 'Installation requires sudo; --check-only does not')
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
        print('Existing data is never overwritten. If installation started, inspect partial state before retrying.', file=sys.stderr)
        sys.exit(1)
