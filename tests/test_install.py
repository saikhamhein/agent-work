"""Check reusable deployment inputs and private output without root changes."""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('installer', ROOT / 'deploy/install.py')
INSTALLER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(INSTALLER)
PROVISION = INSTALLER.PROVISION


class InstallationInputs(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='agent-work-install-test-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.addCleanup(os.umask, os.umask(0o077))
        self.sessions = self.root / 'specifications.json'
        self.specifications = [
            {'name': 'chat-a', 'provider': 'codex', 'machine': 'host-a', 'native_chat_id': 'chat-a'},
            {'name': 'chat-b', 'provider': 'claude', 'machine': 'host-b'},
        ]
        self.sessions.write_text(json.dumps(self.specifications))

    def test_private_bundles_reuse_specifications_but_not_credentials(self):
        sessions = PROVISION.load_sessions(self.sessions)
        credentials = set()
        identities = set()
        for name in ('first-install', 'second-install'):
            output = self.root / name
            manifest = PROVISION.provision(output, self.root / 'work.sqlite', sessions,
                                            'https://another-node.example:9443', 9980)
            self.assertEqual(output.stat().st_mode & 0o777, 0o700)
            self.assertEqual(manifest[0]['native_chat_id'], 'chat-a')
            server = (output / 'server.toml').read_text()
            self.assertIn('listen = "127.0.0.1:9980"', server)
            for item in manifest:
                client = json.loads((output / item['client_file']).read_text())
                self.assertNotIn(client['token'], server)
                self.assertIn(hashlib.sha256(client['token'].encode()).hexdigest(), server)
                self.assertIn(client['session_id'], server)
                self.assertEqual(client['url'], 'https://another-node.example:9443')
                credentials.add(client['token'])
                identities.add(client['session_id'])
            for path in output.iterdir():
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(len(credentials), 4)
        self.assertEqual(len(identities), 4)

    def test_existing_credentials_are_never_replaced(self):
        output = self.root / 'existing'
        arguments = (output, self.root / 'board.sqlite', PROVISION.load_sessions(self.sessions), 'http://127.0.0.1:8790')
        PROVISION.provision(*arguments)
        original = {path.name: path.read_bytes() for path in output.iterdir()}
        with self.assertRaises(FileExistsError):
            PROVISION.provision(*arguments)
        self.assertEqual(original, {path.name: path.read_bytes() for path in output.iterdir()})

    def test_invalid_inputs_leave_no_output(self):
        for url, port in [('http://remote.example', 8790), ('https://user:password@example', 8790),
                          ('https://example:99999', 8790), ('https://example', 0)]:
            with self.subTest(url=url, port=port):
                output = self.root / 'invalid'
                with self.assertRaises(ValueError):
                    PROVISION.provision(output, self.root / 'work.sqlite', self.specifications, url, port)
                self.assertFalse(output.exists())

    def test_unsafe_or_duplicate_session_specs_are_rejected(self):
        for specs in ([{**self.specifications[0], 'name': '../escape'}],
                      [self.specifications[0], self.specifications[0]],
                      [{**self.specifications[0], 'native_chat_id': ''}],
                      [{**self.specifications[0], 'token': 'not-an-input'}]):
            with self.subTest(specs=specs):
                self.sessions.write_text(json.dumps(specs))
                with self.assertRaises(ValueError):
                    PROVISION.load_sessions(self.sessions)

    def preflight(self, url='https://fresh-host.example:9876', existing_mapping=False, existing_path=False, dirty=False):
        source = self.root / 'checkout'
        (source / 'target/release').mkdir(parents=True)
        (source / 'target/release/agent-work-server').write_bytes(b'test-release-binary')
        home = self.root / 'operator'
        home.mkdir()
        layout = {key: self.root / ('installed-' + key) for key in INSTALLER.LAYOUT}
        if existing_path:
            layout['state'].mkdir()
            (layout['state'] / 'work.sqlite').write_bytes(b'previous-data')
        args = argparse.Namespace(expected_commit='a' * 40,
                                  binary_sha256=hashlib.sha256(b'test-release-binary').hexdigest(),
                                  listen_port=9875, url=url, client_user='operator',
                                  sessions_file=self.sessions, install_skills=True)
        commands = []

        def run(command):
            commands.append([str(value) for value in command])
            if 'rev-parse' in command:
                return 'a' * 40
            if 'status' in command and command[0] == 'git':
                return ' M README.md' if dirty else ''
            if command[0] == 'systemctl':
                return 'not-found'
            if command[:3] == ['tailscale', 'serve', 'status']:
                return json.dumps({'TCP': {'9876': {'HTTPS': True}}} if existing_mapping else {})
            return json.dumps({'BackendState': 'Running', 'Self': {'DNSName': 'fresh-host.example.'}})

        operator = SimpleNamespace(pw_uid=os.getuid() or 1000, pw_gid=os.getgid(), pw_dir=str(home))

        def account(name):
            if name == 'operator':
                return operator
            raise KeyError(name)

        with patch.object(INSTALLER, 'SOURCE', source), patch.object(INSTALLER, 'LAYOUT', layout), \
                patch.object(INSTALLER, 'run', side_effect=run), patch.object(INSTALLER.shutil, 'which', return_value='/test/command'), \
                patch.object(INSTALLER.pwd, 'getpwnam', side_effect=account), \
                patch.object(INSTALLER.grp, 'getgrnam', side_effect=KeyError), patch.object(INSTALLER.socket, 'socket') as socket_mock:
            def bind(address):
                if address[1] < 1024:
                    raise PermissionError('Cannot bind privileged host port without root')
            socket_mock.return_value.__enter__.return_value.bind.side_effect = bind
            try:
                result = INSTALLER.preflight(args)
            finally:
                for key, path in layout.items():
                    self.assertEqual(path.exists(), key == 'state' and existing_path)
                if existing_path:
                    self.assertEqual((layout['state'] / 'work.sqlite').read_bytes(), b'previous-data')
                self.assertFalse((home / '.config').exists())
                self.assertTrue(all('useradd' not in command and 'enable' not in command for command in commands))
        return result

    def test_check_only_accepts_another_host_without_writing(self):
        result = self.preflight()
        self.assertEqual(result[4], 9876)

    def test_check_only_does_not_bind_tailscale_https_port(self):
        result = self.preflight(url='https://fresh-host.example')
        self.assertEqual(result[4], 443)

    def test_check_only_rejects_foreign_endpoint(self):
        with self.assertRaisesRegex(ValueError, 'hostname must match'):
            self.preflight(url='https://wrong-host.example:9876')

    def test_check_only_preserves_existing_installation(self):
        with self.assertRaisesRegex(ValueError, 'Existing installation path'):
            self.preflight(existing_path=True)

    def test_check_only_rejects_existing_proxy(self):
        with self.assertRaisesRegex(ValueError, 'already has a Tailscale mapping'):
            self.preflight(existing_mapping=True)

    def test_check_only_rejects_uncommitted_source(self):
        with self.assertRaisesRegex(ValueError, 'working tree changes'):
            self.preflight(dirty=True)


if __name__ == '__main__':
    unittest.main()
