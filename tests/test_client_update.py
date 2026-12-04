"""Consent and legacy migration checks, isolated from installed clients and credentials."""
import copy
import hashlib
import importlib.util
from io import BytesIO
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


U = load('consent_update', ROOT / 'deploy/client-update.py')
OLD = load('legacy_update', ROOT / 'tests/fixtures/client_update_v1.py')
I = load('consent_install', ROOT / 'deploy/install-client.py')


def bundle(extra=''):
    files = {'agent_work.py': '#!/usr/bin/env python3\nprint("client help")\n' + extra,
             'client-update.py': '#!/usr/bin/env python3\nprint("updater help")\n', 'SKILL.md': 'shared skill' + extra}
    return rehash({'protocol': 2, 'files': {n: {'content': c} for n, c in files.items()}})


def rehash(value):
    for entry in value['files'].values():
        entry['sha256'] = U.sha(entry['content'].encode())
    value['release'] = U.release_id({n: e['sha256'] for n, e in value['files'].items()})
    return value


class ConsentUpdates(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='agent-work-consent-')
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name) / 'home with spaces'
        self.home.mkdir()
        self.root, self.links = U.locations(self.home)
        self.config = self.home / '.config/agent-work/client.json'
        self.config.parent.mkdir(parents=True)
        self.config.write_text(json.dumps({'url': 'http://127.0.0.1:8790', 'token': 'private-sentinel', 'machine': 'test'}))
        self.config.chmod(0o600)
        self.private_before = self.config.read_bytes()
        self.value = bundle()
        self.calls = []
        self.request_patch = patch.object(U, 'request', side_effect=self.request)
        self.request_patch.start()
        self.addCleanup(self.request_patch.stop)

    def request(self, config, origin, path, limit=U.MAX_BUNDLE, headers=None):
        self.calls.append(path)
        if path == '/v1/client-release/offer':
            return {'protocol': 2, 'release': self.value['release'], 'approval_required': True,
                    'available': True, 'deferred': False, 'components': ['client', 'updater', 'skill']}
        if path == '/v1/client-release':
            return copy.deepcopy(self.value)
        if path == '/v1/health':
            return {'status': 'ok', 'api_version': 1}
        self.fail('Unexpected fetch ' + path)

    def enroll(self):
        return U.update(self.home, self.value['release'], enroll=True)

    def assert_private(self):
        self.assertEqual(self.config.read_bytes(), self.private_before)
        self.assertEqual(stat.S_IMODE(self.config.stat().st_mode), 0o600)

    def legacy(self, direct=False):
        cli = self.home / '.local/bin/agent-work'
        skill = self.home / '.local/share/agent-work/skill/agent-work/SKILL.md'
        updater = self.home / '.local/bin/agent-work-update'
        cli.parent.mkdir(parents=True)
        skill.parent.mkdir(parents=True)
        contents = {'agent_work.py': b'legacy client', 'SKILL.md': b'legacy skill'}
        if direct:
            cli.write_bytes(contents['agent_work.py'])
            skill.write_bytes(contents['SKILL.md'])
        else:
            version = self.root / 'versions/v0.2.0'
            version.mkdir(parents=True)
            for n, data in contents.items():
                (version / n).write_bytes(data)
            (version / 'manifest.json').write_bytes(OLD.json_bytes(OLD.manifest('v0.2.0', contents)))
            (self.root / 'current').symlink_to('versions/v0.2.0')
            cli.symlink_to(self.root / 'current/agent_work.py')
            skill.symlink_to(self.root / 'current/SKILL.md')
        updater.write_bytes((ROOT / 'tests/fixtures/client_update_v1.py').read_bytes())
        for name in ('.agents', '.claude'):
            path = self.home / name / 'skills/agent-work'
            path.parent.mkdir(parents=True)
            path.symlink_to(skill.parent)
        timer = self.home / '.config/systemd/user/agent-work-client-update.timer'
        timer.parent.mkdir(parents=True)
        timer.write_text('legacy timer fixture')
        return cli, skill, updater

    def test_check_is_metadata_only_and_writes_nothing(self):
        before = sorted(str(p.relative_to(self.home)) for p in self.home.rglob('*'))
        with patch.object(U, 'stage', side_effect=AssertionError('stage')), patch.object(U, 'smoke', side_effect=AssertionError('execute')):
            value = U.check(self.home)
        self.assertEqual(value['release'], self.value['release'])
        self.assertEqual(self.calls, ['/v1/client-release/offer'])
        self.assertEqual(before, sorted(str(p.relative_to(self.home)) for p in self.home.rglob('*')))

    def test_missing_invalid_and_wrong_approval_never_stage(self):
        for approval in (None, '', True, 'bad', 'a' * 64):
            with self.subTest(approval=approval), patch.object(U, 'stage', side_effect=AssertionError('stage')), self.assertRaises(ValueError):
                U.update(self.home, approval, enroll=True)
            self.assertFalse(self.root.exists())
        self.assertNotIn('/v1/client-release', self.calls)

    def test_approval_offer_changed_before_fetch_does_not_download(self):
        accepted = self.value['release']
        self.value = bundle('# changed\n')
        with self.assertRaisesRegex(ValueError, 'offer.*changed'):
            U.update(self.home, accepted, enroll=True)
        self.assertNotIn('/v1/client-release', self.calls)
        self.assertFalse(self.root.exists())

    def test_approval_changed_between_metadata_and_bundle_never_executes(self):
        accepted = self.value['release']
        request = self.request
        def raced(config, origin, path, *args):
            if path == '/v1/client-release':
                self.value = bundle('# race\n')
            return request(config, origin, path, *args)
        with patch.object(U, 'request', side_effect=raced), patch.object(U, 'smoke', side_effect=AssertionError('execution')), self.assertRaisesRegex(ValueError, 'offer.*changed'):
            U.update(self.home, accepted, enroll=True)
        self.assertFalse(self.root.exists())

    def test_approved_enrollment_and_update_switch_complete_bundle(self):
        first = self.enroll()
        self.assertEqual(U.installed(self.root), first['installed'])
        self.assertEqual(U.enrollment(self.root)['origin'], 'http://127.0.0.1:8790')
        for path, target in self.links.items():
            self.assertEqual(path.readlink(), target)
        self.assertEqual((self.home / '.agents/skills/agent-work/SKILL.md').read_text(), 'shared skill')
        self.value = bundle('# second\n')
        result = U.update(self.home, self.value['release'])
        self.assertEqual(result['previous'], first['installed'])
        self.assertEqual((self.root / 'previous').readlink(), Path('versions') / first['installed'])
        self.assertEqual(U.status(self.home)['installed'], self.value['release'])
        self.assert_private()

    def test_apply_without_enrollment_requires_explicit_migration(self):
        self.legacy()
        with self.assertRaisesRegex(ValueError, 'enrollment or migration'):
            U.update(self.home, self.value['release'])
        self.assertEqual(U.installed(self.root), 'v0.2.0')

    def test_legacy_migration_stops_timer_and_preserves_config_and_old_bundle(self):
        cli, skill, old_updater = self.legacy()
        legacy_bytes = old_updater.read_bytes()
        with patch.object(U, 'stop_legacy_timer') as stop:
            self.enroll()
        stop.assert_called_once()
        self.assertTrue(old_updater.is_symlink())
        self.assertEqual(U.selection(self.root, 'previous'), Path('versions/v0.2.0'))
        backup = json.loads((self.root / 'bootstrap-backup.json').read_text())
        saved = backup['entries']['.local/bin/agent-work-update']['before']
        self.assertEqual(U.base64.b64decode(saved[1]), legacy_bytes)
        self.assertEqual((self.root / 'versions/v0.2.0/agent_work.py').read_bytes(), b'legacy client')
        self.assert_private()

    def test_direct_migration_retains_originals_in_backup(self):
        self.legacy(direct=True)
        with patch.object(U, 'stop_legacy_timer'):
            self.enroll()
        backup = json.loads((self.root / 'bootstrap-backup.json').read_text())
        saved = backup['entries']['.local/bin/agent-work']['before']
        self.assertEqual(U.base64.b64decode(saved[1]), b'legacy client')
        self.assert_private()

    def test_timer_stop_failure_leaves_legacy_active_without_candidate_execution(self):
        paths = self.legacy()
        originals = [U.snapshot(p) for p in paths]
        with patch.object(U, 'stop_legacy_timer', side_effect=OSError('permission denied')), patch.object(U, 'smoke', side_effect=AssertionError('execution')), self.assertRaises(OSError):
            self.enroll()
        self.assertEqual(originals, [U.snapshot(p) for p in paths])
        self.assertEqual(U.installed(self.root), 'v0.2.0')
        self.assertIsNone(U.enrollment(self.root))

    def test_linux_migration_disables_timer_and_stops_existing_service(self):
        self.legacy()
        with patch.object(U.subprocess, 'run') as run:
            U.stop_legacy_timer(self.home, 'linux')
        self.assertEqual([call.args[0] for call in run.call_args_list], [
            ['systemctl', '--user', 'disable', '--now', 'agent-work-client-update.timer'],
            ['systemctl', '--user', 'stop', 'agent-work-client-update.service']])
        self.assertFalse(any('enable' in call.args[0] for call in run.call_args_list))

    def test_mac_migration_removes_recognized_job_after_success_and_retains_backup(self):
        path = self.home / 'Library/LaunchAgents/com.agent-work.client-update.plist'
        path.parent.mkdir(parents=True)
        raw = U.plistlib.dumps({'Label': 'com.agent-work.client-update',
                               'ProgramArguments': [sys.executable, str(self.home / '.local/bin/agent-work-update')],
                               'StartInterval': 86400})
        path.write_bytes(raw)
        with patch.object(U.subprocess, 'run') as run:
            U.stop_legacy_timer(self.home, 'darwin')
            U.stop_legacy_timer(self.home, 'darwin')
        run.assert_called_once()
        self.assertEqual(run.call_args.args[0][:2], ['launchctl', 'bootout'])
        self.assertFalse(path.exists())
        self.assertEqual((self.root / 'legacy-scheduler-backups' / path.name).read_bytes(), raw)

    def test_mac_stop_failure_is_not_treated_as_unloaded(self):
        path = self.home / 'Library/LaunchAgents/com.agent-work.client-update.plist'
        path.parent.mkdir(parents=True)
        path.write_bytes(U.plistlib.dumps({'Label': 'com.agent-work.client-update',
            'ProgramArguments': [sys.executable, str(self.home / '.local/bin/agent-work-update')]}))
        with patch.object(U.subprocess, 'run', side_effect=subprocess.CalledProcessError(3, 'launchctl')), self.assertRaises(subprocess.CalledProcessError):
            U.stop_legacy_timer(self.home, 'darwin')
        self.assertTrue(path.exists())

    def test_incompatible_health_retains_active_release_without_candidate_execution(self):
        self.enroll()
        before = U.installed(self.root)
        original = self.request
        def incompatible(config, origin, path, *args):
            return {'status': 'ok', 'api_version': 2} if path == '/v1/health' else original(config, origin, path, *args)
        with patch.object(U, 'request', side_effect=incompatible), patch.object(U, 'smoke', side_effect=AssertionError('execution')), self.assertRaisesRegex(ValueError, 'compatibility'):
            U.update(self.home, self.value['release'])
        self.assertEqual(U.installed(self.root), before)

    def test_no_timer_created_on_fresh_enrollment(self):
        self.enroll()
        self.assertFalse((self.home / '.config/systemd').exists())
        self.assertFalse((self.home / 'Library').exists())

    def test_later_preserves_install_and_deferral_survives_failed_checks(self):
        self.enroll()
        before = (self.root / 'current').readlink()
        value = U.later(self.home, self.value['release'])
        self.assertLessEqual(value['until'] - U.time.time(), 43200)
        with patch.object(U, 'request', side_effect=ValueError('offline')), self.assertRaises(ValueError):
            U.check(self.home)
        self.assertEqual(json.loads((self.root / 'deferred.json').read_text()), value)
        self.assertEqual((self.root / 'current').readlink(), before)
        self.assertIsNone(U.deferred(self.root, 'https://other.example'))
        with patch.object(U.time, 'time', return_value=value['until'] + 1):
            self.assertIsNone(U.deferred(self.root, value['origin']))

    def test_changed_config_origin_or_custom_config_path_is_refused(self):
        self.enroll()
        alternate = self.home / 'alternate.json'
        alternate.write_bytes(self.config.read_bytes())
        with self.assertRaisesRegex(ValueError, 'Pinned'):
            U.check(self.home, alternate)
        self.config.write_text(json.dumps({'url': 'https://other.example', 'token': 'private-sentinel'}))
        with self.assertRaisesRegex(ValueError, 'Pinned'):
            U.update(self.home, self.value['release'])

    def test_concurrent_initial_enrollment_cannot_replace_another_origin_pin(self):
        first = self.value
        second = bundle('# competing enrollment\n')
        other_config = self.home / 'other-config.json'
        other_config.write_text(json.dumps({'url': 'https://second.example', 'token': 'other-token'}))
        fetched = []
        def fetch(config, origin, approved):
            fetched.append(origin)
            if config == self.config:
                U.update(self.home, second['release'], other_config, enroll=True)
                return first
            return second
        with patch.object(U, 'approved_bundle', side_effect=fetch), self.assertRaisesRegex(ValueError, 'Pinned'):
            U.update(self.home, first['release'], self.config, enroll=True)
        self.assertEqual(U.enrollment(self.root)['origin'], 'https://second.example')
        self.assertEqual(U.installed(self.root), second['release'])
        self.assertEqual(fetched, ['http://127.0.0.1:8790', 'https://second.example'])

    def test_config_change_during_initial_fetch_is_refused_before_stage(self):
        def fetch(*args):
            self.config.write_text(json.dumps({'url': 'https://changed.example', 'token': 'changed-token'}))
            return self.value
        with patch.object(U, 'approved_bundle', side_effect=fetch), patch.object(U, 'stage', side_effect=AssertionError('staging')), self.assertRaisesRegex(ValueError, 'Pinned'):
            U.update(self.home, self.value['release'], enroll=True)
        self.assertIsNone(U.enrollment(self.root))
        self.assertIsNone(U.installed(self.root))

    def test_smoke_must_not_modify_approved_payload(self):
        def changed(candidate):
            (candidate / 'SKILL.md').write_text('changed during smoke')
        with patch.object(U, 'smoke', side_effect=changed), self.assertRaisesRegex(ValueError, 'local changes'):
            self.enroll()
        self.assertIsNone(U.installed(self.root))

    def test_plaintext_nonliteral_hosts_redirect_origins_and_url_credentials_refused(self):
        for url in ('http://localhost:8790', 'http://example.com', 'https://u:p@example.com',
                    'https://example.com/path', 'https://example.com?token=x', 'https://example.com#x',
                    'https://example.com:bad', 'https://example.com/\n'):
            with self.subTest(url=url), self.assertRaises(ValueError):
                U.trusted_url(url)
        self.assertEqual(U.trusted_url('https://example.com/'), 'https://example.com')
        self.assertEqual(U.trusted_url('http://[::1]:8790'), 'http://[::1]:8790')

    def test_complete_package_hash_protocol_file_set_and_bounds(self):
        for mutate in (lambda b: b.update(protocol=1), lambda b: b.update(protocol=True),
                       lambda b: b['files'].pop('client-update.py'), lambda b: b['files'].update({'../escape': {'content': '', 'sha256': U.sha(b'')}}),
                       lambda b: b['files']['SKILL.md'].update(content='changed'),
                       lambda b: b.update(release='0' * 64), lambda b: b['files']['SKILL.md'].update(content='x' * (U.MAX_FILE + 1))):
            bad = copy.deepcopy(self.value)
            mutate(bad)
            with self.assertRaises(ValueError):
                U.validate(bad)
        self.assertEqual(U.validate(self.value), self.value)

    def test_failed_candidate_smoke_keeps_active_release(self):
        self.enroll()
        before = U.installed(self.root)
        self.value = bundle('raise RuntimeError("candidate failure")\n')
        with self.assertRaisesRegex(ValueError, 'help validation'):
            U.update(self.home, self.value['release'])
        self.assertEqual(U.installed(self.root), before)
        self.assert_private()

    def test_locally_modified_generation_or_entrypoint_is_refused(self):
        self.enroll()
        cli = self.home / '.local/bin/agent-work'
        cli.write_text('local modification')
        with self.assertRaisesRegex(ValueError, 'local changes'):
            U.update(self.home, self.value['release'])

    def test_symlink_managed_parent_refused(self):
        foreign = Path(self.temp.name) / 'foreign'
        foreign.mkdir()
        (self.home / '.local').symlink_to(foreign)
        with self.assertRaisesRegex(ValueError, 'ordinary directory'):
            self.enroll()
        self.assertEqual(list(foreign.iterdir()), [])

    def test_lost_transition_restores_originals_then_retries(self):
        paths = self.legacy()
        before = [U.snapshot(p) for p in paths]
        original = U.atomic_link
        def fail(path, target):
            if path.name == 'current':
                raise OSError('disk failure')
            original(path, target)
        # Failure only on candidate activation; recovery uses the original current target.
        failed = [False]
        def once(path, target):
            if path.name == 'current' and str(target).endswith(self.value['release']) and not failed[0]:
                failed[0] = True
                raise OSError('disk failure')
            original(path, target)
        with patch.object(U, 'stop_legacy_timer'), patch.object(U, 'atomic_link', side_effect=once), self.assertRaises(OSError):
            self.enroll()
        self.assertEqual([U.snapshot(p) for p in paths], before)
        self.assertEqual(U.installed(self.root), 'v0.2.0')
        with patch.object(U, 'stop_legacy_timer'):
            self.enroll()
        self.assertEqual(U.installed(self.root), self.value['release'])

    def crash_script(self, boundary='.local/bin/agent-work-update'):
        code = '''
import importlib.util,json,os,sys
from pathlib import Path
spec=importlib.util.spec_from_file_location('u',sys.argv[1]);u=importlib.util.module_from_spec(spec);spec.loader.exec_module(u)
home=Path(sys.argv[2]);bundle=json.loads(Path(sys.argv[3]).read_text())
u.approved_bundle=lambda *a:bundle
u.stop_legacy_timer=lambda *a:None
original=u.atomic_link
def crash(path,target):
 original(path,target)
 if path==home/sys.argv[4]:os._exit(77)
u.atomic_link=crash
u.update(home,bundle['release'],enroll=True)
'''
        source = Path(self.temp.name) / 'package.json'
        source.write_text(json.dumps(self.value))
        return subprocess.run([sys.executable, '-c', code, str(ROOT / 'deploy/client-update.py'), str(self.home), str(source), boundary], capture_output=True)

    def test_forced_exit_recovery_and_foreign_edit_guard(self):
        paths = self.legacy()
        self.assertEqual(self.crash_script().returncode, 77)
        self.assertTrue((self.root / 'transition.json').exists())
        with patch.object(U, 'stop_legacy_timer'):
            self.enroll()
        self.assertFalse((self.root / 'transition.json').exists())
        self.assertEqual(U.installed(self.root), self.value['release'])
        self.assert_private()

    def test_interrupted_migration_foreign_changes_are_not_overwritten(self):
        paths = self.legacy()
        self.assertEqual(self.crash_script().returncode, 77)
        paths[1].unlink()
        paths[1].write_text('foreign modification')
        with self.assertRaisesRegex(ValueError, 'destination was changed'):
            self.enroll()
        self.assertEqual(paths[1].read_text(), 'foreign modification')

    def assert_changed_recovery_parent_refused(self, legacy):
        if legacy:
            self.legacy()
        self.assertEqual(self.crash_script('.agents/skills/agent-work').returncode, 77)
        parent = self.home / '.agents'
        foreign = Path(self.temp.name) / 'moved-agent-tree'
        parent.rename(foreign)
        parent.symlink_to(foreign, target_is_directory=True)
        link = foreign / 'skills/agent-work'
        link_before = (link.lstat().st_ino, U.snapshot(link))
        journal = self.root / 'transition.json'
        journal_before = (journal.lstat().st_ino, journal.read_bytes())
        paths = U.journal_paths(self.root, self.links)
        snapshots_before = {str(p): U.snapshot(p) for p in paths}
        with patch.object(U, 'stop_legacy_timer'), self.assertRaisesRegex(ValueError, 'ordinary directory'):
            self.enroll()
        self.assertEqual((link.lstat().st_ino, U.snapshot(link)), link_before)
        self.assertEqual((journal.lstat().st_ino, journal.read_bytes()), journal_before)
        self.assertEqual({str(p): U.snapshot(p) for p in paths}, snapshots_before)
        self.assert_private()

    def test_fresh_interrupted_recovery_does_not_delete_link_through_changed_parent(self):
        self.assert_changed_recovery_parent_refused(legacy=False)

    def test_legacy_interrupted_recovery_does_not_rewrite_link_through_changed_parent(self):
        self.assert_changed_recovery_parent_refused(legacy=True)

    def test_parallel_update_is_rejected(self):
        self.enroll()
        with U.locked(self.root), self.assertRaisesRegex(ValueError, 'Another client update'):
            U.update(self.home, self.value['release'])

    def test_fixture_matches_exact_deployed_v020_updater(self):
        self.assertEqual(hashlib.sha256((ROOT / 'tests/fixtures/client_update_v1.py').read_bytes()).hexdigest(),
                         '5618431e0863cffd815af7fd4ba7c2e837d7c6d0e0d02b63deab68648b8fa7c3')

    def test_old_unattended_updater_rejects_new_release_before_smoke(self):
        self.legacy()
        archive = Path(self.temp.name) / 'release.zip'
        U.build_bundle(ROOT, 'v0.3.0', archive)
        def gh(args):
            Path(args[args.index('--output') + 1]).write_bytes(archive.read_bytes())
        with patch.object(OLD, 'latest_release', return_value=('v0.3.0', archive.name)), patch.object(OLD, 'gh', side_effect=gh), patch.object(OLD, 'smoke', side_effect=AssertionError('candidate executed')), self.assertRaises(ValueError):
            OLD.update(self.home)
        self.assertEqual(OLD.selected(self.root).name, 'v0.2.0')
        self.assertFalse((self.root / 'versions/v0.3.0').exists())

    def test_new_release_archive_deterministic_and_contains_updater(self):
        one, two = Path(self.temp.name) / 'one.zip', Path(self.temp.name) / 'two.zip'
        U.build_bundle(ROOT, 'v0.3.0', one)
        U.build_bundle(ROOT, 'v0.3.0', two)
        self.assertEqual(one.read_bytes(), two.read_bytes())
        with zipfile.ZipFile(one) as archive:
            self.assertEqual(set(archive.namelist()), set(U.FILES) | {'manifest.json'})
            self.assertEqual(json.loads(archive.read('manifest.json'))['format'], 2)

    def test_request_disables_proxy_redirects_and_caps_response(self):
        self.request_patch.stop()
        with patch.object(U.urllib.request, 'build_opener') as build:
            build.return_value.open.return_value = BytesIO(b'{}')
            self.assertEqual(U.request(self.config, 'http://127.0.0.1:8790', '/v1/client-release/offer', 10), {})
            handlers = build.call_args.args
            self.assertIsInstance(handlers[0], U.urllib.request.ProxyHandler)
            self.assertEqual(handlers[0].proxies, {})
            self.assertIsInstance(handlers[1], U.NoRedirect)
            self.assertIsNone(handlers[1].redirect_request(None, None, None, None, None, None))
            build.return_value.open.return_value = BytesIO(b'x' * 11)
            with self.assertRaisesRegex(ValueError, 'request failed'):
                U.request(self.config, 'http://127.0.0.1:8790', '/v1/client-release/offer', 10)


if __name__ == '__main__':
    unittest.main()
