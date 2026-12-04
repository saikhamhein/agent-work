#!/usr/bin/env python3
"""Back up, migrate and replace an existing Agent Work user service safely.

Requires a clean pinned checkout and a previously registered local session.
Does not install clients, edit credentials, units or Tailscale mappings.
"""
import argparse
import contextlib
import datetime
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

SOURCE = Path(__file__).resolve().parents[1]
HOME = Path.home()
LAYOUT = {'binary': HOME / '.local/bin/agent-work-server',
          'config': HOME / '.config/agent-work',
          'state': HOME / '.local/share/agent-work',
          'unit': HOME / '.config/systemd/user/agent-work.service'}
SERVICE = 'agent-work.service'
spec = importlib.util.spec_from_file_location('rollout_helpers', SOURCE / 'deploy/_helpers.py')
HELPERS = importlib.util.module_from_spec(spec)
spec.loader.exec_module(HELPERS)
spec = importlib.util.spec_from_file_location('server_health', Path(__file__).with_name('server-health.py'))
HEALTH = importlib.util.module_from_spec(spec)
spec.loader.exec_module(HEALTH)


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def run(command):
    # Never echo subprocess output: configuration validation can mention secrets.
    result = subprocess.run([str(item) for item in command], capture_output=True,
                            text=True, timeout=60)
    require(result.returncode == 0, f'{Path(command[0]).name} command failed (exit {result.returncode})')
    return result.stdout.strip()


def digest(contents):
    return hashlib.sha256(contents).hexdigest()


def file_state(path):
    require(path.is_file() and not path.is_symlink(), f'Missing or unsafe file: {path}')
    require(path.stat().st_uid == os.geteuid(), f'File is not owned by this user: {path}')
    return path.read_bytes(), stat.S_IMODE(path.stat().st_mode)


def assert_preserved(files):
    require(all(file_state(path) == state for path, state in files.items()),
            'Installation configuration, unit or original binary changed during rollout')


def database_state(path):
    with contextlib.closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as db:
        require(db.execute('PRAGMA quick_check').fetchall() == [('ok',)], 'SQLite integrity check failed')
        require(not db.execute('PRAGMA foreign_key_check').fetchall(), 'SQLite foreign key check failed')
        version = db.execute('PRAGMA user_version').fetchone()[0]
    return version, HELPERS.fingerprint(path)


def backup_database(source, destination):
    descriptor = os.open(destination, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(descriptor)
    with contextlib.closing(sqlite3.connect(source.as_uri() + '?mode=ro', uri=True)) as src:
        with contextlib.closing(sqlite3.connect(destination)) as dst:
            src.backup(dst)
    return database_state(destination)


def migrate(binary, database):
    before_version, before = database_state(database)
    run([binary, 'migrate', '--database', database])
    version, after = database_state(database)
    require(version == 3, 'Migration did not produce schema 3')
    require(all(after.get(table) == value for table, value in before.items()),
            'Migration changed existing records')
    return before_version


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, new_url):
        return None


def request(address, route, token=None, session=None):
    headers = {}
    if token:
        headers['Authorization'] = 'Bearer ' + token
    if session:
        headers['X-Agent-Session'] = session
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    try:
        with opener.open(urllib.request.Request(address + route, headers=headers), timeout=3) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        with error:
            return error.code, None


def probe(prepared, feedback=False):
    address, token, session = (prepared[key] for key in ('backend', 'token', 'session'))
    code, body = request(address, '/v1/health', token)
    require(code == 200 and isinstance(body, dict) and body.get('status') == 'ok'
            and type(body.get('api_version')) is int and body['api_version'] == 1,
            'Authenticated loopback health check failed')
    require(request(address, '/v1/health')[0] == 401, 'Unauthenticated health request was not rejected')
    code, body = request(address, '/v1/sessions/me', token, session)
    require(code == 200 and isinstance(body, dict) and body.get('id') == session
            and body.get('machine') == prepared['machine'], 'Existing local session verification failed')
    if feedback:
        code, body = request(address, '/v1/feedback?limit=1', token, session)
        require(code == 200 and isinstance(body, dict) and isinstance(body.get('items'), list)
                and isinstance(body.get('next_after'), int), 'Feedback read probe failed')


def wait_ready(prepared, feedback=False):
    for attempt in range(30):
        try:
            probe(prepared, feedback)
            return
        except (OSError, ValueError, RuntimeError):
            if attempt == 29:
                raise RuntimeError('Service readiness checks failed') from None
            time.sleep(0.2)


def service_state():
    return run(['systemctl', '--user', 'show', '--property=ActiveState', '--value', SERVICE])


def stop():
    run(['systemctl', '--user', 'stop', SERVICE])
    require(service_state() == 'inactive', 'Service has not stopped; refusing offline database changes')


def assert_clients_detached():
    preserve_spec = importlib.util.spec_from_file_location('client_preservation', Path(__file__).with_name('client-preservation.py'))
    preserve = importlib.util.module_from_spec(preserve_spec)
    preserve_spec.loader.exec_module(preserve)
    preserve.assert_detached(HOME, SOURCE)


def preflight(args):
    assert_clients_detached()
    require(sys.platform.startswith('linux') and os.geteuid() != 0, 'Run on Linux as the ordinary service user')
    require(re.fullmatch('[0-9a-f]{40}', args.expected_commit), 'Expected commit must be a full lowercase Git SHA')
    require(re.fullmatch('[0-9a-f]{64}', args.binary_sha256), 'Binary SHA256 must be 64 lowercase hex digits')
    require(args.session_id and len(args.session_id) <= 256 and args.session_id.isascii()
            and all(ord(character) >= 32 and ord(character) != 127 for character in args.session_id),
            'A valid existing session ID is required')
    require(shutil.which('git') and shutil.which('systemctl'), 'Git and systemctl are required')
    require(run(['git', '-C', SOURCE, 'rev-parse', 'HEAD']) == args.expected_commit, 'Repository commit differs')
    require(not run(['git', '-C', SOURCE, 'status', '--porcelain']), 'Source checkout must be clean')
    binary = SOURCE / 'target/release/agent-work-server'
    new_bytes, new_mode = file_state(binary)
    require(new_mode & 0o111 and digest(new_bytes) == args.binary_sha256, 'Release binary hash or executable mode differs')
    database = LAYOUT['state'] / 'work.sqlite'
    for directory in (LAYOUT['state'], LAYOUT['config'], LAYOUT['binary'].parent):
        require(directory.is_dir() and not directory.is_symlink() and os.access(directory, os.W_OK),
                f'Unsafe or unwritable installation directory: {directory}')
    health_path = HEALTH.config_path(LAYOUT['config'], getattr(args, 'server_health_config', None))
    require(health_path.is_file() and not health_path.is_symlink(), HEALTH.MISSING)
    protected = {path: file_state(path) for path in
                 (LAYOUT['config'] / 'server.toml', health_path, LAYOUT['unit'])}
    old_binary = file_state(LAYOUT['binary'])
    require(old_binary[1] & 0o111, 'Installed binary is not executable')
    database_mode = file_state(database)[1]
    for path in (LAYOUT['config'] / 'server.toml', health_path):
        require(protected[path][1] == 0o600, 'Configuration files must be mode 0600')
    text = protected[LAYOUT['config'] / 'server.toml'][0].decode()
    listen = re.findall(r'^listen\s*=\s*"127\.0\.0\.1:(\d+)"\s*$', text, re.MULTILINE)
    stored_database = re.findall(r'^database\s*=\s*(".*")\s*$', text, re.MULTILINE)
    require(len(listen) == 1 and 1024 <= int(listen[0]) <= 65535, 'Server must use an ordinary IPv4 loopback port')
    require(len(stored_database) == 1 and Path(json.loads(stored_database[0])) == database,
            'Configured database differs from the documented installation path')
    health_config = HEALTH.load(health_path, text)
    require(service_state() == 'active', 'Installed user service must be active')
    fragment = run(['systemctl', '--user', 'show', '--property=FragmentPath', '--value', SERVICE])
    require(fragment == str(LAYOUT['unit']), 'Service unit differs from the documented installation path')
    command = run(['systemctl', '--user', 'show', '--property=ExecStart', '--value', SERVICE])
    require(f'path={LAYOUT["binary"]} ;' in command
            and f'argv[]={LAYOUT["binary"]} serve --config {LAYOUT["config"] / "server.toml"} ;' in command,
            'Service command differs from the documented binary/configuration')
    run([LAYOUT['binary'], 'check', '--config', LAYOUT['config'] / 'server.toml'])
    version, _ = database_state(database)
    require(shutil.disk_usage(LAYOUT['state']).free > database.stat().st_size * 4 + len(new_bytes) * 3 + 1048576,
            'Insufficient free space for protected backup and recovery')
    prepared = {'binary': binary, 'new_bytes': new_bytes, 'old_binary': old_binary,
                'database': database, 'database_mode': database_mode, 'protected': protected,
                'backend': 'http://127.0.0.1:' + listen[0], 'token': health_config['token'],
                'health_path': health_path, 'machine': health_config['machine'], 'session': args.session_id, 'schema_before': version}
    probe(prepared)
    # Rehearse against a consistent copy while the installed service remains online.
    with tempfile.TemporaryDirectory(prefix='agent-work-migration-check-') as temporary:
        copy = Path(temporary) / 'work.sqlite'
        rehearsal_binary = Path(temporary) / 'new-server'
        HELPERS.replace(rehearsal_binary, new_bytes, 0o700)
        backup_database(database, copy)
        migrate(rehearsal_binary, copy)
    assert_preserved({**protected, LAYOUT['binary']: old_binary})
    return prepared


class RecoveryRequired(RuntimeError):
    pass


def rollout(args, prepared):
    assert_clients_detached()
    timestamp = datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    backup = Path(tempfile.mkdtemp(prefix='rollout-' + timestamp + '-', dir=LAYOUT['state']))
    backup.chmod(0o700)
    for name, state in [('agent-work-server', prepared['old_binary']),
                        ('server.toml', prepared['protected'][LAYOUT['config'] / 'server.toml']),
                        ('server-health.json', prepared['protected'][prepared['health_path']])]:
        HELPERS.replace(backup / name, state[0], 0o600)
    staged = backup / 'new-server'
    HELPERS.replace(staged, prepared['new_bytes'], 0o700)
    database = prepared['database']
    changed = False
    exposed = False
    verified_state = None
    try:
        assert_preserved({**prepared['protected'], LAYOUT['binary']: prepared['old_binary']})
        stop()
        version, original = backup_database(database, backup / 'work.sqlite')
        require(database_state(database) == (version, original), 'Stopped database differs from checked backup')
        changed = True  # A failed migration can still have touched the SQLite files.
        migrate(staged, database)
        run([staged, 'check', '--config', LAYOUT['config'] / 'server.toml'])
        assert_preserved(prepared['protected'])
        HELPERS.replace(LAYOUT['binary'], prepared['new_bytes'], 0o755)
        verified_state = database_state(database)
        exposed = True  # Even a failed start command may briefly expose the new service.
        run(['systemctl', '--user', 'start', SERVICE])
        wait_ready(prepared, feedback=True)
        require(service_state() == 'active', 'Updated service is not active')
        assert_preserved(prepared['protected'])
        require(digest(LAYOUT['binary'].read_bytes()) == args.binary_sha256, 'Installed binary hash differs')
    except (Exception, KeyboardInterrupt):
        try:
            stop()
            if exposed:
                try:
                    unchanged = database_state(database) == verified_state
                except Exception:
                    unchanged = False
                if not unchanged:
                    raise RecoveryRequired(
                        'Rollout validation failed after the database changed or became unreadable; '
                        'updated database and binary retained in place, service stopped. '
                        f'Manual recovery required; protected pre-upgrade backup: {backup}')
            if changed:
                # Keep the failed generation and WAL/SHM together for offline inspection.
                failed = backup / 'failed-database'
                failed.mkdir(mode=0o700)
                for suffix in ('', '-wal', '-shm', '-journal'):
                    path = Path(str(database) + suffix)
                    if path.exists():
                        require(not path.is_symlink(), 'Unsafe database sidecar; recovery stopped')
                        os.replace(path, failed / path.name)
                restore = backup / 'restored.sqlite'
                backup_database(backup / 'work.sqlite', restore)
                restore.chmod(prepared['database_mode'])
                os.replace(restore, database)
                HELPERS.replace(LAYOUT['binary'], *prepared['old_binary'])
            run(['systemctl', '--user', 'start', SERVICE])
            wait_ready(prepared)
            require(service_state() == 'active', 'Restored service is not active')
        except RecoveryRequired:
            raise
        except (Exception, KeyboardInterrupt):
            raise RuntimeError(f'Rollout and recovery failed; inspect protected backup: {backup}') from None
        raise RuntimeError(f'Rollout failed; original service restored. Protected backup: {backup}') from None
    report = {'commit': args.expected_commit, 'binary_sha256': args.binary_sha256,
              'previous_binary_sha256': digest(prepared['old_binary'][0]), 'backup': str(backup),
              'schema_before': version, 'schema_after': 3, 'legacy_records_preserved': True,
              'authenticated_loopback': True, 'unauthenticated_status': 401, 'feedback_read': True,
              'configuration_and_unit_preserved': True}
    HELPERS.replace(backup / 'report.json', (json.dumps(report, indent=2) + '\n').encode(), 0o600)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--expected-commit', required=True)
    parser.add_argument('--binary-sha256', required=True)
    parser.add_argument('--server-health-config', type=Path, help='Existing dedicated server credential; defaults to server-health.json, never client.json')
    parser.add_argument('--session-id', required=True, help='Existing session registered to the local machine credential')
    parser.add_argument('--check-only', action='store_true', help='Check and rehearse on a temporary database copy only')
    args = parser.parse_args()
    prepared = preflight(args)
    if args.check_only:
        print('Preflight and copied-database migration passed; installed files and service unchanged.')
    else:
        print(json.dumps(rollout(args, prepared), indent=2))


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, RuntimeError, KeyError, sqlite3.Error, subprocess.TimeoutExpired) as error:
        # Errors produced by our checks contain no configuration contents or tokens.
        print(f'Rollout stopped: {error}' if isinstance(error, RuntimeError)
              else f'Rollout stopped ({type(error).__name__}); inspect installation prerequisites.', file=sys.stderr)
        sys.exit(1)
