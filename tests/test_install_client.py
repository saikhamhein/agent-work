"""Approved installer wrapper checks against isolated homes; no live enrollment."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('consent_installer', ROOT / 'deploy/install-client.py')
INSTALLER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(INSTALLER)
U = INSTALLER.ENROLLMENT.UPDATER


class ClientInstallation(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='agent-work-consent-install-')
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name) / 'home with spaces'
        self.home.mkdir()
        self.config = self.home / '.config/agent-work/client.json'
        self.config.parent.mkdir(parents=True)
        self.config.write_text(json.dumps({'url': 'http://127.0.0.1:8790', 'token': 'test-sentinel', 'machine': 'test'}))
        self.config.chmod(0o600)
        self.before = self.config.read_bytes()
        self.bundle = U.source_bundle(ROOT)
        self.calls = []
        def request(config, origin, path, *args):
            self.calls.append(path)
            if path == '/v1/client-release':
                return self.bundle
            if path == '/v1/health':
                return {'status': 'ok', 'api_version': 1}
            return {'protocol': 2, 'release': self.bundle['release'], 'approval_required': True,
                    'available': True, 'deferred': False, 'components': ['client', 'updater', 'skill']}
        self.patched = patch.object(U, 'request', side_effect=request)
        self.patched.start()
        self.addCleanup(self.patched.stop)

    def test_all_old_install_flags_still_require_exact_approval(self):
        for options in ({}, {'update': True}, {'enable_auto_update': True}, {'update': True, 'enable_auto_update': True}):
            with self.subTest(options=options), self.assertRaisesRegex(ValueError, 'local user'):
                INSTALLER.install_client(self.home, **options)
        self.assertFalse((self.home / '.local').exists())

    def test_check_only_is_metadata_only_and_no_state_creation(self):
        INSTALLER.install_client(self.home, check_only=True, enable_auto_update=True)
        self.assertEqual(self.calls, ['/v1/client-release/offer'])
        self.assertFalse((self.home / '.local').exists())
        self.assertEqual(self.config.read_bytes(), self.before)

    def test_complete_install_survives_checkout_and_preserves_private_settings(self):
        session = self.config.parent / 'sessions/chat.json'
        session.parent.mkdir()
        session.write_bytes(b'private-session')
        executable, shared = INSTALLER.install_client(self.home, approved_release=self.bundle['release'])
        result = subprocess.run([str(executable), '--help'], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('context', result.stdout)
        updater = self.home / '.local/bin/agent-work-update'
        result = subprocess.run([str(updater), '--help'], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        for name in ('.agents', '.claude'):
            path = self.home / name / 'skills/agent-work/SKILL.md'
            self.assertEqual(path.read_text(), self.bundle['files']['SKILL.md']['content'])
        self.assertEqual(self.config.read_bytes(), self.before)
        self.assertEqual(self.config.stat().st_mode & 0o777, 0o600)
        self.assertEqual(session.read_bytes(), b'private-session')
        self.assertFalse((self.home / '.config/systemd').exists())

    def test_installer_cannot_enable_scheduler_even_through_compatibility_api(self):
        with self.assertRaisesRegex(ValueError, 'Unattended'):
            INSTALLER.ENROLLMENT.enable_scheduler(self.home, 'linux')

    def test_foreign_skill_link_fails_before_managed_entrypoints(self):
        path = self.home / '.claude/skills/agent-work'
        path.parent.mkdir(parents=True)
        path.symlink_to('/unrelated/skill')
        with self.assertRaisesRegex(ValueError, 'foreign skill'):
            INSTALLER.install_client(self.home, approved_release=self.bundle['release'])
        self.assertEqual(path.readlink(), Path('/unrelated/skill'))
        self.assertFalse((self.home / '.local/bin/agent-work').exists())

    def test_changed_offer_rejects_installer_approval(self):
        with self.assertRaisesRegex(ValueError, 'offer.*changed'):
            INSTALLER.install_client(self.home, approved_release='a' * 64)
        self.assertEqual(self.calls, ['/v1/client-release/offer'])
        self.assertFalse((self.home / '.local').exists())

    def test_command_line_legacy_flags_without_approval_fail_closed(self):
        result = subprocess.run([sys.executable, str(ROOT / 'deploy/install-client.py'), '--update', '--enable-auto-update'],
            env={**os.environ, 'HOME': str(self.home)}, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('local user', result.stderr)
        self.assertFalse((self.home / '.local').exists())


if __name__ == '__main__':
    unittest.main()
