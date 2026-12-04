"""Consent notice rendering and passive local update headers; no live installation."""
import contextlib
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'client'))
import agent_work as client


class ClientOffers(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='agent-work-offer-test-')
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.root = self.home / '.local/share/agent-work/client-bundles'
        self.root.mkdir(parents=True)
        self.origin = 'https://work.example:8791'
        self.now = 100000
        self.offer = {'protocol': 2, 'release': 'a' * 64, 'approval_required': True,
                      'available': True, 'deferred': False,
                      'components': ['client', 'updater', 'skill']}
        self.context = {'project': {'id': 'p', 'name': 'Example'}, 'tasks': [],
                        'sessions': [], 'session': {'id': 's'}, 'latest_event_id': 4}

    def generation(self):
        contents = {'agent_work.py': b'# existing client\n',
                    'client-update.py': b'raise RuntimeError("never execute")\n',
                    'SKILL.md': b'Existing instructions\n'}
        hashes = {k: hashlib.sha256(v).hexdigest() for k, v in contents.items()}
        canonical = ''.join(k + '\0' + hashes[k] + '\n' for k in sorted(hashes))
        release = hashlib.sha256(canonical.encode()).hexdigest()
        path = self.root / 'versions' / release
        path.mkdir(parents=True)
        for k, v in contents.items():
            (path / k).write_bytes(v)
        (path / 'manifest.json').write_text(json.dumps({'protocol': 2, 'release': release, 'files': hashes}))
        (self.root / 'enrollment.json').write_text(json.dumps({
            'protocol': 2, 'origin': self.origin, 'config': str(self.home / 'config.json')}))
        return path / 'agent_work.py', release

    def headers(self, source=None, origin=None):
        return client.client_update_headers(origin or self.origin, self.home, source, self.now)

    def defer(self, release=None, origin=None, until=None):
        (self.root / 'deferred.json').write_text(json.dumps({
            'release': release or 'a' * 64, 'origin': origin or self.origin,
            'until': self.now + 43200 if until is None else until}))

    def test_notice_contains_exact_choice_scope_and_preserves_context(self):
        text = client.render(dict(self.context, client_update=self.offer))
        self.assertIn('Project p: Example', text)
        self.assertIn('latest_event_id: 4', text)
        self.assertIn('a' * 64, text)
        self.assertIn('Update now or Later?', text)
        self.assertIn('CLI, updater and shared skill', text)
        self.assertIn('Silence, previous enrollment', text)
        self.assertIn('Unattended agents', text)
        self.assertNotIn('apply --approved-release', text)  # A notice never runs or auto-selects an approval.

    def test_current_deferred_missing_and_invalid_offers_do_not_prompt(self):
        baseline = client.render(self.context)
        variants = [None, {}, dict(self.offer, available=False), dict(self.offer, deferred=True),
                    dict(self.offer, protocol=True), dict(self.offer, release='bad'),
                    dict(self.offer, approval_required=False), dict(self.offer, components=['hook'])]
        for offer in variants:
            with self.subTest(offer=offer):
                self.assertEqual(client.render(dict(self.context, client_update=offer)), baseline)

    def test_new_offer_prompts_with_new_hash(self):
        text = client.render(dict(self.context, client_update=dict(self.offer, release='b' * 64)))
        self.assertIn('b' * 64, text)
        self.assertNotIn('a' * 64, text)

    def test_summary_notice_and_json_metadata_remain_visible(self):
        summary = {'totals': {'open': 0}, 'projects': [], 'owners': [], 'as_of': 'now',
                   'client_update': self.offer}
        self.assertIn('Update now or Later?', client.render(summary))
        out = io.StringIO()
        with mock.patch.object(client, 'execute', return_value=summary), contextlib.redirect_stdout(out):
            self.assertEqual(client.main(['--json', 'summary']), 0)
        self.assertEqual(json.loads(out.getvalue()), summary)

    def test_only_verified_actual_generation_claims_installed_release(self):
        source, release = self.generation()
        with mock.patch.object(client.subprocess, 'run', side_effect=AssertionError('must not execute code')):
            self.assertEqual(self.headers(source), {'X-Agent-Work-Client-Release': release})
        (source.parent / 'SKILL.md').write_text('local edit')
        self.assertEqual(self.headers(source), {})

    def test_missing_legacy_or_malformed_state_does_not_hide_offer(self):
        self.assertEqual(self.headers(self.home / 'agent_work.py'), {})
        source, release = self.generation()
        for state in ({'protocol': 1, 'origin': self.origin}, [], {'protocol': True, 'origin': self.origin}):
            (self.root / 'enrollment.json').write_text(json.dumps(state))
            self.assertEqual(self.headers(source), {})
        (self.root / 'deferred.json').write_text('{invalid')
        self.assertEqual(self.headers(source), {})

    def test_colocated_server_and_legacy_mode_flags_do_not_hide_client_updates(self):
        server = self.home / '.config/agent-work/server.toml'
        server.parent.mkdir(parents=True)
        server.write_text('listen = "127.0.0.1:8790"\n')
        source, release = self.generation()
        with mock.patch.dict('os.environ', {'AGENT_WORK_UPDATE_MODE': 'server',
                                          'AGENT_WORK_SERVER_HOST': 'true',
                                          'AGENT_MEMORY_UPDATE_MODE': 'server'}):
            self.assertEqual(self.headers(source), {'X-Agent-Work-Client-Release': release})
            (source.parent / 'SKILL.md').write_text('locally changed actual skill')
            self.assertEqual(self.headers(source), {})
            text = client.render(dict(self.context, client_update=self.offer))
            self.assertIn('Update now or Later?', text)
            self.assertIn('a' * 64, text)

    def test_generation_marker_requires_manifest_and_original_origin(self):
        source, _ = self.generation()
        self.assertEqual(self.headers(source, 'https://other.example'), {})
        (source.parent / 'manifest.json').write_text('{}')
        self.assertEqual(self.headers(source), {})

    def test_symlink_or_extra_payload_refuses_installed_marker(self):
        source, _ = self.generation()
        (source.parent / 'extra').write_text('unexpected')
        self.assertEqual(self.headers(source), {})
        (source.parent / 'extra').unlink()
        payload = source.parent / 'SKILL.md'
        target = self.home / 'outside-skill'
        payload.rename(target)
        payload.symlink_to(target)
        self.assertEqual(self.headers(source), {})

    def test_later_is_origin_release_scoped_and_time_bounded(self):
        self.defer()
        self.assertEqual(self.headers(), {'X-Agent-Work-Deferred-Release': 'a' * 64,
                                         'X-Agent-Work-Defer-Until': str(self.now + 43200)})
        self.assertEqual(self.headers(origin='https://different.example'), {})
        for until in (self.now, self.now - 1, self.now + 43201, True, 'soon'):
            self.defer(until=until)
            self.assertEqual(self.headers(), {})
        self.defer(release='bad')
        self.assertEqual(self.headers(), {})

    def test_passive_headers_make_no_extra_http_or_execution_calls(self):
        config = self.home / 'custom-config.json'
        config.write_text(json.dumps({'url': self.origin, 'token': 'fake-private', 'machine': 'test'}))
        config.chmod(0o600)
        source, release = self.generation()
        self.defer()
        response = mock.MagicMock()
        response.__enter__.return_value = io.StringIO(json.dumps(dict(self.context, client_update=self.offer)))
        with mock.patch.object(client.Path, 'home', return_value=self.home), \
                mock.patch.object(client, 'CLIENT_SOURCE', source), \
                mock.patch.object(client.time, 'time', return_value=self.now), \
                mock.patch.object(client.subprocess, 'run', side_effect=AssertionError('no candidate code')):
            api = client.API(config, 'session')
            api.opener = mock.Mock()
            api.opener.open.return_value = response
            value = api.call('GET', '/projects/p/context')
        self.assertEqual(value['client_update'], self.offer)
        api.opener.open.assert_called_once()
        request = api.opener.open.call_args.args[0]
        self.assertEqual(request.full_url, self.origin + '/v1/projects/p/context')
        self.assertEqual(request.get_header('X-agent-work-client-release'), release)
        self.assertEqual(request.get_header('X-agent-work-deferred-release'), 'a' * 64)
        self.assertEqual(request.get_header('X-agent-session'), 'session')
        self.assertFalse((self.root / 'status.json').exists())


if __name__ == '__main__':
    unittest.main()
