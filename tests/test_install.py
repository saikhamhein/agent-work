"""Check reusable deployment inputs and private output without root changes."""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import sqlite3
import contextlib
import io
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('installer', ROOT / 'deploy/install.py')
INSTALLER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(INSTALLER)
PROVISION = INSTALLER.PROVISION


class InstallationInputs(unittest.TestCase):
    def test_health_probe_accepts_additive_offer_but_rejects_invalid_api(self):
        offer = {'protocol': 2, 'approval_required': True}
        with patch.object(INSTALLER, 'health', return_value=(200, {'status': 'ok', 'api_version': 1, 'client_update': offer})):
            INSTALLER.wait_ready('http://127.0.0.1:1', 'test-only')
        for value in (True, '1', 2):
            with self.subTest(value=value), patch.object(INSTALLER, 'time'), \
                    patch.object(INSTALLER, 'health', return_value=(200, {'status': 'ok', 'api_version': value})), \
                    self.assertRaises(RuntimeError):
                INSTALLER.wait_ready('http://127.0.0.1:1', 'test-only')

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='agent-work-install-test-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.addCleanup(os.umask, os.umask(0o077))
        self.machines = self.root / 'specifications.json'
        self.specifications = [
            {'name': 'host-a', 'machine': 'fresh-host'},
            {'name': 'host-b', 'machine': 'other-host'},
        ]
        self.machines.write_text(json.dumps(self.specifications))

    def test_private_bundles_reuse_specifications_but_not_credentials(self):
        machines = PROVISION.load_machines(self.machines)
        credentials = set()
        for name in ('first-install', 'second-install'):
            output = self.root / name
            manifest = PROVISION.provision(output, self.root / 'work.sqlite', machines,
                                            'https://another-node.example:9443', 9980)
            self.assertEqual(output.stat().st_mode & 0o777, 0o700)
            server = (output / 'server.toml').read_text()
            self.assertIn('listen = "127.0.0.1:9980"', server)
            for item in manifest:
                client = json.loads((output / item['client_file']).read_text())
                self.assertNotIn(client['token'], server)
                self.assertIn(hashlib.sha256(client['token'].encode()).hexdigest(), server)
                self.assertNotIn('session_id', client)
                self.assertNotIn('session_id', server)
                self.assertIn('machine = '+json.dumps(client['machine']), server)
                self.assertEqual(client['url'], 'https://another-node.example:9443')
                credentials.add(client['token'])
            for path in output.iterdir():
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(len(credentials), 4)

    def test_existing_credentials_are_never_replaced(self):
        output = self.root / 'existing'
        arguments = (output, self.root / 'board.sqlite', PROVISION.load_machines(self.machines), 'http://127.0.0.1:8790')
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
                      [{**self.specifications[0], 'name':'other-name'},self.specifications[0]],
                      [{**self.specifications[0], 'machine': '\0'}],
                      [{**self.specifications[0], 'session_id': 'old-credential'}],
                      [{**self.specifications[0], 'token': 'not-an-input'}]):
            with self.subTest(specs=specs):
                self.machines.write_text(json.dumps(specs))
                with self.assertRaises(ValueError):
                    PROVISION.load_machines(self.machines)

    def setup_installation(self, update=False):
        self.source = self.root / 'checkout'
        (self.source / 'target/release').mkdir(parents=True)
        (self.source / 'target/release/agent-work-server').write_bytes(b'test-release-binary')
        (self.source / 'deploy').mkdir()
        (self.source / 'deploy/agent-work.service').write_text('[Service]\nExecStart=%h/.local/bin/agent-work-server\n')
        self.home = self.root / 'operator'
        self.home.mkdir()
        self.layout = {'binary': self.home / '.local/bin/agent-work-server',
                       'config': self.home / '.config/agent-work',
                       'state': self.home / '.local/share/agent-work',
                       'unit': self.home / '.config/systemd/user/agent-work.service'}
        self.args = argparse.Namespace(expected_commit='a' * 40,
                                       binary_sha256=hashlib.sha256(b'test-release-binary').hexdigest(),
                                       listen_port=None, url='https://fresh-host.example:9876',
                                       machines_file=self.machines, update=update, server_health_config=None)
        self.mapping = {}
        self.dirty = False
        self.commands = []
        if update:
            self.layout['state'].mkdir(parents=True)
            self.create_database(self.layout['state'] / 'work.sqlite')
        if update:
            self.layout['config'].mkdir(parents=True)
            (self.layout['config'] / 'server.toml').write_text('listen = "127.0.0.1:9875"\ndatabase = ' + json.dumps(str(self.layout['state'] / 'work.sqlite')) + '\n[[tokens]]\nname = "host-a"\nmachine = "fresh-host"\nsha256 = "' + hashlib.sha256(b'existing-private-token').hexdigest() + '"\n')
            (self.layout['config'] / 'server-health.json').write_text(json.dumps({'url': self.args.url, 'machine': 'fresh-host', 'token': 'existing-private-token'}))
            (self.layout['config'] / 'server-health.json').chmod(0o600)
            (self.layout['config'] / 'client.json').write_text(json.dumps({'url': 'https://unrelated.example', 'machine': 'other-client', 'token': 'unrelated-client-token'}))
            self.layout['binary'].parent.mkdir(parents=True)
            self.layout['binary'].write_bytes(b'old server')
            self.layout['unit'].parent.mkdir(parents=True)
            self.layout['unit'].write_text('old unit')
            self.args.machines_file = None

    def create_database(self, path):
        with contextlib.closing(sqlite3.connect(path)) as database, database:
            database.execute('PRAGMA user_version=2')
            for table in ('sessions', 'projects', 'tasks', 'mappings', 'events', 'idempotency'):
                database.execute('CREATE TABLE ' + table + '(body TEXT)')
            database.execute("INSERT INTO tasks VALUES ('existing work')")

    def fake_run(self, command):
        command = [str(value) for value in command]
        self.commands.append(command)
        if 'rev-parse' in command:
            return 'a' * 40
        if 'status' in command and command[0] == 'git':
            return ' M README.md' if self.dirty else ''
        if command[0] == 'systemctl':
            return 'active' if 'is-active' in command else 'not-found'
        if command[:3] == ['tailscale', 'serve', 'status']:
            return json.dumps(self.mapping)
        if command[:2] == ['tailscale', 'status']:
            return json.dumps({'BackendState': 'Running', 'Self': {'DNSName': 'fresh-host.example.'}})
        if command[0] == 'tailscale' and 'serve' in command:
            self.mapping.setdefault('TCP', {})['9876'] = {'HTTPS': True}
            self.mapping.setdefault('Web', {})['fresh-host.example:9876'] = {'Handlers': {'/': {'Proxy': 'http://127.0.0.1:8790'}}}
        if 'init' in command:
            self.create_database(Path(command[-1]))
        return ''

    @contextlib.contextmanager
    def environment(self):
        with patch.object(INSTALLER, 'SOURCE', self.source), patch.object(INSTALLER, 'USER_DIRECTORY', self.home), \
                patch.object(INSTALLER, 'LAYOUT', self.layout), patch.object(INSTALLER, 'run', side_effect=self.fake_run), \
                patch.object(INSTALLER.shutil, 'which', return_value='/test/command'), \
                patch.object(INSTALLER.os, 'geteuid', return_value=os.getuid() or 1000), \
                patch.object(INSTALLER.socket, 'gethostname', return_value='fresh-host'), \
                patch.object(INSTALLER.socket, 'socket') as socket_mock:
            def bind(address):
                if address[1] < 1024:
                    raise PermissionError('Cannot bind privileged host port without root')
            socket_mock.return_value.__enter__.return_value.bind.side_effect = bind
            yield

    def test_check_only_accepts_another_host_without_writing(self):
        self.setup_installation()
        with self.environment():
            result = INSTALLER.preflight(self.args)
        self.assertEqual(result['https_port'], 9876)
        self.assertEqual(list(self.home.iterdir()), [])
        self.assertTrue(all('useradd' not in command and 'enable' not in command for command in self.commands))

    def test_check_only_does_not_bind_tailscale_https_port(self):
        self.setup_installation()
        self.args.url = 'https://fresh-host.example'
        with self.environment():
            self.assertEqual(INSTALLER.preflight(self.args)['https_port'], 443)

    def test_check_only_rejects_foreign_endpoint(self):
        self.setup_installation()
        self.args.url = 'https://wrong-host.example:9876'
        with self.environment(), self.assertRaisesRegex(ValueError, 'hostname must match'):
            INSTALLER.preflight(self.args)

    def test_fresh_install_preserves_existing_configuration(self):
        self.setup_installation()
        self.layout['config'].mkdir(parents=True)
        original = self.layout['config'] / 'client.json'
        original.write_bytes(b'existing credential')
        original.chmod(0o640)
        before = (original.read_bytes(), original.stat().st_mode, original.stat().st_ino, self.layout['config'].stat().st_mode)
        with self.environment(), patch.object(INSTALLER, 'wait_ready'), \
                patch.object(INSTALLER, 'health', return_value=(401, None)), contextlib.redirect_stdout(io.StringIO()):
            INSTALLER.install(self.args, INSTALLER.preflight(self.args))
        self.assertEqual((original.read_bytes(), original.stat().st_mode, original.stat().st_ino, self.layout['config'].stat().st_mode), before)

    def test_reuses_exact_mapping_and_preserves_other_service(self):
        self.setup_installation()
        self.mapping = {'TCP': {'9876': {'HTTPS': True}, '8787': {'HTTPS': True}},
                        'Web': {'fresh-host.example:9876': {'Handlers': {'/': {'Proxy': 'http://127.0.0.1:8790'}}},
                                'fresh-host.example:8787': {'Handlers': {'/': {'Proxy': 'http://127.0.0.1:8787'}}}}}
        original = json.dumps(self.mapping, sort_keys=True)
        with self.environment():
            self.assertTrue(INSTALLER.preflight(self.args)['mapped'])
        self.assertEqual(json.dumps(self.mapping, sort_keys=True), original)

    def test_check_only_rejects_different_existing_proxy(self):
        self.setup_installation()
        self.mapping = {'TCP': {'9876': {'HTTPS': True}}, 'Web': {'fresh-host.example:9876': {'Handlers': {'/': {'Proxy': 'http://127.0.0.1:9999'}}}}}
        with self.environment(), self.assertRaisesRegex(ValueError, 'different Tailscale mapping'):
            INSTALLER.preflight(self.args)

    def test_check_only_rejects_uncommitted_source(self):
        self.setup_installation()
        self.dirty = True
        with self.environment(), self.assertRaisesRegex(ValueError, 'working tree changes'):
            INSTALLER.preflight(self.args)


    def test_update_preserves_credentials_and_database(self):
        self.setup_installation(update=True)
        client = self.home / '.local/bin/agent-work'
        accepted_client = (ROOT / 'client/agent_work.py').read_bytes()
        client.write_bytes(accepted_client)
        database = self.layout['state'] / 'work.sqlite'
        originals = {path: path.read_bytes() for path in [database, self.layout['config'] / 'server.toml', self.layout['config'] / 'client.json', self.layout['config'] / 'server-health.json']}
        with self.environment(), patch.object(INSTALLER, 'wait_ready'), \
                patch.object(INSTALLER, 'health', return_value=(401, None)), contextlib.redirect_stdout(io.StringIO()):
            prepared = INSTALLER.preflight(self.args)
            INSTALLER.install(self.args, prepared)
        self.assertEqual({path: path.read_bytes() for path in originals}, originals)
        self.assertEqual(self.layout['binary'].read_bytes(), b'test-release-binary')
        self.assertEqual(client.read_bytes(), accepted_client)
        self.assertTrue(any(command[:3] == ['systemctl', '--user', 'restart'] for command in self.commands))
        self.assertFalse(any('sudo' in command or 'useradd' in command for command in self.commands))


    def test_invalid_backend_port_is_rejected_before_binding(self):
        self.setup_installation()
        self.args.listen_port = 65536
        with self.environment(), self.assertRaisesRegex(ValueError, 'listen port'):
            INSTALLER.preflight(self.args)


    def test_fresh_install_refuses_existing_database(self):
        self.setup_installation()
        self.layout['state'].mkdir(parents=True)
        database = self.layout['state'] / 'work.sqlite'
        database.write_bytes(b'existing board')
        with self.environment(), self.assertRaisesRegex(ValueError, 'Existing database'):
            INSTALLER.preflight(self.args)
        self.assertEqual(database.read_bytes(), b'existing board')

    def test_fresh_install_creates_private_machine_config_and_database(self):
        self.setup_installation()
        with self.environment(), patch.object(INSTALLER, 'wait_ready'), \
                patch.object(INSTALLER, 'health', return_value=(401, None)), contextlib.redirect_stdout(io.StringIO()):
            prepared = INSTALLER.preflight(self.args)
            INSTALLER.install(self.args, prepared)
        self.assertFalse((self.layout['config'] / 'client.json').exists())
        client_path = self.layout['config'] / 'server-health.json'
        client = json.loads(client_path.read_text())
        self.assertEqual(client['machine'], 'fresh-host')
        self.assertNotIn('session_id', client)
        self.assertEqual(client_path.stat().st_mode & 0o777, 0o600)
        self.assertEqual((self.layout['state'] / 'work.sqlite').stat().st_mode & 0o777, 0o600)
        self.assertTrue(any('init' in command for command in self.commands))
        self.assertTrue(any(command[:3] == ['systemctl', '--user', 'enable'] for command in self.commands))
        self.assertFalse((self.home / '.local/bin/agent-work').exists())
        self.assertFalse((self.home / '.local/bin/agent-work-update').exists())
        self.assertFalse((self.home / '.agents/skills/agent-work').exists())

    def test_schema3_fingerprint_includes_feedback_without_changing_core_hashes(self):
        path = self.root / 'schema3.sqlite'
        self.create_database(path)
        original = INSTALLER.HELPERS.fingerprint(path)
        with contextlib.closing(sqlite3.connect(path)) as database, database:
            for table in ('feedback', 'feedback_comments', 'feedback_votes'):
                database.execute('CREATE TABLE ' + table + '(body TEXT)')
            database.execute('PRAGMA user_version=3')
        updated = INSTALLER.HELPERS.fingerprint(path)
        self.assertEqual({key: updated[key] for key in original}, original)
        self.assertEqual(set(updated) - set(original), {'feedback', 'feedback_comments', 'feedback_votes'})
        with contextlib.closing(sqlite3.connect(path)) as database, database:
            database.execute("INSERT INTO feedback VALUES ('preserve this feedback')")
        self.assertNotEqual(INSTALLER.HELPERS.fingerprint(path)['feedback'], updated['feedback'])


    def test_fresh_install_preserves_unrelated_default_client_symlink(self):
        self.setup_installation()
        self.layout['config'].mkdir(parents=True, mode=0o750)
        target = self.root / 'other-server-client.json'
        target.write_bytes(b'other service credential, not parsed by server installer')
        target.chmod(0o600)
        client = self.layout['config'] / 'client.json'
        client.symlink_to(target)
        before = (client.readlink(), client.lstat().st_ino, target.read_bytes(), target.stat().st_mode)
        with self.environment(), patch.object(INSTALLER, 'wait_ready'), \
                patch.object(INSTALLER, 'health', return_value=(401, None)), contextlib.redirect_stdout(io.StringIO()):
            INSTALLER.install(self.args, INSTALLER.preflight(self.args))
        self.assertEqual((client.readlink(), client.lstat().st_ino, target.read_bytes(), target.stat().st_mode), before)

    def test_missing_dedicated_health_config_never_falls_back_to_default_client(self):
        self.setup_installation(update=True)
        (self.layout['config'] / 'server-health.json').unlink()
        with self.environment(), self.assertRaisesRegex(ValueError, 'Dedicated server health'):
            INSTALLER.preflight(self.args)
        self.assertFalse(any('restart' in command for command in self.commands))

    def test_default_client_and_alias_cannot_be_selected_for_server_health(self):
        self.setup_installation(update=True)
        client = self.layout['config'] / 'client.json'
        alias = self.root / 'credential-alias.json'
        alias.symlink_to(client)
        for path in (client, alias):
            self.args.server_health_config = path
            with self.subTest(path=path), self.environment(), self.assertRaisesRegex(ValueError, 'default client.json'):
                INSTALLER.preflight(self.args)

    def test_health_token_is_checked_against_local_server_before_probing(self):
        self.setup_installation(update=True)
        credential = self.layout['config'] / 'server-health.json'
        credential.write_text(json.dumps({'url': self.args.url, 'machine': 'fresh-host', 'token': 'WRONG-SECRET-SENTINEL'}))
        with self.environment(), patch.object(INSTALLER, 'health') as probe:
            with self.assertRaises(ValueError) as rejected:
                INSTALLER.preflight(self.args)
            self.assertNotIn('WRONG-SECRET-SENTINEL', str(rejected.exception))
            probe.assert_not_called()

    def test_explicit_provisioned_health_config_preserved_and_used(self):
        self.setup_installation(update=True)
        original = self.layout['config'] / 'server-health.json'
        selected = self.root / 'provisioned-local-machine.json'
        original.rename(selected)
        self.args.server_health_config = selected
        before = selected.read_bytes(), selected.stat().st_mode
        with self.environment(), patch.object(INSTALLER, 'wait_ready') as ready, \
                patch.object(INSTALLER, 'health', return_value=(401, None)), contextlib.redirect_stdout(io.StringIO()):
            INSTALLER.install(self.args, INSTALLER.preflight(self.args))
        self.assertEqual((selected.read_bytes(), selected.stat().st_mode), before)
        self.assertTrue(ready.call_args_list)
        self.assertTrue(all(call.args[1] == 'existing-private-token' for call in ready.call_args_list))
        self.assertFalse(original.exists())


    def test_linked_client_refuses_server_preflight_before_mutation(self):
        self.setup_installation()
        payload = self.source / 'client.py'
        payload.write_text('existing client bytes')
        client = self.home / '.local/bin/agent-work'
        client.parent.mkdir(parents=True)
        client.symlink_to(payload)
        with self.environment(), self.assertRaises(ValueError):
            INSTALLER.preflight(self.args)
        self.assertEqual(client.readlink(), payload)
        self.assertFalse(self.layout['config'].exists())
        self.assertFalse(self.commands)

    def test_root_is_rejected_even_for_check_only(self):
        self.setup_installation()
        with self.environment(), patch.object(INSTALLER.os, 'geteuid', return_value=0), \
                self.assertRaisesRegex(ValueError, 'without sudo'):
            INSTALLER.preflight(self.args)


if __name__ == '__main__':
    unittest.main()
