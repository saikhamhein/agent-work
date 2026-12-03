"""Isolated release updater, enrollment and scheduler regression checks. No live enrollment."""
import importlib.util
import json
import os
from pathlib import Path
import plistlib
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def load(name, file):
    spec = importlib.util.spec_from_file_location(name, ROOT / 'deploy' / file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


U = load('updater_test', 'client-update.py')
E = load('enrollment_test', 'client-enrollment.py')
I = load('installer_test', 'install-client.py')


class ReleaseUpdates(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='agent-work-update-')
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name)
        self.home = self.base / 'home with spaces'
        self.home.mkdir()
        self.source = self.base / 'source'
        (self.source / 'client').mkdir(parents=True)
        (self.source / 'skill/agent-work').mkdir(parents=True)
        (self.source / 'client/agent_work.py').write_text('#!/usr/bin/env python3\nprint("client help")\n')
        (self.source / 'skill/agent-work/SKILL.md').write_text('shared skill initial')
        self.root = self.home / '.local/share/agent-work/client-bundles'
        E.enroll(self.home, self.source, platform='linux')
        self.initial = U.selected(self.root)
        self.config = self.home / '.config/agent-work/client.json'
        self.config.parent.mkdir(parents=True)
        self.config.write_bytes(b'{"url":"http://127.0.0.1:8790","token":"private-sentinel","machine":"test"}\n')
        self.config.chmod(0o600)
        self.config_bytes = self.config.read_bytes()
        self.bundle = self.base / 'release.zip'
        self.tag = 'v1.2.3'
        (self.source / 'skill/agent-work/SKILL.md').write_text('shared skill release')
        U.build_bundle(self.source, self.tag, self.bundle)
        self.calls = []

    def fake_gh(self, arguments):
        self.calls.append(arguments)
        if arguments[:2] == ['release', 'view']:
            return json.dumps({'tagName': self.tag, 'isDraft': False, 'isPrerelease': False,
                               'publishedAt': '2026-12-03T00:00:00Z',
                               'assets': [{'name': 'agent-work-client-' + self.tag + '.zip', 'size': self.bundle.stat().st_size}]}).encode()
        Path(arguments[arguments.index('--output') + 1]).write_bytes(self.bundle.read_bytes())
        return b''

    def run_update(self, **kwargs):
        with patch.object(U, 'gh', side_effect=self.fake_gh), patch.object(U, 'compatible_service'):
            return U.update(self.home, **kwargs)

    def assert_preserved(self):
        self.assertEqual(self.config.read_bytes(), self.config_bytes)
        self.assertEqual(stat.S_IMODE(self.config.stat().st_mode), 0o600)
        self.assertFalse(list(self.root.glob('.download-*')))

    def rewrite(self, transform):
        with zipfile.ZipFile(self.bundle) as z:
            contents = {name: z.read(name) for name in z.namelist()}
        transform(contents)
        self.bundle.unlink()
        with zipfile.ZipFile(self.bundle, 'w') as z:
            for name, value in contents.items():
                z.writestr(name, value)

    def test_success_noop_next_release_and_explicit_rollback(self):
        self.assertIn('Activated', self.run_update())
        self.assertEqual(U.selected(self.root).name, self.tag)
        self.assertEqual((self.home / '.agents/skills/agent-work/SKILL.md').read_text(), 'shared skill release')
        self.assertEqual(U.selected(self.root, 'previous'), self.initial)
        self.calls.clear()
        self.assertIn('already', self.run_update())
        self.assertEqual(len(self.calls), 1)
        self.bundle.unlink()
        self.tag = 'v1.2.4'
        U.build_bundle(self.source, self.tag, self.bundle)
        self.assertIn('Activated', self.run_update())
        self.assertEqual(U.selected(self.root, 'previous').name, 'v1.2.3')
        self.assertIn('Rolled back', U.update(self.home, rollback=True))
        self.assertEqual(U.selected(self.root).name, 'v1.2.3')
        self.assertIn('paused by rollback', self.run_update())
        self.assertEqual(U.selected(self.root).name, 'v1.2.3')
        self.bundle.unlink()
        self.tag = 'v1.2.5'
        U.build_bundle(self.source, self.tag, self.bundle)
        self.assertIn('Activated', self.run_update())
        self.assert_preserved()

    def test_automatic_downgrade_is_refused(self):
        self.run_update()
        self.tag = 'v1.1.0'
        self.assertIn('already', self.run_update())
        self.assertEqual(U.selected(self.root).name, 'v1.2.3')

    def test_check_only_downloads_validates_but_does_not_activate(self):
        self.assertIn('no activation', self.run_update(check_only=True))
        self.assertEqual(U.selected(self.root), self.initial)
        self.assertFalse((self.root / 'versions/v1.2.3').exists())
        self.assert_preserved()

    def test_hash_mismatch_and_invalid_candidate_retain_current(self):
        self.rewrite(lambda files: files.update({'SKILL.md': b'tampered'}))
        with self.assertRaisesRegex(ValueError, 'hash mismatch'):
            self.run_update()
        self.assertEqual(U.selected(self.root), self.initial)
        self.bundle.unlink()
        (self.source / 'client/agent_work.py').write_text('raise RuntimeError("private candidate error")')
        U.build_bundle(self.source, self.tag, self.bundle)
        with self.assertRaisesRegex(ValueError, 'help validation'):
            self.run_update()
        self.assertEqual(U.selected(self.root), self.initial)
        self.assert_preserved()

    def test_api_range_version_and_unknown_manifest_fields_refused(self):
        original = self.bundle.read_bytes()
        changes = [{'server_api': {'min': 1, 'max': 2}}, {'version': 'v9.0.0'}, {'script': 'evil.py'}]
        for change in changes:
            self.bundle.write_bytes(original)
            def change_manifest(files):
                value = json.loads(files['manifest.json'])
                value.update(change)
                files['manifest.json'] = json.dumps(value).encode()
            self.rewrite(change_manifest)
            with self.assertRaises(ValueError):
                self.run_update()
        self.assertEqual(U.selected(self.root), self.initial)

    def test_archive_paths_duplicates_symlinks_and_size_refused(self):
        original = self.bundle.read_bytes()
        for extra in ('../escape', '/absolute', 'unexpected', 'SKILL.md'):
            self.bundle.write_bytes(original)
            with zipfile.ZipFile(self.bundle, 'a') as z:
                z.writestr(extra, b'bad')
            with self.assertRaisesRegex(ValueError, 'archive paths'):
                self.run_update()
        self.bundle.write_bytes(original)
        with zipfile.ZipFile(self.bundle) as z:
            contents = {name: z.read(name) for name in z.namelist()}
        self.bundle.unlink()
        with zipfile.ZipFile(self.bundle, 'w') as z:
            for name, value in contents.items():
                item = zipfile.ZipInfo(name)
                item.create_system = 3
                item.external_attr = (stat.S_IFLNK | 0o777) << 16
                z.writestr(item, value)
        with self.assertRaisesRegex(ValueError, 'ordinary files'):
            self.run_update()
        self.bundle.write_bytes(b'X' * (U.MAX_BUNDLE + 1))
        with self.assertRaisesRegex(ValueError, 'bounded'):
            self.run_update()
        self.assertEqual(U.selected(self.root), self.initial)
        self.assertFalse((self.root / 'escape').exists())

    def test_second_process_cannot_update_while_locked(self):
        with U.locked(self.root), self.assertRaisesRegex(ValueError, 'Another client update'):
            self.run_update()
        self.assertEqual(U.selected(self.root), self.initial)

    def test_activation_failure_restores_current_and_previous(self):
        original = U.smoke
        def smoke(path):
            if path == self.root / 'current':
                raise ValueError('simulated activation failure')
            original(path)
        with patch.object(U, 'smoke', side_effect=smoke), self.assertRaisesRegex(ValueError, 'activation failure'):
            self.run_update()
        self.assertEqual(U.selected(self.root), self.initial)
        self.assertFalse((self.root / 'previous').exists())
        self.assert_preserved()

    def test_interrupted_download_and_missing_gh_keep_current(self):
        def interrupted(arguments):
            if arguments[:2] == ['release', 'view']:
                return self.fake_gh(arguments)
            raise ValueError('network unavailable')
        with patch.object(U, 'gh', side_effect=interrupted), self.assertRaises(ValueError):
            U.update(self.home)
        self.assertEqual(U.selected(self.root), self.initial)
        with patch.object(U.subprocess, 'run', side_effect=FileNotFoundError('private auth details')):
            with self.assertRaisesRegex(ValueError, 'unavailable') as error:
                U.gh(['release', 'view'])
            self.assertNotIn('private', str(error.exception))
        self.assert_preserved()

    def test_only_published_stable_semantic_releases_are_eligible(self):
        for changes in ({'isDraft': True}, {'isPrerelease': True}, {'publishedAt': None},
                        {'tagName': 'main'}, {'tagName': 'v1.2.3-rc.1'}, {'tagName': 'v01.2.3'}):
            value = json.loads(self.fake_gh(['release', 'view']))
            value.update(changes)
            with patch.object(U, 'gh', return_value=json.dumps(value).encode()), self.assertRaises(ValueError):
                U.latest_release()

    def test_health_checks_api_without_writing_config_or_exposing_token(self):
        manifest = U.manifest('v1.2.3', {n: b'' for n in U.FILES})
        from io import BytesIO
        for api in (1, 2, True):
            with patch.object(U.urllib.request, 'build_opener') as build:
                build.return_value.open.return_value = BytesIO(json.dumps({'status': 'ok', 'api_version': api}).encode())
                if api == 1 and type(api) is int:
                    U.compatible_service(self.config, manifest)
                    request = build.return_value.open.call_args.args[0]
                    self.assertEqual(request.full_url, 'http://127.0.0.1:8790/v1/health')
                    self.assertEqual(request.get_header('Authorization'), 'Bearer private-sentinel')
                else:
                    with self.assertRaisesRegex(ValueError, 'deferred') as error:
                        U.compatible_service(self.config, manifest)
                    self.assertNotIn('private-sentinel', str(error.exception))
        self.assert_preserved()

    def test_unavailable_service_prevents_activation(self):
        with patch.object(U, 'gh', side_effect=self.fake_gh), patch.object(U.urllib.request, 'build_opener') as build:
            build.return_value.open.side_effect = OSError('private-sentinel')
            with self.assertRaisesRegex(ValueError, 'deferred'):
                U.update(self.home)
        self.assertEqual(U.selected(self.root), self.initial)

    def test_missing_config_explicit_or_default_defers_update(self):
        with patch.object(U, 'gh', side_effect=self.fake_gh):
            with self.assertRaisesRegex(ValueError, 'service file is unavailable'):
                U.update(self.home, config=self.home / 'missing-custom-config.json')
            self.config.unlink()
            with self.assertRaisesRegex(ValueError, 'service file is unavailable'):
                U.update(self.home)
        self.assertEqual(U.selected(self.root), self.initial)

    def test_bundle_is_deterministic(self):
        second = self.base / 'second.zip'
        U.build_bundle(self.source, self.tag, second)
        self.assertEqual(self.bundle.read_bytes(), second.read_bytes())

    def test_reenrollment_keeps_selected_release_and_config(self):
        self.run_update()
        E.enroll(self.home, self.source, update=True, platform='linux')
        self.assertEqual(U.selected(self.root).name, 'v1.2.3')
        self.assert_preserved()


class Enrollment(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='agent-work-enroll-')
        self.addCleanup(self.temporary.cleanup)
        self.home = Path(self.temporary.name) / 'home with spaces'
        self.home.mkdir()

    def test_check_only_writes_nothing(self):
        I.install_client(self.home, enable_auto_update=True, check_only=True)
        self.assertEqual(list(self.home.iterdir()), [])

    def test_direct_conversion_preserves_discovery_links_and_rolls_back(self):
        executable, shared = I.install_client(self.home)
        skill_link = self.home / '.agents/skills/agent-work'
        link_before = skill_link.readlink()
        with self.assertRaisesRegex(ValueError, '--update'):
            I.install_client(self.home, enable_auto_update=True)
        I.install_client(self.home, update=True, enable_auto_update=True)
        self.assertTrue(executable.is_symlink())
        self.assertTrue((shared / 'SKILL.md').is_symlink())
        self.assertEqual(skill_link.readlink(), link_before)
        result = subprocess.run([str(executable), '--help'], capture_output=True)
        self.assertEqual(result.returncode, 0)
        with self.assertRaisesRegex(ValueError, 'release bundles'):
            I.install_client(self.home, update=True)

    def test_conversion_failure_restores_original_files(self):
        executable, shared = I.install_client(self.home)
        before = (executable.read_bytes(), (shared / 'SKILL.md').read_bytes())
        original_replace = E.os.replace
        def fail_updater(source, destination):
            if Path(destination).name == 'agent-work-update':
                raise OSError('simulated disk failure')
            original_replace(source, destination)
        with patch.object(E.os, 'replace', side_effect=fail_updater), self.assertRaises(OSError):
            E.enroll(self.home, ROOT, update=True, platform='linux')
        self.assertFalse(executable.is_symlink())
        self.assertFalse((shared / 'SKILL.md').is_symlink())
        self.assertEqual(before, (executable.read_bytes(), (shared / 'SKILL.md').read_bytes()))
        self.assertFalse((self.home / '.local/share/agent-work/client-bundles').exists())

    def crash_enrollment(self, boundary='entrypoint'):
        code = """
import importlib.util, os, sys
from pathlib import Path
spec = importlib.util.spec_from_file_location('enrollment', sys.argv[1])
e = importlib.util.module_from_spec(spec)
spec.loader.exec_module(e)
home, source, boundary = Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4]
original = e.UPDATER.atomic_link
if boundary == 'entrypoint':
    def crash(path, target):
        original(path, target)
        if path == home / '.local/bin/agent-work':
            os._exit(77)
    e.UPDATER.atomic_link = crash
else:
    original_rename = e.Path.rename
    def crash(path, target):
        result = original_rename(path, target)
        if Path(target).name == 'client-bundles':
            os._exit(78)
        return result
    e.Path.rename = crash
e.enroll(home, source, update=True, platform='linux')
"""
        return subprocess.run([sys.executable, '-c', code, str(ROOT / 'deploy/client-enrollment.py'),
                               str(self.home), str(ROOT), boundary], capture_output=True, timeout=20)

    def test_forced_exit_recovers_entrypoints_and_preserves_private_files(self):
        executable, shared = I.install_client(self.home)
        private = self.home / '.config/agent-work/client.json'
        session = private.parent / 'sessions/chat.json'
        session.parent.mkdir(parents=True)
        private.write_bytes(b'private-config-sentinel')
        session.write_bytes(b'private-session-sentinel')
        private.chmod(0o600)
        before = executable.read_bytes()
        result = self.crash_enrollment()
        self.assertEqual(result.returncode, 77, result.stderr)
        self.assertTrue(executable.is_symlink())
        self.assertFalse((shared / 'SKILL.md').is_symlink())
        self.assertEqual(executable.read_bytes(), before)
        E.enroll(self.home, ROOT, update=True, platform='linux')
        self.assertTrue((shared / 'SKILL.md').is_symlink())
        self.assertEqual(private.read_bytes(), b'private-config-sentinel')
        self.assertEqual(session.read_bytes(), b'private-session-sentinel')
        self.assertEqual(stat.S_IMODE(private.stat().st_mode), 0o600)
        self.assertFalse((self.home / '.local/share/agent-work/.client-enrollment.json').exists())

    def test_forced_exit_before_current_link_recovers(self):
        I.install_client(self.home)
        result = self.crash_enrollment('root-created')
        self.assertEqual(result.returncode, 78, result.stderr)
        E.enroll(self.home, ROOT, update=True, platform='linux')
        self.assertTrue((self.home / '.local/bin/agent-work').is_symlink())

    def test_interrupted_enrollment_refuses_intervening_foreign_edit(self):
        _, shared = I.install_client(self.home)
        self.assertEqual(self.crash_enrollment().returncode, 77)
        (shared / 'SKILL.md').write_bytes(b'foreign edit after interruption')
        with self.assertRaisesRegex(ValueError, 'destination was changed'):
            E.enroll(self.home, ROOT, update=True, platform='linux')
        self.assertEqual((shared / 'SKILL.md').read_bytes(), b'foreign edit after interruption')

    def test_foreign_links_and_scheduler_conflicts_refused_before_mutation(self):
        unit = self.home / '.config/systemd/user/agent-work-client-update.timer'
        unit.parent.mkdir(parents=True)
        unit.write_text('unrelated timer')
        with self.assertRaisesRegex(ValueError, 'existing updater or scheduler'):
            E.enroll(self.home, ROOT, platform='linux')
        self.assertFalse((self.home / '.local').exists())

    def test_schedulers_are_daily_and_pass_paths_as_arguments(self):
        linux = E.scheduler_files(self.home, 'linux')
        self.assertIn(b'OnCalendar=daily', next(v for k, v in linux.items() if k.suffix == '.timer'))
        service = next(v for k, v in linux.items() if k.suffix == '.service')
        self.assertIn(('"' + str(self.home / '.local/bin/agent-work-update') + '"').encode(), service)
        mac = E.scheduler_files(self.home, 'darwin', self.home / 'custom config.json')
        value = plistlib.loads(next(iter(mac.values())))
        self.assertEqual(value['StartInterval'], 86400)
        self.assertEqual(value['ProgramArguments'][-2:], ['--config', str(self.home / 'custom config.json')])
        self.assertNotIn('token', str(value))


if __name__ == '__main__':
    unittest.main()
