"""Check upgrade data fingerprints and atomic writes using temporary files."""
import contextlib
import importlib.util
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'deploy'))
SPEC = importlib.util.spec_from_file_location('upgrade_machine_auth', ROOT / 'deploy/_helpers.py')
UPGRADE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(UPGRADE)
MOVE_SPEC = importlib.util.spec_from_file_location('move_to_user_service', ROOT / 'deploy/move-to-user-service.py')
MOVE = importlib.util.module_from_spec(MOVE_SPEC)
MOVE_SPEC.loader.exec_module(MOVE)


class UpgradeSafety(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='machine-auth-upgrade-test-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def test_fingerprint_and_snapshot_cover_board_data_without_changing_live_database(self):
        database = self.root / 'board.sqlite'
        with contextlib.closing(sqlite3.connect(database)) as db:
            db.executescript((ROOT / 'src/schema.sql').read_text())
            db.execute("INSERT INTO sessions VALUES('old-chat','{\"machine\":\"office\"}')")
            db.execute("INSERT INTO projects VALUES('p','{}')")
            db.execute("INSERT INTO tasks VALUES('ticket','p','{\"owner_session_id\":\"old-chat\"}')")
            db.commit()
        original = database.read_bytes()
        before = UPGRADE.fingerprint(database)
        snapshot = self.root / 'snapshot.sqlite'
        with contextlib.closing(sqlite3.connect(database)) as src, contextlib.closing(sqlite3.connect(snapshot)) as dst:
            src.backup(dst)
        self.assertEqual(UPGRADE.fingerprint(snapshot), before)
        with contextlib.closing(sqlite3.connect(snapshot)) as restored:
            restored.execute("UPDATE tasks SET body='{}'")
            restored.commit()
        self.assertNotEqual(UPGRADE.fingerprint(snapshot), before)
        self.assertEqual(database.read_bytes(), original)

    def test_atomic_replace_keeps_private_modes_and_cleans_failed_staging(self):
        target = self.root / 'client.json'
        UPGRADE.replace(target, b'old-private-config', 0o600, os.getuid(), os.getgid())
        with patch.object(UPGRADE.os, 'replace', side_effect=OSError('simulated rename failure')):
            with self.assertRaises(OSError):
                UPGRADE.replace(target, b'new-private-config', 0o600, os.getuid(), os.getgid())
        self.assertEqual(target.read_bytes(), b'old-private-config')
        self.assertEqual(target.stat().st_mode & 0o777, 0o600)
        self.assertEqual(list(self.root.iterdir()), [target])
        UPGRADE.replace(target, b'new-private-config', 0o600, os.getuid(), os.getgid())
        self.assertEqual(target.read_bytes(), b'new-private-config')

    def test_unknown_schema_is_refused_without_changes(self):
        database = self.root / 'other.sqlite'
        with contextlib.closing(sqlite3.connect(database)) as db:
            db.execute('PRAGMA user_version=999')
        before = database.read_bytes()
        with self.assertRaises(ValueError):
            UPGRADE.fingerprint(database)
        self.assertEqual(database.read_bytes(), before)


class SystemRetirementSafety(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='system-retirement-test-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.home = self.root / 'home'
        self.home.mkdir()
        self.operator = SimpleNamespace(pw_uid=os.getuid(), pw_gid=os.getgid(), pw_dir=str(self.home))
        self.layout = {key: self.root / 'system' / path.relative_to('/') for key, path in MOVE.LAYOUT.items()}
        for key in ('unit', 'server', 'cli'):
            self.layout[key].parent.mkdir(parents=True, exist_ok=True)
            self.layout[key].write_text(MOVE.LEGACY_UNIT if key == 'unit' else 'known install')
        for key in ('library', 'shared', 'config', 'state', 'backups'):
            self.layout[key].mkdir(parents=True, exist_ok=True)
        (self.layout['library'] / 'agent_work.py').write_text('CLI')
        skill = self.layout['shared'] / 'skill/agent-work'
        skill.mkdir(parents=True)
        (skill / 'SKILL.md').write_text('Shared skill')
        (self.layout['config'] / 'server.toml').write_text('old session config')
        self.database = self.layout['state'] / 'work.sqlite'
        with contextlib.closing(sqlite3.connect(self.database)) as db:
            db.executescript((ROOT / 'src/schema.sql').read_text())
            db.execute("INSERT INTO sessions VALUES('chat','{\"machine\":\"office\"}')")
            db.execute("INSERT INTO projects VALUES('p','{}')")
            db.execute("INSERT INTO tasks VALUES('t','p','{\"owner_session_id\":\"chat\"}')")
            db.execute("INSERT INTO mappings VALUES('office','/work','p','chat')")
            db.execute("INSERT INTO events(project_id,task_id,actor_session_id,kind,data,created_at) VALUES('p','t','chat','task.created','{}','now')")
            db.execute("INSERT INTO idempotency VALUES('chat','key','POST','/v1/projects','{}',201,'{}')")
            db.commit()
        self.expected = MOVE.fingerprint(self.database)
        self.previous_snapshot = self.layout['backups'] / 'old.sqlite'
        self.previous_snapshot.write_bytes(self.database.read_bytes())
        self.commands = []
        self.destination = self.home / '.local/share/agent-work/work.sqlite'

    def execute(self, command):
        self.commands.append(command)
        return 'inactive' if '--property=ActiveState' in command else ''

    def validate(self):
        MOVE.validate_layout(self.layout, os.getuid(), os.getuid())

    def test_verified_database_and_prior_snapshots_precede_legacy_removal(self):
        self.validate()
        old_bytes = self.previous_snapshot.read_bytes()
        for family in ('.agents', '.claude'):
            link = self.home / family / 'skills/agent-work'
            link.parent.mkdir(parents=True)
            link.symlink_to(self.layout['shared'] / 'skill/agent-work')
        # Credentials stay untouched until the subsequent user installer succeeds.
        credentials = self.home / '.config/agent-work/sessions/old.json'
        credentials.parent.mkdir(parents=True)
        credentials.write_text('private old config')
        report = MOVE.retire(self.layout, self.operator, self.execute)
        self.assertEqual(MOVE.fingerprint(self.destination), self.expected)
        self.assertEqual(self.destination.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.destination.stat().st_uid, os.getuid())
        backups = Path(report['preserved_snapshots'])
        self.assertEqual(MOVE.fingerprint(backups / 'system-handoff.sqlite'), self.expected)
        self.assertEqual((backups / 'previous-system-snapshots/old.sqlite').read_bytes(), old_bytes)
        self.assertEqual(backups.stat().st_mode & 0o777, 0o700)
        self.assertEqual(credentials.read_text(), 'private old config')
        self.assertTrue(all(not path.exists() for path in self.layout.values()))
        self.assertFalse((self.home / '.agents/skills/agent-work').is_symlink())
        self.assertFalse((self.home / '.claude/skills/agent-work').is_symlink())
        self.assertNotIn('tailscale', str(self.commands))
        self.assertIn(['systemctl', 'disable', 'agent-work.service'], self.commands)
        self.assertEqual(self.commands[-1], ['systemctl', 'daemon-reload'])

    def test_copy_failure_restarts_previous_service_and_keeps_every_system_file(self):
        self.validate()
        with patch.object(MOVE, 'copy_board', side_effect=OSError('disk full')):
            with self.assertRaisesRegex(OSError, 'disk full'):
                MOVE.retire(self.layout, self.operator, self.execute)
        self.assertEqual(self.commands[-1], ['systemctl', 'start', 'agent-work.service'])
        self.assertNotIn(['systemctl', 'disable', 'agent-work.service'], self.commands)
        self.assertTrue(all(path.exists() for path in self.layout.values()))
        self.assertEqual(MOVE.fingerprint(self.database), self.expected)
        self.assertFalse(self.destination.exists())

    def test_existing_destination_is_refused_before_stopping_service(self):
        self.destination.parent.mkdir(parents=True)
        self.destination.write_text('existing user board')
        with self.assertRaisesRegex(ValueError, 'already exists'):
            MOVE.retire(self.layout, self.operator, self.execute)
        self.assertEqual(self.commands, [])
        self.assertEqual(self.destination.read_text(), 'existing user board')

    def test_unknown_content_or_symlinks_are_refused(self):
        self.validate()
        unknown = self.layout['state'] / 'unrelated.txt'
        unknown.write_text('leave alone')
        with self.assertRaisesRegex(ValueError, 'Unrecognized state content'):
            self.validate()
        unknown.unlink()
        unknown = self.layout['library'] / 'other.py'
        unknown.symlink_to(self.database)
        with self.assertRaisesRegex(ValueError, 'symlink'):
            self.validate()
        self.assertEqual(self.commands, [])

    def test_timestamped_config_backup_is_recognized_and_retired(self):
        backup = self.layout['config'] / 'server.toml.backup-20261125T083000Z-e3e58e7b'
        backup.write_text('superseded config')
        self.validate()
        MOVE.retire(self.layout, self.operator, self.execute)
        self.assertEqual(MOVE.fingerprint(self.destination), self.expected)
        self.assertFalse(backup.exists())

    def test_config_backup_lookalikes_and_unsafe_types_are_refused(self):
        backup = self.layout['config'] / 'server.toml.backup-unknown'
        backup.write_text('unrecognized')
        with self.assertRaisesRegex(ValueError, 'Unrecognized content'):
            self.validate()
        backup.unlink()
        backup = self.layout['config'] / 'server.toml.backup-20261125T083000Z-e3e58e7b'
        backup.mkdir()
        with self.assertRaisesRegex(ValueError, 'Expected installed config file'):
            self.validate()
        backup.rmdir()
        backup.symlink_to(self.database)
        with self.assertRaisesRegex(ValueError, 'symlink'):
            self.validate()
        self.assertEqual(self.commands, [])

    def test_unrelated_discovery_links_remain_untouched(self):
        self.validate()
        unrelated = self.home / '.agents/skills/agent-work'
        unrelated.parent.mkdir(parents=True)
        unrelated.symlink_to(self.home / 'my-own-skill')
        MOVE.retire(self.layout, self.operator, self.execute)
        self.assertTrue(unrelated.is_symlink())
        self.assertEqual(os.readlink(unrelated), str(self.home / 'my-own-skill'))

    def test_snapshot_verification_failure_removes_only_new_destination(self):
        original = MOVE.fingerprint
        calls = []
        def mismatching(path):
            calls.append(path)
            return {'mismatch': True} if path == self.destination else original(path)
        with patch.object(MOVE, 'fingerprint', side_effect=mismatching):
            with self.assertRaisesRegex(ValueError, 'Installed user database differs'):
                MOVE.retire(self.layout, self.operator, self.execute)
        self.assertFalse(self.destination.exists())
        self.assertEqual(MOVE.fingerprint(self.database), self.expected)
        self.assertEqual(self.commands[-1], ['systemctl', 'start', 'agent-work.service'])
        self.assertTrue(all(path.exists() for path in self.layout.values()))

    def test_destination_created_during_copy_is_not_overwritten_or_deleted(self):
        original = MOVE.os.link
        def simultaneous_install(source, destination):
            destination.write_text('other installation')
            return original(source, destination)
        with patch.object(MOVE.os, 'link', side_effect=simultaneous_install):
            with self.assertRaises(FileExistsError):
                MOVE.retire(self.layout, self.operator, self.execute)
        self.assertEqual(self.destination.read_text(), 'other installation')
        self.assertEqual(MOVE.fingerprint(self.database), self.expected)
        self.assertEqual(self.commands[-1], ['systemctl', 'start', 'agent-work.service'])
        self.assertTrue(all(path.exists() for path in self.layout.values()))


if __name__ == '__main__':
    unittest.main()
