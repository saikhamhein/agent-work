"""Real SQLite/migration checks in temporary layouts; no live services or credentials."""
import argparse
import contextlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import sqlite3
import unittest
from unittest.mock import patch
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('rollout', ROOT / 'deploy/rollout.py')
ROLLOUT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ROLLOUT)
SERVER = ROOT / 'target/debug/agent-work-server'


@unittest.skipUnless(SERVER.is_file(), 'Build target/debug/agent-work-server before rollout integration tests')
class RolloutTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='rollout-test-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.source = self.root / 'source'
        release = self.source / 'target/release'
        release.mkdir(parents=True)
        shutil.copy2(SERVER, release / 'agent-work-server')
        self.layout = {'binary': self.root / 'home/bin/agent-work-server',
                       'config': self.root / 'home/config', 'state': self.root / 'home/state',
                       'unit': self.root / 'home/systemd/agent-work.service'}
        for directory in (self.layout['binary'].parent, self.layout['config'], self.layout['state'], self.layout['unit'].parent):
            directory.mkdir(parents=True, mode=0o700)
        self.layout['binary'].write_bytes(b'old-installed-binary')
        self.layout['binary'].chmod(0o751)
        self.layout['unit'].write_bytes(b'existing user unit is preserved')
        self.database = self.layout['state'] / 'work.sqlite'
        with contextlib.closing(sqlite3.connect(self.database)) as db, db:
            db.executescript((ROOT / 'tests/fixtures/schema2.sql').read_text())
            db.execute('INSERT INTO sessions VALUES (?,?)', ('session', '{"id":"session","machine":"qa"}'))
            db.execute('INSERT INTO projects VALUES (?,?)', ('p', '{"name":"Original"}'))
            db.execute('INSERT INTO tasks VALUES (?,?,?)', ('t', 'p', '{"legacy":true}'))
            db.execute('INSERT INTO mappings VALUES (?,?,?,?)', ('qa', '/original', 'p', 'session'))
            db.execute('INSERT INTO events(project_id,task_id,actor_session_id,kind,data,created_at) VALUES (?,?,?,?,?,?)',
                       ('p', 't', 'session', 'task.created', '{"original":true}', '2026-01-01T00:00:00Z'))
            db.execute('INSERT INTO idempotency VALUES (?,?,?,?,?,?,?)',
                       ('session', 'key', 'POST', '/v1/projects/p/tasks', '{}', 201, '{"snapshot":true}'))
        self.database.chmod(0o600)
        config = ('listen = "127.0.0.1:8790"\ndatabase = ' + json.dumps(str(self.database)) +
                  '\n[[tokens]]\nname = "qa"\nmachine = "qa"\nsha256 = "' + ROLLOUT.digest(b'test-token') + '"\n')
        (self.layout['config'] / 'server.toml').write_text(config)
        (self.layout['config'] / 'server-health.json').write_text(json.dumps({'url': 'https://server.example', 'machine': 'qa', 'token': 'test-token'}))
        (self.layout['config'] / 'client.json').write_text(json.dumps({'url': 'https://unrelated.example', 'machine': 'unrelated', 'token': 'unrelated-client-token'}))
        for path in self.layout['config'].iterdir():
            path.chmod(0o600)
        self.args = argparse.Namespace(expected_commit='a' * 40,
                                       binary_sha256=ROLLOUT.digest(SERVER.read_bytes()),
                                       session_id='session', check_only=False, server_health_config=None)
        self.commands = []
        self.requests = []
        self.active = 'active'
        self.fail_feedback = False
        self.accepted_write = False
        self.fail_migrate = False
        self.corrupt_migration = False
        self.dirty = False
        self.real_run = ROLLOUT.run
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(patch.object(ROLLOUT, 'SOURCE', self.source))
        self.stack.enter_context(patch.object(ROLLOUT, 'HOME', self.root / 'home'))
        self.stack.enter_context(patch.object(ROLLOUT, 'LAYOUT', self.layout))
        self.stack.enter_context(patch.object(ROLLOUT, 'run', side_effect=self.fake_run))
        self.stack.enter_context(patch.object(ROLLOUT, 'request', side_effect=self.request))
        self.stack.enter_context(patch.object(ROLLOUT.time, 'sleep'))

    def fake_run(self, command):
        command = [str(item) for item in command]
        self.commands.append(command)
        if command[0] == 'git':
            return (' M file' if self.dirty else '') if 'status' in command else 'a' * 40
        if command[0] == 'systemctl':
            if 'stop' in command:
                self.active = 'inactive'
            if 'start' in command:
                self.active = 'active'
            if '--property=ActiveState' in command:
                return self.active
            if '--property=FragmentPath' in command:
                return str(self.layout['unit'])
            if '--property=ExecStart' in command:
                binary, config = self.layout['binary'], self.layout['config'] / 'server.toml'
                return f'{{ path={binary} ; argv[]={binary} serve --config {config} ; }}'
            return ''
        if command[0] == str(self.layout['binary']):
            return ''  # The historical installed binary is represented by a sentinel.
        if 'migrate' in command and Path(command[-1]) == self.database:
            if self.fail_migrate:
                raise RuntimeError('Injected migration failure')
            result = self.real_run(command)
            if self.corrupt_migration:
                with contextlib.closing(sqlite3.connect(self.database)) as db, db:
                    db.execute("UPDATE tasks SET body='changed'")
            return result
        return self.real_run(command)

    def request(self, address, route, token=None, session=None):
        self.requests.append((address, route, bool(token), session))
        self.assertEqual(address, 'http://127.0.0.1:8790')
        if token:
            self.assertEqual(token, 'test-token')
        if route == '/v1/health':
            return (200, {'status': 'ok', 'api_version': 1,
                          'client_update': {'protocol': 2, 'approval_required': True}}) if token else (401, None)
        if route == '/v1/sessions/me':
            return 200, {'id': 'session', 'machine': 'qa'}
        if route == '/v1/feedback?limit=1':
            if self.accepted_write:
                with contextlib.closing(sqlite3.connect(self.database)) as db, db:
                    db.execute("UPDATE tasks SET body='accepted live change'")
            return (500, None) if self.fail_feedback else (200, {'items': [], 'next_after': 0})
        self.fail('Unexpected request')

    def snapshot(self):
        return {path: (path.read_bytes(), path.stat().st_mode) for path in (self.root / 'home').rglob('*') if path.is_file()}

    def test_check_only_rehearses_without_changing_installation_or_service(self):
        before = self.snapshot()
        with patch('sys.argv', ['rollout.py', '--expected-commit', self.args.expected_commit,
                                '--binary-sha256', self.args.binary_sha256, '--session-id', 'session', '--check-only']), \
                patch('builtins.print'):
            ROLLOUT.main()
        self.assertEqual(before, self.snapshot())
        self.assertFalse(any('stop' in cmd or 'start' in cmd for cmd in self.commands))
        self.assertEqual(ROLLOUT.database_state(self.database)[0], 2)

    def test_rollout_preserves_rows_configs_unit_and_private_backup(self):
        before = ROLLOUT.database_state(self.database)
        client = self.layout['config'] / 'client.json'
        original_client = client.read_bytes(), client.stat().st_mode, client.stat().st_ino
        prepared = ROLLOUT.preflight(self.args)
        report = ROLLOUT.rollout(self.args, prepared)
        self.assertEqual((client.read_bytes(), client.stat().st_mode, client.stat().st_ino), original_client)
        version, after = ROLLOUT.database_state(self.database)
        self.assertEqual(version, 3)
        self.assertTrue(all(after[key] == value for key, value in before[1].items()))
        self.assertEqual(ROLLOUT.digest(self.layout['binary'].read_bytes()), self.args.binary_sha256)
        ROLLOUT.assert_preserved(prepared['protected'])
        backup = Path(report['backup'])
        self.assertEqual(backup.stat().st_mode & 0o777, 0o700)
        for path in backup.iterdir():
            self.assertEqual(path.stat().st_mode & 0o077, 0)
        self.assertEqual(ROLLOUT.database_state(backup / 'work.sqlite'), before)
        self.assertEqual((backup / 'agent-work-server').read_bytes(), b'old-installed-binary')
        self.assertEqual(self.active, 'active')
        self.assertTrue(any(route.startswith('/v1/feedback') for _, route, _, _ in self.requests))
        self.assertFalse(any(command[0] == 'tailscale' for command in self.commands))

    def assert_rollback(self, prepared, original):
        with self.assertRaisesRegex(RuntimeError, 'original service restored'):
            ROLLOUT.rollout(self.args, prepared)
        self.assertEqual(ROLLOUT.database_state(self.database), original)
        self.assertEqual(ROLLOUT.file_state(self.layout['binary']), prepared['old_binary'])
        ROLLOUT.assert_preserved(prepared['protected'])
        self.assertEqual(self.active, 'active')
        backup, = self.layout['state'].glob('rollout-*')
        self.assertTrue((backup / 'failed-database/work.sqlite').is_file())
        self.assertEqual(ROLLOUT.database_state(backup / 'work.sqlite'), original)
        return backup

    def test_feedback_failure_restores_old_binary_and_schema_with_failed_generation_retained(self):
        prepared = ROLLOUT.preflight(self.args)
        original = ROLLOUT.database_state(self.database)
        self.fail_feedback = True
        backup = self.assert_rollback(prepared, original)
        self.assertEqual(ROLLOUT.database_state(backup / 'failed-database/work.sqlite')[0], 3)

    def test_failed_probe_after_accepted_write_keeps_new_database_and_binary_stopped(self):
        prepared = ROLLOUT.preflight(self.args)
        self.fail_feedback = True
        self.accepted_write = True
        with self.assertRaisesRegex(ROLLOUT.RecoveryRequired, 'Manual recovery required'):
            ROLLOUT.rollout(self.args, prepared)
        self.assertEqual(self.active, 'inactive')
        self.assertEqual(ROLLOUT.database_state(self.database)[0], 3)
        with contextlib.closing(sqlite3.connect(self.database)) as db:
            self.assertEqual(db.execute('SELECT body FROM tasks').fetchone()[0], 'accepted live change')
        self.assertEqual(ROLLOUT.digest(self.layout['binary'].read_bytes()), self.args.binary_sha256)
        backup, = self.layout['state'].glob('rollout-*')
        self.assertEqual(ROLLOUT.database_state(backup / 'work.sqlite')[0], 2)
        self.assertFalse((backup / 'failed-database').exists())
        ROLLOUT.assert_preserved(prepared['protected'])

    def test_migration_failure_restores_matching_original_pair(self):
        prepared = ROLLOUT.preflight(self.args)
        original = ROLLOUT.database_state(self.database)
        self.fail_migrate = True
        self.assert_rollback(prepared, original)

    def test_changed_legacy_record_is_detected_and_rolled_back(self):
        prepared = ROLLOUT.preflight(self.args)
        original = ROLLOUT.database_state(self.database)
        self.corrupt_migration = True
        self.assert_rollback(prepared, original)

    def test_dirty_source_and_hash_mismatch_refuse_before_stop(self):
        self.dirty = True
        with self.assertRaisesRegex(RuntimeError, 'clean'):
            ROLLOUT.preflight(self.args)
        self.dirty = False
        self.args.binary_sha256 = '0' * 64
        with self.assertRaisesRegex(RuntimeError, 'hash'):
            ROLLOUT.preflight(self.args)
        self.assertFalse(any('stop' in command for command in self.commands))

    def test_configured_database_mismatch_refuses_before_stop(self):
        path = self.layout['config'] / 'server.toml'
        path.write_text(path.read_text().replace(str(self.database), str(self.root / 'unrelated.sqlite')))
        with self.assertRaisesRegex(RuntimeError, 'Configured database differs'):
            ROLLOUT.preflight(self.args)
        self.assertFalse(any('stop' in command for command in self.commands))


    def test_missing_health_config_does_not_use_default_client(self):
        (self.layout['config'] / 'server-health.json').unlink()
        with self.assertRaisesRegex(RuntimeError, 'Dedicated server health'):
            ROLLOUT.preflight(self.args)
        self.assertEqual(self.requests, [])
        self.assertFalse(any('stop' in command for command in self.commands))

    def test_explicit_health_config_and_unrelated_client_link_are_preserved(self):
        selected = self.root / 'provisioned-server-credential.json'
        (self.layout['config'] / 'server-health.json').rename(selected)
        self.args.server_health_config = selected
        client = self.layout['config'] / 'client.json'
        target = self.root / 'unrelated-client.json'
        client.rename(target)
        client.symlink_to(target)
        before = client.readlink(), client.lstat().st_ino, target.read_bytes(), target.stat().st_mode
        prepared = ROLLOUT.preflight(self.args)
        report = ROLLOUT.rollout(self.args, prepared)
        self.assertEqual((client.readlink(), client.lstat().st_ino, target.read_bytes(), target.stat().st_mode), before)
        self.assertEqual((Path(report['backup']) / 'server-health.json').read_bytes(), selected.read_bytes())
        self.assertFalse((Path(report['backup']) / 'client.json').exists())

    def test_wrong_health_machine_or_token_is_refused_before_any_probe(self):
        path = self.layout['config'] / 'server-health.json'
        original = json.loads(path.read_text())
        for field, value in [('machine', 'other'), ('token', 'WRONG-SECRET-SENTINEL')]:
            path.write_text(json.dumps({**original, field: value}))
            with self.subTest(field=field), self.assertRaises(ValueError) as rejected:
                ROLLOUT.preflight(self.args)
            self.assertNotIn('WRONG-SECRET-SENTINEL', str(rejected.exception))
        self.assertEqual(self.requests, [])


    def test_new_checkout_link_after_preflight_refuses_before_backup_or_stop(self):
        prepared = ROLLOUT.preflight(self.args)
        payload = self.source / 'client.py'
        payload.write_text('existing client bytes')
        client = self.root / 'home/.local/bin/agent-work'
        client.parent.mkdir(parents=True)
        client.symlink_to(payload)
        with self.assertRaises(ValueError):
            ROLLOUT.rollout(self.args, prepared)
        self.assertFalse(any('stop' in command for command in self.commands))
        self.assertFalse(list(self.layout['state'].glob('rollout-*')))
        self.assertEqual(client.readlink(), payload)

    def test_schema_three_existing_feedback_is_preserved(self):
        self.real_run([SERVER, 'migrate', '--database', self.database])
        before = ROLLOUT.database_state(self.database)
        prepared = ROLLOUT.preflight(self.args)
        report = ROLLOUT.rollout(self.args, prepared)
        self.assertEqual(report['schema_before'], 3)
        self.assertEqual(ROLLOUT.database_state(self.database), before)


if __name__ == '__main__':
    unittest.main()
