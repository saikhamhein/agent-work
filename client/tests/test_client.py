"""Run with: python3 -m unittest discover -s client/tests -v"""
import contextlib
import copy
import io
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agent_work as client

OID = 'a' * 40
WORKSPACE = {'machine': 'machine', 'path': '/tmp/work', 'branch': 'feature',
             'base_commit': OID, 'current_commit': OID}
TASK = {'id': 'task', 'project_id': 'project', 'title': 'Implement', 'stage': 'working',
        'revision': 7, 'owner_session_id': 'session', 'lease': {'id': 'lease',
        'session_id': 'session', 'expires_at': '2099-01-01T00:00:00Z'},
        'recovery_required': False, 'blockers': []}


class ClientTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.calls = []
        self.handler = None
        fixture = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                self.handle_request()

            def do_POST(self):
                self.handle_request()

            def handle_request(self):
                raw = self.rfile.read(int(self.headers.get('Content-Length', 0)))
                body = json.loads(raw) if raw else None
                fixture.calls.append((self.command, self.path, body, dict(self.headers)))
                code, result = fixture.respond(self.command, self.path, body)
                if code is None:  # Simulate a committed mutation whose response was lost.
                    self.close_connection = True
                    self.connection.shutdown(socket.SHUT_RDWR)
                    self.connection.close()
                    return
                self.send_response(code)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                try:
                    self.wfile.write(json.dumps(result).encode())
                except BrokenPipeError:
                    pass

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.thread = threading.Thread(target=lambda: self.server.serve_forever(poll_interval=0.02), daemon=True)
        self.thread.start()
        self.addCleanup(self.close_server)
        self.config = Path(self.tmp.name) / 'config.json'
        self.settings = {'url': f'http://127.0.0.1:{self.server.server_port}',
                         'token': 'private-test-token', 'session_id': 'session', 'machine': 'machine'}
        self.write_config()

    def close_server(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def write_config(self):
        self.config.write_text(json.dumps(self.settings))
        self.config.chmod(0o600)

    def respond(self, method, path, body):
        if self.handler:
            result = self.handler(method, path, body)
            if result is not None:
                return result
        if path == '/v1/sessions/me' or path == '/v1/sessions':
            return 200, {'id': 'session', 'machine': 'machine', 'provider': 'codex'}
        if path.startswith('/v1/projects/resolve'):
            return 200, {'id': 'project', 'name': 'Example', 'revision': 3}
        if path == '/v1/projects/project/context':
            return 200, {'project': {'id': 'project', 'name': 'Example'}, 'plans': [], 'tasks': [copy.deepcopy(TASK)]}
        if method == 'GET' and path.startswith('/v1/tasks/'):
            return 200, copy.deepcopy(TASK)
        if method == 'GET' and path in ('/v1/projects/project', '/v1/plans/plan'):
            return 200, {'id': path.split('/')[-1], 'revision': 3}
        if method == 'POST':
            return 200, dict(copy.deepcopy(TASK), revision=body.get('expected_revision', 0) + 1)
        return 200, {'items': [], 'next_after': None}

    def invoke(self, *args, stdin=''):
        out = io.StringIO()
        with tempfile.TemporaryFile(mode='w+') as err:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), mock.patch('sys.stdin', io.StringIO(stdin)):
                code = client.main(['--config', str(self.config), '--json', *args])
            err.seek(0)
            return code, json.loads(out.getvalue()), err.read()

    def test_globals_anywhere_and_json_usage_errors(self):
        args = client.parser().parse_args(['--project', 'one', 'review', '--json', 'claim', 'task', '--config', str(self.config), '--commit', OID])
        self.assertEqual((args.project, args.json, args.config), ('one', True, self.config))
        code, data, _ = self.invoke('claim')
        self.assertEqual(code, 1)
        self.assertEqual(data['error']['code'], 'invalid_request')

    def test_get_routes(self):
        cases = [
            (['session', 'show'], '/v1/sessions/me'),
            (['project', 'list'], '/v1/projects'),
            (['project', 'show', '--project', 'project'], '/v1/projects/project'),
            (['plan', 'list', '--project', 'project'], '/v1/projects/project/plans'),
            (['plan', 'show', 'plan'], '/v1/plans/plan'),
            (['context', '--project', 'project'], '/v1/projects/project/context'),
            (['ready', '--project', 'project'], '/v1/projects/project/ready'),
            (['status', '--project', 'project'], '/v1/projects/project/status'),
            (['status', '--task', 'task'], '/v1/tasks/task'),
            (['status', '--project', 'project', '--stage', 'review'], '/v1/projects/project/tasks?stage=review'),
            (['events', '--project', 'project', '--after', '42', '--limit', '20', '--task', 'task'], '/v1/projects/project/events?after=42&limit=20&task_id=task'),
        ]
        for argv, path in cases:
            with self.subTest(argv=argv):
                code, _, _ = self.invoke(*argv)
                self.assertEqual(code, 0)
                self.assertEqual(self.calls[-1][:2], ('GET', path))
                self.assertEqual(self.calls[-1][3]['Authorization'], 'Bearer private-test-token')

    def test_all_mutation_routes_and_revisions(self):
        cases = [
            (['project', 'create'], {'name': 'Example'}, '/projects', None),
            (['session', 'register'], {'provider': 'codex'}, '/sessions', None),
            (['plan', 'propose', '--project', 'project'], {'title': 'Plan', 'scope': 'Bounded', 'acceptance_criteria': ['Pass'], 'tasks': [{'key': 'one'}]}, '/projects/project/plans', None),
            (['plan', 'add-task', 'plan'], {'scope_basis': 'Within scope', 'title': 'Task', 'purpose': 'Fix', 'acceptance_criteria': ['Pass'], 'declared_scope': 'client'}, '/plans/plan/tasks', 3),
            (['approve', 'plan'], {'message_ref': 'chat#message'}, '/plans/plan/approve', 3),
            (['claim', 'task'], {'workspace': WORKSPACE}, '/tasks/task/claim', 7),
            (['renew', 'task'], {'lease_id': 'lease'}, '/tasks/task/renew', 7),
            (['checkpoint', 'task'], {'lease_id': 'lease', 'summary': 'Working', 'current_commit': OID}, '/tasks/task/checkpoint', 7),
            (['handoff', 'task'], {'lease_id': 'lease', 'summary': 'Resume here'}, '/tasks/task/handoff', 7),
            (['block', 'task'], {'reason': 'Waiting'}, '/tasks/task/block', 7),
            (['unblock', 'task'], {'blocker_id': 'blocker', 'reason': 'Available'}, '/tasks/task/unblock', 7),
            (['dependencies', 'task'], {'dependencies': [], 'reason': 'No dependencies'}, '/tasks/task/dependencies', 7),
            (['comment', 'task'], {'message': 'Question?', 'reply_to_event_id': 42}, '/tasks/task/comment', 7),
            (['submit', 'task'], {'lease_id': 'lease', 'commit': OID, 'evidence': ['Tests pass']}, '/tasks/task/submit', 7),
            (['review', 'claim', 'task'], {'commit': OID}, '/tasks/task/review/claim', 7),
            (['review', 'approve', 'task'], {'lease_id': 'lease', 'commit': OID, 'summary': 'Approved', 'evidence': ['Inspected']}, '/tasks/task/review/decide', 7),
            (['review', 'changes', 'task'], {'lease_id': 'lease', 'commit': OID, 'summary': 'Fix bug', 'evidence': ['Reproduction']}, '/tasks/task/review/decide', 7),
            (['integrate', 'task'], {'commit': OID, 'validation_evidence': ['Tests pass'], 'authorization_ref': 'chat#approval'}, '/tasks/task/integrate', 7),
            (['complete', 'task'], {'lease_id': 'lease', 'reviewed_commit': OID, 'resulting_commit': OID, 'evidence': ['Accepted']}, '/tasks/task/complete', 7),
            (['recover', 'task'], {'action': 'resume', 'reason': 'Inspected', 'inspection_evidence': ['Workspace safe']}, '/tasks/task/recover', 7),
            (['cancel', 'task'], {'reason': 'Cancelled', 'inspection_evidence': ['Workspace safe']}, '/tasks/task/cancel', 7),
        ]
        for argv, body, path, revision in cases:
            with self.subTest(argv=argv):
                code, result, err = self.invoke(*argv, '--file', '-', '--idempotency-key', 'fixed-key', stdin=json.dumps(body))
                self.assertEqual((code, err), (0, ''), result)
                method, actual_path, actual_body, headers = self.calls[-1]
                self.assertEqual((method, actual_path), ('POST', '/v1' + path))
                self.assertEqual(headers['Idempotency-Key'], 'fixed-key')
                self.assertEqual(actual_body.get('expected_revision'), revision)
                self.assertNotIn('session_id', actual_body)
                if argv[:2] == ['session', 'register']:
                    self.assertEqual(actual_body['machine'], 'machine')
                if argv[:2] == ['review', 'approve']:
                    self.assertEqual(actual_body['decision'], 'approved')
                if argv[:2] == ['review', 'changes']:
                    self.assertEqual(actual_body['decision'], 'changes_requested')

    def test_file_and_flags_merge_without_mutating_file(self):
        path = Path(self.tmp.name) / 'handoff.json'
        original = {'lease_id': 'lease', 'summary': 'Old', 'next_steps': ['From file'], 'expected_revision': 4}
        path.write_text(json.dumps(original))
        code, _, _ = self.invoke('handoff', 'task', '--file', str(path), '--summary', 'New\nRésumé', '--evidence', 'One', '--evidence', 'Two', '--expected-revision', '6')
        self.assertEqual(code, 0)
        body = self.calls[-1][2]
        self.assertEqual(body, dict(original, summary='New\nRésumé', evidence=['One', 'Two'], expected_revision=6))
        self.assertEqual(json.loads(path.read_text()), original)
        self.assertFalse(any(c[1] == '/v1/tasks/task' for c in self.calls))

    def test_required_explicit_evidence_commit_and_unknown_fields(self):
        for argv, body in [(['submit', 'task'], {'lease_id': 'lease', 'commit': OID}),
                           (['review', 'approve', 'task'], {'lease_id': 'lease', 'summary': 'OK', 'evidence': ['Checked']}),
                           (['complete', 'task'], {'lease_id': 'lease', 'reviewed_commit': OID, 'evidence': ['Checked']}),
                           (['renew', 'task'], {'lease_id': 'lease', 'session_id': 'other'}),
                           (['renew', 'task'], ['not-an-object'])]:
            with self.subTest(argv=argv, body=body):
                code, result, _ = self.invoke(*argv, '--file', '-', stdin=json.dumps(body))
                self.assertEqual(code, 1)
                self.assertEqual(result['error']['code'], 'invalid_request')
        self.assertEqual(self.calls, [])

    def test_mapping_is_explicit_server_state_and_exact_checkout_root(self):
        with mock.patch.object(client, 'checkout_root', return_value='/local/clone'):
            code, _, _ = self.invoke('ready')
            self.assertEqual(code, 0)
            self.assertIn('machine=machine&path=%2Flocal%2Fclone', self.calls[-2][1])
            code, _, _ = self.invoke('project', 'map', '--project', 'project', '--path', '/local/clone')
            self.assertEqual(code, 0)
            self.assertEqual(self.calls[-1][:3], ('POST', '/v1/projects/project/mappings',
                {'checkout_path': '/local/clone', 'machine': 'machine', 'expected_revision': 3}))
        self.assertEqual(json.loads(self.config.read_text()), self.settings)

    def test_unmapped_project_fails_without_local_queue(self):
        self.handler = lambda m, p, b: (404, {'error': {'code': 'not_found', 'message': 'No mapping', 'details': {}}}) if '/resolve?' in p else None
        code, result, _ = self.invoke('ready')
        self.assertEqual(code, 1)
        self.assertEqual(result['error']['code'], 'not_found')
        self.assertFalse(any(c[0] == 'POST' for c in self.calls))
        self.assertEqual(sorted(p.name for p in Path(self.tmp.name).iterdir()), ['config.json'])

    def test_clone_and_worktree_roots_remain_distinct(self):
        repo = Path(self.tmp.name) / 'repo'
        subprocess.run(['git', 'init', '-q', str(repo)], check=True)
        subprocess.run(['git', '-C', str(repo), '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid', 'commit', '-q', '--allow-empty', '-m', 'init'], check=True)
        worktree = Path(self.tmp.name) / 'worktree'
        subprocess.run(['git', '-C', str(repo), 'worktree', 'add', '-q', str(worktree), '-b', 'other'], check=True)
        clone = Path(self.tmp.name) / 'clone'
        subprocess.run(['git', 'clone', '-q', str(repo), str(clone)], check=True)
        for root in (repo, worktree, clone):
            nested = root / 'nested'
            nested.mkdir()
            self.assertEqual(client.checkout_root(nested), str(root))

    def test_identity_mismatch_prevents_actions(self):
        self.settings['session_id'] = 'different'
        self.write_config()
        code, result, _ = self.invoke('ready', '--project', 'project')
        self.assertEqual(code, 1)
        self.assertEqual(result['error']['code'], 'identity_mismatch')
        self.assertEqual(len(self.calls), 1)

    def test_registration_identity_is_checked_without_authority_field(self):
        self.settings['session_id'] = 'different'
        self.write_config()
        code, result, _ = self.invoke('session', 'register', '--provider', 'codex')
        self.assertEqual(code, 1)
        self.assertEqual(result['error']['code'], 'identity_mismatch')
        self.assertEqual(self.calls[0][1], '/v1/sessions')
        self.assertNotIn('session_id', self.calls[0][2])

    def test_conflict_preserved_without_retry(self):
        envelope = {'error': {'code': 'resource_conflict', 'message': 'Held', 'details': {
            'task_id': 'other', 'owner_session_id': 'other-session', 'resource': {'kind': 'named', 'value': 'board'}}}}
        self.handler = lambda m, p, b: (409, envelope) if m == 'POST' else None
        code, result, _ = self.invoke('claim', 'task', '--workspace', json.dumps(WORKSPACE))
        self.assertEqual((code, result), (1, envelope))
        self.assertEqual(sum(c[0] == 'POST' for c in self.calls), 1)
        envelope['error']['code'] = 'revision_conflict'
        code, result, _ = self.invoke('renew', 'task', '--lease-id', 'lease')
        self.assertEqual(result['error']['code'], 'revision_conflict')
        self.assertEqual(sum(c[0] == 'POST' for c in self.calls), 2)

    def test_outage_and_config_errors_are_json_and_secret_free(self):
        self.settings['url'] = 'http://127.0.0.1:1'
        self.write_config()
        code, result, err = self.invoke('context')
        self.assertEqual((code, result['error']['code'], err), (1, 'service_unavailable', ''))
        self.assertNotIn(self.settings['token'], json.dumps(result))
        self.config.chmod(0o644)
        code, result, _ = self.invoke('context')
        self.assertEqual(result['error']['code'], 'configuration_error')

    def test_mutation_transport_failure_reports_key_without_retry(self):
        api = client.API(self.config)
        with mock.patch.object(api.opener, 'open', side_effect=client.urllib.error.URLError('secret internal detail')) as send:
            with self.assertRaises(client.WorkError) as failure:
                api.call('POST', '/tasks/task/renew', {'lease_id': 'lease', 'expected_revision': 7}, 'retry-key')
        self.assertEqual(send.call_count, 1)
        envelope = failure.exception.envelope
        self.assertEqual(envelope['error']['details']['idempotency_key'], 'retry-key')
        self.assertEqual(envelope['error']['code'], 'service_unavailable')
        self.assertNotIn('secret internal detail', json.dumps(envelope))

    def test_lost_success_response_snapshot_replays_original_revision_once(self):
        state = {'revision': 7, 'events': 0, 'saved': None, 'request': None}

        def handler(method, path, body):
            if method == 'GET' and path == '/v1/tasks/task':
                return 200, dict(TASK, revision=state['revision'])
            if method == 'POST':
                key = self.calls[-1][3]['Idempotency-Key']
                request = (method, path, copy.deepcopy(body), key)
                if state['saved'] is None:
                    state['request'] = request
                    state['revision'] += 1
                    state['events'] += 1
                    state['saved'] = dict(TASK, revision=state['revision'])
                    return None, None  # Commit succeeded; socket closes before any response.
                if request != state['request']:
                    return 409, {'error': {'code': 'idempotency_conflict', 'message': 'Request changed', 'details': {}}}
                return 200, state['saved']

        self.handler = handler
        code, error, _ = self.invoke('renew', 'task', '--lease-id', 'lease')
        details = error['error']['details']
        self.assertEqual((code, error['error']['code']), (1, 'service_unavailable'))
        self.assertEqual(details['request'], {'method': 'POST', 'path': '/v1/tasks/task/renew',
            'body': {'lease_id': 'lease', 'expected_revision': 7}})
        self.assertNotIn('request_redacted', details)
        self.assertNotIn(self.settings['token'], json.dumps(error))
        self.assertEqual((state['revision'], state['events']), (8, 1))
        reads = sum(c[1] == '/v1/tasks/task' for c in self.calls)
        code, result, _ = self.invoke('renew', 'task', '--file', '-',
            '--idempotency-key', details['idempotency_key'], stdin=json.dumps(details['request']['body']))
        self.assertEqual((code, result['revision']), (0, 8))
        self.assertEqual((state['revision'], state['events']), (8, 1))
        self.assertEqual(sum(c[1] == '/v1/tasks/task' for c in self.calls), reads)
        posts = [c for c in self.calls if c[0] == 'POST']
        self.assertEqual(posts[0][:3], posts[1][:3])
        self.assertEqual(posts[0][3]['Idempotency-Key'], posts[1][3]['Idempotency-Key'])
        self.assertEqual(sorted(p.name for p in Path(self.tmp.name).iterdir()), ['config.json'])

    def test_ambiguous_snapshot_redacts_token_and_marks_nonreplayable(self):
        api = client.API(self.config)
        with mock.patch.object(api.opener, 'open', side_effect=client.urllib.error.URLError('lost')):
            with self.assertRaises(client.WorkError) as failure:
                api.call('POST', '/tasks/task/comment', {'message': self.settings['token'], 'expected_revision': 7}, 'key')
        details = failure.exception.envelope['error']['details']
        self.assertTrue(details['request_redacted'])
        self.assertEqual(details['request']['body']['message'], '[redacted]')
        self.assertNotIn(self.settings['token'], json.dumps(details))

    def test_invalid_success_json_also_exposes_original_request(self):
        api = client.API(self.config)
        with mock.patch.object(api.opener, 'open', return_value=io.BytesIO(b'invalid json')):
            with self.assertRaises(client.WorkError) as failure:
                api.call('POST', '/tasks/task/renew', {'lease_id': 'lease', 'expected_revision': 7}, 'key')
        self.assertEqual(failure.exception.envelope['error']['code'], 'invalid_response')
        self.assertEqual(failure.exception.envelope['error']['details']['request']['body']['expected_revision'], 7)

    def test_explicit_task_read_does_not_need_a_mapping(self):
        def handler(method, path, body):
            if '/resolve?' in path:
                raise AssertionError('task read must not resolve a local project')
        self.handler = handler
        code, result, _ = self.invoke('status', '--task', 'task')
        self.assertEqual((code, result['id']), (0, 'task'))

    def test_rejects_urls_that_could_redirect_credentials(self):
        for url in ('http://user:password@localhost', 'http://localhost/path',
                    'http://localhost?token=secret', 'file:///tmp/file', 'http://localhost:bad'):
            with self.subTest(url=url):
                self.settings['url'] = url
                self.write_config()
                code, result, _ = self.invoke('session', 'show')
                self.assertEqual((code, result['error']['code']), (1, 'configuration_error'))
                self.assertNotIn(url, json.dumps(result))
        self.assertEqual(self.calls, [])

    def test_executable_json_wrapper_keeps_child_output_on_stderr(self):
        executable = Path(__file__).resolve().parents[1] / 'agent-work'
        result = subprocess.run([str(executable), '--config', str(self.config), '--json',
            '--project', 'project', 'run', '--task', 'task', '--', sys.executable, '-c',
            'import sys; print("child stdout"); print("child stderr", file=sys.stderr)'],
            capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {'exit_code': 0, 'task_id': 'task'})
        self.assertIn('child stdout', result.stderr)
        self.assertIn('child stderr', result.stderr)

    def test_redirect_and_proxy_are_disabled(self):
        api = client.API(self.config)
        self.assertIsNone(client.NoRedirect().redirect_request(None, None, 302, '', {}, 'http://other'))
        # An invalid proxy environment must not interfere with the local service.
        with mock.patch.dict(os.environ, {'http_proxy': 'http://127.0.0.1:1', 'HTTP_PROXY': 'http://127.0.0.1:1', 'no_proxy': '', 'NO_PROXY': ''}):
            self.assertEqual(api.call('GET', '/sessions/me')['id'], 'session')

    def test_remote_token_echo_redacted(self):
        self.handler = lambda m, p, b: (401, {'error': {'code': 'unauthorized', 'message': self.settings['token'], 'details': {'value': self.settings['token']}}})
        code, result, _ = self.invoke('session', 'show')
        self.assertEqual(code, 1)
        self.assertNotIn(self.settings['token'], json.dumps(result))

    def test_wrapper_renews_before_start_and_propagates_exit(self):
        handlers = {sig: signal.getsignal(sig) for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT)}
        code, result, _ = self.invoke('run', '--project', 'project', '--task', 'task', '--', sys.executable, '-c', 'raise SystemExit(7)')
        self.assertEqual((code, result['exit_code']), (7, 7))
        self.assertEqual(self.calls[-1][1], '/v1/tasks/task/renew')
        self.assertEqual(self.calls[-1][2], {'expected_revision': 7, 'lease_id': 'lease'})
        self.assertEqual({sig: signal.getsignal(sig) for sig in handlers}, handlers)

    @unittest.skipUnless(os.name == 'posix', 'POSIX process-group signal semantics')
    def test_sigint_after_spawn_before_popen_returns_cleans_group(self):
        handlers = {sig: signal.getsignal(sig) for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT)}
        grandchild_ready = Path(self.tmp.name) / 'launch-grandchild'
        marker = Path(self.tmp.name) / 'launch-orphan-marker'
        grandchild_code = ('import os, signal, time; from pathlib import Path; '
            'signal.signal(signal.SIGTERM, signal.SIG_IGN); '
            f'Path({str(grandchild_ready)!r}).write_text(str(os.getpid())); '
            f'time.sleep(0.8); Path({str(marker)!r}).touch()')
        child_code = ('import subprocess, sys, time; '
            f'subprocess.Popen([sys.executable, "-c", {grandchild_code!r}]); time.sleep(5)')
        real_popen = subprocess.Popen
        spawned = []

        def spawn_then_interrupt(*args, **kwargs):
            child = real_popen(*args, **kwargs)
            spawned.append(child)
            deadline = time.monotonic() + 5
            while not grandchild_ready.exists():
                self.assertLess(time.monotonic(), deadline, 'grandchild startup timed out')
                time.sleep(0.01)
            # Actual OS signal after spawn, while run_command still has child=None.
            os.kill(os.getpid(), signal.SIGINT)
            return child

        try:
            with mock.patch.object(client.subprocess, 'Popen', side_effect=spawn_then_interrupt):
                code, result, _ = self.invoke('run', '--project', 'project', '--task', 'task', '--',
                    sys.executable, '-c', child_code)
            self.assertEqual((code, result['error']['code']), (130, 'interrupted'))
            self.assertEqual(result['error']['details']['signal'], signal.SIGINT)
            self.assertEqual({sig: signal.getsignal(sig) for sig in handlers}, handlers)
            self.assertIsNotNone(spawned[0].poll(), 'child survived SIGINT during Popen')
            time.sleep(0.9)
            self.assertFalse(marker.exists(), 'grandchild continued after launch interruption')
            proc_stat = Path(f'/proc/{int(grandchild_ready.read_text())}/stat')
            if proc_stat.exists():
                self.assertEqual(proc_stat.read_text().split(') ')[1][0], 'Z')
        finally:
            for child in spawned:
                client.stop_child(child)

    @unittest.skipUnless(os.name == 'posix', 'POSIX process-group signal semantics')
    def test_wrapper_signals_stop_child_and_term_ignoring_grandchild(self):
        executable = Path(__file__).resolve().parents[1] / 'agent-work'
        for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
            with self.subTest(signal=sig):
                child_ready = Path(self.tmp.name) / f'child-{sig}'
                grandchild_ready = Path(self.tmp.name) / f'grandchild-{sig}'
                marker = Path(self.tmp.name) / f'orphan-wrote-{sig}'
                grandchild_code = ('import os, signal, time; from pathlib import Path; '
                    'signal.signal(signal.SIGTERM, signal.SIG_IGN); '
                    f'Path({str(grandchild_ready)!r}).write_text(str(os.getpid())); '
                    f'time.sleep(0.8); Path({str(marker)!r}).touch()')
                child_code = ('import os, subprocess, sys, time; from pathlib import Path; '
                    f'subprocess.Popen([sys.executable, "-c", {grandchild_code!r}]); '
                    f'Path({str(child_ready)!r}).write_text(str(os.getpid())); time.sleep(5)')
                wrapper = subprocess.Popen([str(executable), '--config', str(self.config), '--json',
                    '--project', 'project', 'run', '--task', 'task', '--', sys.executable, '-c', child_code],
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                child_pid = None
                try:
                    deadline = time.monotonic() + 5
                    while not grandchild_ready.exists() or not child_ready.exists():
                        self.assertIsNone(wrapper.poll(), 'wrapper exited before child startup')
                        self.assertLess(time.monotonic(), deadline, 'child/grandchild startup timed out')
                        time.sleep(0.01)
                    child_pid = int(child_ready.read_text())
                    wrapper.send_signal(sig)  # Signal only the wrapper, never the child group.
                    out, err = wrapper.communicate(timeout=10)
                    self.assertEqual(wrapper.returncode, 128 + sig, err)
                    result = json.loads(out)
                    self.assertEqual(result['error']['code'], 'interrupted')
                    if sig != signal.SIGINT:
                        self.assertEqual(result['error']['details']['signal'], sig)
                    time.sleep(0.9)  # A surviving TERM-ignoring descendant would write now.
                    self.assertFalse(marker.exists(), 'orphan grandchild continued after wrapper termination')
                    for pid in (child_pid, int(grandchild_ready.read_text())):
                        proc_stat = Path(f'/proc/{pid}/stat')
                        if proc_stat.exists():
                            self.assertEqual(proc_stat.read_text().split(') ')[1][0], 'Z')
                finally:
                    if wrapper.poll() is None:
                        wrapper.kill()
                    wrapper.communicate(timeout=5)
                    if child_pid is not None:
                        try:
                            os.killpg(child_pid, signal.SIGKILL)
                        except ProcessLookupError:
                            pass

    def test_wrapper_initial_renew_failure_never_starts_child(self):
        self.handler = lambda m, p, b: (409, {'error': {'code': 'lease_expired', 'message': 'Expired', 'details': {}}}) if p.endswith('/renew') else None
        with mock.patch.object(client.subprocess, 'Popen') as launch:
            code, result, _ = self.invoke('run', '--project', 'project', '--task', 'task', '--', 'anything')
        self.assertEqual((code, result['error']['code']), (1, 'lease_expired'))
        launch.assert_not_called()

    def test_wrapper_later_renewal_failure_terminates_real_child(self):
        marker = Path(self.tmp.name) / 'should-not-exist'
        renews = []

        def handler(method, path, body):
            if path.endswith('/renew'):
                renews.append(body)
                if len(renews) == 2:
                    return 503, {'error': {'code': 'service_unavailable', 'message': 'Down', 'details': {}}}

        self.handler = handler
        code, result, _ = self.invoke('run', '--project', 'project', '--task', 'task', '--interval', '0.05', '--',
            sys.executable, '-c', f'import time; from pathlib import Path; time.sleep(2); Path({str(marker)!r}).touch()')
        self.assertEqual((code, result['error']['code']), (1, 'service_unavailable'))
        self.assertEqual(len(renews), 2)
        self.assertFalse(marker.exists())

    def test_wrapper_transfer_does_not_renew_new_lease(self):
        def handler(method, path, body):
            if method == 'GET' and path == '/v1/tasks/task':
                return 200, dict(TASK, lease={'id': 'new-lease', 'session_id': 'other'})

        self.handler = handler
        code, result, _ = self.invoke('run', '--project', 'project', '--task', 'task', '--interval', '0.02', '--', sys.executable, '-c', 'import time; time.sleep(5)')
        self.assertEqual((code, result['error']['code']), (1, 'ownership_conflict'))
        self.assertEqual(sum(c[1].endswith('/renew') for c in self.calls), 1)

    def test_wrapper_rejects_invalid_interval(self):
        for interval in ('301', '0', '-1', 'nan', 'inf'):
            with self.subTest(interval=interval):
                code, result, _ = self.invoke('run', '--project', 'project', '--task', 'task', '--interval', interval, '--', 'anything')
                self.assertEqual((code, result['error']['code']), (1, 'invalid_request'))

    def test_text_status_shows_approval_owners_blockers_reviews_evidence(self):
        task = dict(TASK, blockers=[{'reason': 'Need board'}], review={'commit': OID, 'decision': 'approved'}, completion={'commit': OID, 'evidence': ['Acceptance passes']})
        text = client.render({'project': {'id': 'project', 'name': 'Example'},
            'plans': [{'id': 'plan', 'title': 'Bounded', 'status': 'approved', 'approval': {'message_ref': 'chat#approval'}}], 'tasks': [task]})
        for needed in ('approved', 'chat#approval', 'owner=session', 'Need board', OID, 'Acceptance passes'):
            self.assertIn(needed, text)


if __name__ == '__main__':
    unittest.main()
