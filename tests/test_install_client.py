"""Exercise the user-level installer with isolated destinations and real CLI."""
import importlib.util
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('install_client', ROOT / 'deploy/install-client.py')
INSTALLER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(INSTALLER)


class ClientInstallation(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='agent-work-client-install-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.user_directory = self.root / 'user directory'
        self.user_directory.mkdir()

    def test_installed_client_and_shared_skill_survive_checkout_removal(self):
        checkout = self.root / 'checkout'
        (checkout / 'client').mkdir(parents=True)
        (checkout / 'skill').mkdir()
        shutil.copyfile(ROOT / 'client/agent_work.py', checkout / 'client/agent_work.py')
        shutil.copytree(ROOT / 'skill/agent-work', checkout / 'skill/agent-work')
        with patch.object(INSTALLER, 'SOURCE', checkout):
            executable, shared = INSTALLER.install_client(self.user_directory)
        shutil.rmtree(checkout)
        result = subprocess.run([str(executable), '--help'], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('context', result.stdout)
        self.assertEqual(executable.stat().st_mode & 0o777, 0o755)
        for name in ('.agents', '.claude'):
            skill = self.user_directory / name / 'skills/agent-work/SKILL.md'
            self.assertEqual(skill.read_bytes(), (ROOT / 'skill/agent-work/SKILL.md').read_bytes())
            self.assertEqual(skill.resolve(), shared / 'SKILL.md')
        self.assertFalse((self.user_directory / '.config/agent-work').exists())
        self.assertFalse(list(self.user_directory.rglob('*.sqlite')))

    def test_check_only_writes_nothing(self):
        INSTALLER.install_client(self.user_directory, check_only=True)
        self.assertEqual(list(self.user_directory.iterdir()), [])

    def test_identical_installation_can_be_repeated_without_touching_credentials(self):
        private = self.user_directory / '.config/agent-work/sessions/chat.json'
        private.parent.mkdir(parents=True)
        private.write_bytes(b'private-config-sentinel')
        private.chmod(0o600)
        INSTALLER.install_client(self.user_directory)
        INSTALLER.install_client(self.user_directory)
        self.assertEqual(private.read_bytes(), b'private-config-sentinel')
        self.assertEqual(private.stat().st_mode & 0o777, 0o600)

    def test_conflicting_client_fails_before_any_skill_is_installed(self):
        executable = self.user_directory / '.local/bin/agent-work'
        executable.parent.mkdir(parents=True)
        executable.write_bytes(b'other-program')
        with self.assertRaisesRegex(ValueError, 'Refusing to replace existing content'):
            INSTALLER.install_client(self.user_directory)
        self.assertEqual(executable.read_bytes(), b'other-program')
        self.assertFalse((self.user_directory / '.local/share').exists())
        self.assertFalse((self.user_directory / '.agents').exists())

    def test_explicit_update_replaces_code_atomically_and_keeps_machine_credentials(self):
        executable, shared = INSTALLER.install_client(self.user_directory)
        private = self.user_directory / '.config/agent-work/client.json'
        private.parent.mkdir(parents=True)
        private.write_bytes(b'machine-credential-sentinel')
        private.chmod(0o600)
        executable.write_bytes(b'old-client')
        (shared / 'SKILL.md').write_bytes(b'old-skill')
        INSTALLER.install_client(self.user_directory, update=True)
        self.assertEqual(executable.read_bytes(), (ROOT / 'client/agent_work.py').read_bytes())
        self.assertEqual((shared / 'SKILL.md').read_bytes(), (ROOT / 'skill/agent-work/SKILL.md').read_bytes())
        self.assertEqual(private.read_bytes(), b'machine-credential-sentinel')
        self.assertEqual(private.stat().st_mode & 0o777, 0o600)
        self.assertFalse(list(executable.parent.glob('.agent-work-update-*')))

    def test_conflicting_dangling_skill_link_fails_before_any_client_is_installed(self):
        link = self.user_directory / '.claude/skills/agent-work'
        link.parent.mkdir(parents=True)
        target = self.root / 'missing-skill'
        link.symlink_to(target)
        with self.assertRaisesRegex(ValueError, 'Refusing to replace existing skill'):
            INSTALLER.install_client(self.user_directory)
        self.assertEqual(link.readlink(), target)
        self.assertFalse((self.user_directory / '.local').exists())

    def test_parent_file_conflict_does_not_start_installation(self):
        (self.user_directory / '.agents').write_bytes(b'other-file')
        with self.assertRaisesRegex(ValueError, 'not a directory'):
            INSTALLER.install_client(self.user_directory)
        self.assertFalse((self.user_directory / '.local').exists())


if __name__ == '__main__':
    unittest.main()
