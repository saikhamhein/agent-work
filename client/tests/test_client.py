"""Standard-library client tests against a local fake HTTP service."""
import contextlib
import copy
import io
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agent_work as client

SESSION = {'id': 'session', 'provider': 'codex', 'machine': 'machine',
           'native_chat_id': 'chat-123', 'created_at': '2026-11-25T03:00:00Z'}
PROJECT = {'id': 'project', 'name': 'Example', 'revision': 3, 'created_at': '2026-11-25T03:00:00Z'}
TASK = {'id': 'task', 'project_id': 'project', 'title': 'Parser work', 'description': 'Fix empty input',
        'paths': ['src/parser'], 'resources': ['board:imx95'], 'stale_after_seconds': 7200,
        'status': 'working', 'owner_session_id': 'session',
        'owner_last_seen_at': '2026-11-25T03:00:00Z', 'stale': True, 'workspace': 'scratch clone',
        'summary': 'Investigating', 'blocker': 'Need board', 'revision': 7,
        'created_at': '2026-11-25T03:00:00Z', 'updated_at': '2026-11-25T03:00:00Z'}
CONTEXT = {'project': PROJECT, 'session': SESSION, 'tasks': [TASK], 'sessions': [SESSION], 'latest_event_id': 42}
FEEDBACK = {'id': 'feedback', 'title': 'Search failure', 'description': 'Repro steps',
            'category': 'bug', 'status': 'open', 'revision': 3, 'support_count': 2,
            'comment_count': 1, 'duplicate_of': None}


class ClientTests(unittest.TestCase):
    def setUp(self):
        environment = mock.patch.dict(os.environ)
        environment.start()
        self.addCleanup(environment.stop)
        os.environ['AGENT_WORK_SESSION_ID'] = 'session'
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
                if code is None:
                    self.close_connection = True
                    self.connection.shutdown(socket.SHUT_RDWR)
                    self.connection.close()
                    return
                self.send_response(code)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps(result).encode())

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.thread = threading.Thread(target=lambda: self.server.serve_forever(poll_interval=0.02), daemon=True)
        self.thread.start()
        self.addCleanup(self.close_server)
        self.config = Path(self.tmp.name) / 'config.json'
        self.settings = {'url': f'http://127.0.0.1:{self.server.server_port}',
                         'token': 'private-test-token', 'machine': 'machine'}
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
        if path in ('/v1/sessions/me', '/v1/sessions'):
            return 200, SESSION
        if path.startswith('/v1/projects/resolve') or path == '/v1/projects/project':
            return 200, PROJECT
        if method == 'GET' and path in ('/v1/projects/project/context', '/v1/projects/project/status'):
            return 200, CONTEXT
        if method == 'GET' and path.startswith('/v1/tasks/'):
            return 200, copy.deepcopy(TASK)
        if path.startswith('/v1/projects/project/tasks?'):
            return 200, {'items': [TASK], 'next_after': None}
        if method == 'POST':
            if path == '/v1/projects' or path.endswith('/mappings'):
                return 200, PROJECT
            return 200, dict(TASK, revision=body.get('expected_revision', 0) + 1)
        return 200, {'items': [], 'next_after': None}

    def invoke(self, *args, stdin='', json_mode=True):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), mock.patch('sys.stdin', io.StringIO(stdin)):
            code = client.main(['--config', str(self.config), *(['--json'] if json_mode else []), *args])
        return code, json.loads(out.getvalue()) if json_mode else out.getvalue(), err.getvalue()

    def test_globals_anywhere_and_usage_errors(self):
        args = client.parser().parse_args(['--project', 'project', 'task', '--json', 'create', '--title', 'Work', '--config', str(self.config)])
        self.assertEqual((args.project, args.json, args.config), ('project', True, self.config))
        for argv in (['claim'], ['status', '--status', 'review'], ['status', '--task', 'task', '--status', 'open']):
            code, data, _ = self.invoke(*argv)
            self.assertEqual((code, data['error']['code']), (1, 'invalid_request'))
        self.assertEqual(self.calls, [])

    def test_active_context_requires_server_confirmation_and_labels_selection(self):
        for command in ('context', 'status'):
            self.calls.clear()
            self.handler = lambda m, p, b: (200, dict(CONTEXT, view='active')) if p.endswith('?view=active') else None
            code, data, _ = self.invoke(command, '--project', 'project', '--active')
            self.assertEqual((code, data['view']), (0, 'active'))
            self.assertEqual(self.calls[-1][1], '/v1/projects/project/' + command + '?view=active')
            code, text, _ = self.invoke(command, '--project', 'project', '--active', json_mode=False)
            self.assertEqual(code, 0)
            self.assertIn('terminal history omitted', text)
            self.assertIn('Your stale claims', text)
            self.handler = lambda m, p, b: (200, CONTEXT) if p.endswith('?view=active') else None  # Older server ignores view.
            code, error, _ = self.invoke(command, '--project', 'project', '--active')
            self.assertEqual((code, error['error']['code']), (1, 'upgrade_required'))
        for selection in (('--task', 'task'), ('--status', 'done')):
            self.calls.clear()
            code, _, _ = self.invoke('status', '--active', *selection)
            self.assertEqual(code, 1)
            self.assertEqual(self.calls, [])

    def test_feedback_search_paging_filters_and_servicewide_scope(self):
        page = {'items': [FEEDBACK], 'next_after': 19}
        self.handler = lambda m, p, b: (200, page) if p.startswith('/v1/feedback?') else None
        with mock.patch.object(client, 'resolve_project', side_effect=AssertionError('No project lookup')):
            code, result, _ = self.invoke('feedback', '--project', 'ignored', 'search', 'a%_ & b',
                                         '--status', 'implemented', '--category', 'bug', '--after', '17', '--limit', '2')
        self.assertEqual((code, result), (0, page))
        query = client.urllib.parse.parse_qs(client.urllib.parse.urlsplit(self.calls[-1][1]).query)
        self.assertEqual(query, {'q': ['a%_ & b'], 'status': ['implemented'], 'category': ['bug'],
                                 'after': ['17'], 'limit': ['2']})
        self.assertEqual(len(self.calls), 2)
        for args in (['list', '--after', '-1'], ['list', '--limit', '101'],
                     ['comments', 'feedback', '--limit', '0'], ['events', 'feedback', '--limit', '501']):
            self.calls.clear()
            code, result, _ = self.invoke('feedback', *args)
            self.assertEqual((code, result['error']['code']), (1, 'invalid_request'))
            self.assertFalse(any(c[1].startswith('/v1/feedback') for c in self.calls))

    def test_feedback_create_requires_search_even_with_file(self):
        for args, body in (([], {'title': 'New', 'description': 'Steps'}),
                           (['--search-query', ' '], {'title': 'New', 'description': 'Steps'}),
                           (['--search-query', 'symptoms'], {'title': 'New'}),
                           (['--search-query', 'symptoms'], {'title': 'New', 'description': 'Steps', 'search_query': 'bypass'})):
            code, result, _ = self.invoke('feedback', 'create', '--file', '-', *args, stdin=json.dumps(body))
            self.assertEqual((code, result['error']['code']), (1, 'invalid_request'))
        self.assertEqual(self.calls, [])

    def test_feedback_create_searches_all_states_before_post(self):
        self.handler = lambda m, p, b: (201, dict(FEEDBACK, **b)) if p == '/v1/feedback' else None
        code, result, _ = self.invoke('feedback', 'create', '--search-query', 'symptom', '--file', '-',
                                     stdin=json.dumps({'title': 'New', 'description': 'Steps', 'source_project_id': 'provenance'}))
        self.assertEqual(code, 0, result)
        self.assertEqual([(c[0], c[1]) for c in self.calls], [('GET', '/v1/sessions/me'),
                         ('GET', '/v1/feedback?q=symptom&after=0&limit=100'), ('POST', '/v1/feedback')])
        self.assertEqual(self.calls[-1][2], {'title': 'New', 'description': 'Steps', 'source_project_id': 'provenance'})

    def test_feedback_failed_or_malformed_search_never_creates(self):
        for status, response, expected in ((503, {'error': {'code': 'unavailable', 'message': 'offline'}}, 'unavailable'),
                                           (404, {'error': {'code': 'not_found', 'message': 'route missing'}}, 'feedback_unavailable'),
                                           (200, {}, 'invalid_response'),
                                           (200, {'items': ['malformed candidate']}, 'invalid_response')):
            self.handler = lambda m, p, b: (status, response) if p.startswith('/v1/feedback?') else None
            self.calls.clear()
            code, result, _ = self.invoke('feedback', 'create', '--title', 'New', '--description', 'Steps', '--search-query', 'symptom')
            self.assertEqual((code, result['error']['code']), (1, expected))
            self.assertFalse(any(c[0] == 'POST' for c in self.calls))

    def test_feedback_candidates_require_explicit_distinct_reason(self):
        candidate = dict(FEEDBACK, status='duplicate', duplicate_of='canonical')
        def handler(method, path, body):
            if path.startswith('/v1/feedback?'):
                return 200, {'items': [candidate], 'next_after': 2}
            if path == '/v1/feedback':
                return 201, dict(FEEDBACK, **body)
        self.handler = handler
        args = ['feedback', 'create', '--title', 'New', '--description', 'Steps', '--search-query', 'symptom']
        code, result, _ = self.invoke(*args)
        self.assertEqual((code, result['error']['code']), (1, 'feedback_candidates'))
        self.assertEqual(result['error']['details']['candidates'][0]['duplicate_of'], 'canonical')
        self.assertIn('feedback comment', result['error']['message'])
        self.assertIn('feedback vote', result['error']['message'])
        self.assertFalse(any(c[0] == 'POST' for c in self.calls))
        code, result, _ = self.invoke(*args, '--distinct-reason', 'Different version and root cause')
        self.assertEqual(code, 0, result)
        self.assertEqual(self.calls[-1][2]['description'], 'Steps\n\nDistinct from search candidates: Different version and root cause')
        self.assertNotIn('distinct_reason', self.calls[-1][2])

    def test_feedback_children_use_no_revision_and_preserve_duplicate_guidance(self):
        vote = {'feedback_id': 'feedback', 'session_id': 'session', 'created_at': 'now'}
        comment = {'id': 4, 'feedback_id': 'feedback', 'text': 'Evidence', 'author_session_id': 'session', 'created_at': 'now'}
        def handler(method, path, body):
            if path == '/v1/feedback/feedback/vote':
                return 200, vote
            if path == '/v1/feedback/feedback/comments':
                return 201, comment
            if path == '/v1/feedback/duplicate/vote':
                return 409, {'error': {'code': 'invalid_state', 'message': 'Use canonical feedback',
                                      'details': {'canonical_feedback_id': 'feedback'}}}
        self.handler = handler
        for args, expected in ((['vote', 'feedback'], vote), (['vote', 'feedback'], vote),
                               (['comment', 'feedback', '--file', '-'], comment)):
            self.calls.clear()
            code, result, _ = self.invoke('feedback', *args, stdin='{"text":"Evidence"}')
            self.assertEqual((code, result), (0, expected))
            self.assertEqual(len(self.calls), 2)
            self.assertNotIn('expected_revision', self.calls[-1][2])
        code, result, _ = self.invoke('feedback', 'vote', 'duplicate')
        self.assertEqual((code, result['error']['details']['canonical_feedback_id']), (1, 'feedback'))
        for action in ('vote', 'comment'):
            code, result, _ = self.invoke('feedback', action, 'feedback', '--file', '-',
                                         stdin=json.dumps({'expected_revision': 3, **({'text': 'Evidence'} if action == 'comment' else {})}))
            self.assertEqual((code, result['error']['code']), (1, 'invalid_request'))

    def test_feedback_update_fetches_revision_once_and_never_retries_conflict(self):
        def handler(method, path, body):
            if path == '/v1/feedback/feedback':
                return 200, FEEDBACK
            if path == '/v1/feedback/feedback/update':
                return 409, {'error': {'code': 'revision_conflict', 'message': 'changed', 'details': {'current_revision': 4}}}
        self.handler = handler
        code, result, _ = self.invoke('feedback', 'update', 'feedback', '--status', 'accepted', '--reason', 'Reproduced')
        self.assertEqual((code, result['error']['code']), (1, 'revision_conflict'))
        self.assertEqual([c[0] for c in self.calls], ['GET', 'GET', 'POST'])
        self.assertEqual(self.calls[-1][2], {'reason': 'Reproduced', 'status': 'accepted', 'expected_revision': 3})
        self.calls.clear()
        self.invoke('feedback', 'update', 'feedback', '--file', '-',
                    stdin='{"reason":"Reopen","status":"open","implementation_ref":null,"expected_revision":4}')
        self.assertEqual([c[0] for c in self.calls], ['GET', 'POST'])
        self.assertIsNone(self.calls[-1][2]['implementation_ref'])

    def test_feedback_comment_and_event_paging_and_compact_rendering(self):
        for action, limit in (('comments', 100), ('events', 500)):
            self.calls.clear()
            self.invoke('feedback', action, 'feedback', '--after', '5', '--limit', str(limit))
            self.assertEqual(self.calls[-1][1], f'/v1/feedback/feedback/{action}?after=5&limit={limit}')
        text = client.render({'items': [dict(FEEDBACK, status='duplicate', duplicate_of='canonical')], 'next_after': 2})
        self.assertIn('canonical=canonical', text)
        self.assertIn('support=2; comments=1', text)
        self.assertIn('next_after: 2', text)
        self.assertNotIn('Repro steps', text)
        self.assertIn('Repro steps', client.render(FEEDBACK))

    def test_feedback_lost_create_preserves_exact_distinctness_body_and_key(self):
        saved = []
        def handler(method, path, body):
            if path.startswith('/v1/feedback?'):
                return 200, {'items': [FEEDBACK], 'next_after': 1}
            if method == 'POST':
                request = (body, self.calls[-1][3]['Idempotency-Key'])
                if not saved:
                    saved.append(request)
                    return None, None
                self.assertEqual(request, saved[0])
                return 201, dict(FEEDBACK, **body)
        self.handler = handler
        code, result, _ = self.invoke('feedback', 'create', '--title', 'New', '--description', 'Steps',
                                     '--search-query', 'symptom', '--distinct-reason', 'Separate repro')
        self.assertEqual(code, 1)
        details = result['error']['details']
        self.assertEqual(details['request']['path'], '/v1/feedback')
        self.assertNotIn(self.settings['token'], json.dumps(details))
        code, result, _ = self.invoke('feedback', 'create', '--file', '-', '--search-query', 'symptom',
                                     '--distinct-reason', 'Separate repro', '--idempotency-key', details['idempotency_key'],
                                     stdin=json.dumps(details['request']['body']))
        self.assertEqual(code, 0, result)
        self.assertEqual(result['description'].count('Distinct from search candidates:'), 1)

    def test_feedback_retry_replays_lost_create_without_search_or_body_changes(self):
        state = {'saved': None, 'request': None, 'events': 0, 'searches': 0}
        def handler(method, path, body):
            if path.startswith('/v1/feedback?'):
                state['searches'] += 1
                return 200, {'items': [state['saved']] if state['saved'] else [], 'next_after': 1}
            if method == 'POST' and path == '/v1/feedback':
                request = (copy.deepcopy(body), self.calls[-1][3]['Idempotency-Key'],
                           self.calls[-1][3]['X-Agent-Session'])
                if state['saved'] is None:
                    state['request'] = request
                    state['saved'] = dict(FEEDBACK, **body)
                    state['events'] += 1
                    return None, None
                if request != state['request']:
                    return 409, {'error': {'code': 'idempotency_conflict', 'message': 'Changed body'}}
                return 201, state['saved']
        self.handler = handler
        code, error, _ = self.invoke('feedback', 'create', '--search-query', 'timeout',
                                     '--title', 'timeout', '--description', 'Repro steps')
        self.assertEqual((code, error['error']['code']), (1, 'service_unavailable'))
        details = error['error']['details']
        body = details['request']['body']
        self.assertEqual(body, {'title': 'timeout', 'description': 'Repro steps'})
        # Merely providing an existing key never bypasses the new-report gate.
        code, error, _ = self.invoke('feedback', 'create', '--search-query', 'timeout',
                                     '--file', '-', '--idempotency-key', details['idempotency_key'], stdin=json.dumps(body))
        self.assertEqual((code, error['error']['code']), (1, 'feedback_candidates'))
        searches = state['searches']
        self.calls.clear()
        code, result, _ = self.invoke('feedback', 'create', '--retry', '--file', '-',
                                     '--session-id', details['request']['session_id'],
                                     '--idempotency-key', details['idempotency_key'], stdin=json.dumps(body))
        self.assertEqual((code, result), (0, state['saved']))
        self.assertEqual((state['events'], state['searches']), (1, searches))
        self.assertEqual([(c[0], c[1]) for c in self.calls], [('GET', '/v1/sessions/me'), ('POST', '/v1/feedback')])
        self.assertEqual(self.calls[-1][2], body)

    def test_feedback_retry_rejects_missing_snapshot_key_and_overrides_before_network(self):
        base = ['feedback', 'create', '--retry']
        invalid = [[], ['--file', '-'], ['--idempotency-key', 'original']]
        invalid += [['--file', '-', '--idempotency-key', 'original', *extra] for extra in (
            ['--title', 'Changed'], ['--description', 'Changed'], ['--category', 'bug'],
            ['--source-project-id', 'Changed'], ['--distinct-reason', 'Changed'],
            ['--expected-revision', '1'], ['--search-query', 'Changed'])]
        for args in invalid:
            with self.subTest(args=args):
                code, result, _ = self.invoke(*base, *args, stdin='{"title":"Original","description":"Steps"}')
                self.assertEqual((code, result['error']['code']), (1, 'invalid_request'))
        self.assertEqual(self.calls, [])

    def test_session_flag_works_at_every_global_position(self):
        for argv in (['--session-id', 'chosen', 'session', 'show'],
                     ['session', '--session-id', 'chosen', 'show'],
                     ['session', 'show', '--session-id', 'chosen']):
            with self.subTest(argv=argv):
                args = client.parser().parse_args(argv)
                self.assertEqual(args.session_id, 'chosen')
        os.environ['AGENT_WORK_SESSION_ID'] = 'environment'
        self.assertEqual(client.API(self.config).session_id, 'environment')
        self.assertEqual(client.API(self.config, 'explicit').session_id, 'explicit')

    def test_config_selection_uses_explicit_then_environment_then_default(self):
        home = Path(self.tmp.name)
        default = home / '.config/agent-work/client.json'
        default.parent.mkdir(parents=True)
        default.write_text(json.dumps(dict(self.settings, token='default-test-token')))
        default.chmod(0o600)
        missing = str(home / 'missing.json')
        malformed = home / 'malformed.json'
        malformed.write_text('{')
        malformed.chmod(0o600)
        flag = ['--config', str(self.config)]
        cases = [
            (None, ['session', 'show'], 'default-test-token'),
            (str(self.config), ['session', 'show'], self.settings['token']),
            (missing, ['session', 'show'], None),
            (str(malformed), ['session', 'show'], None),
            (missing, [*flag, 'session', 'show'], self.settings['token']),
            (missing, ['session', *flag, 'show'], self.settings['token']),
            (missing, ['session', 'show', *flag], self.settings['token']),
        ]
        for selected, args, expected_token in cases:
            with self.subTest(selected=selected, args=args):
                env = dict(os.environ, HOME=str(home))
                env.pop('AGENT_WORK_CONFIG', None)
                if selected is not None:
                    env['AGENT_WORK_CONFIG'] = selected
                self.calls.clear()
                result = subprocess.run(
                    [sys.executable, str(Path(client.__file__).with_name('agent-work')), '--json', *args],
                    env=env, capture_output=True, text=True, timeout=10)
                if expected_token is None:
                    self.assertEqual(len(self.calls), 0)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertEqual(json.loads(result.stdout)['error']['code'], 'configuration_error')
                else:
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(len(self.calls), 1)
                    self.assertTrue(self.calls[0][3]['Authorization'] == 'Bearer ' + expected_token,
                                    'The request used credentials from the wrong config')

    def test_summary_marks_blocked_and_stale_on_each_owners_ticket(self):
        owners = [
            {'session': SESSION, 'tasks': [
                dict(TASK, id='ticket-a', stale=False),
                dict(TASK, id='ticket-b', blocker=' \t'),
            ]},
            {'session': dict(SESSION, id='other-owner'), 'tasks': [
                dict(TASK, id='ticket-c', owner_session_id='other-owner'),
                dict(TASK, id='ticket-d', owner_session_id='other-owner', blocker=None, stale=False),
            ]},
        ]
        counts = {'working': 4, 'blocked': 2, 'stale': 2}
        summary = {'as_of': TASK['updated_at'], 'totals': counts, 'owners': owners,
                   'projects': [{'project': PROJECT, 'counts': counts}]}
        self.handler = lambda method, path, body: (200, summary) if path == '/v1/summary' else None
        code, text, _ = self.invoke('summary', json_mode=False)
        self.assertEqual(code, 0, text)
        owner = None
        rows = {}
        for line in text.splitlines():
            if line.startswith('Owner '):
                owner = line.split()[1]
            for ticket in ('ticket-a', 'ticket-b', 'ticket-c', 'ticket-d'):
                if ticket in line:
                    rows[ticket] = (owner, '[blocked]' in line, '[stale]' in line)
        self.assertEqual(rows, {
            'ticket-a': ('session', True, False), 'ticket-b': ('session', False, True),
            'ticket-c': ('other-owner', True, True), 'ticket-d': ('other-owner', False, False),
        })

    def test_missing_session_requires_explicit_selection_except_health(self):
        os.environ.pop('AGENT_WORK_SESSION_ID')
        original = self.config.read_bytes()
        for argv in (['context'], ['project', 'list'], ['claim', 'task']):
            code, result, _ = self.invoke(*argv)
            self.assertEqual((code, result['error']['code']), (1, 'session_required'))
            for instruction in ('session register', '--session-id', 'AGENT_WORK_SESSION_ID'):
                self.assertIn(instruction, result['error']['message'])
        self.assertEqual(self.calls, [])
        api = client.API(self.config)
        self.handler = lambda m, p, b: (200, {'status': 'ok', 'api_version': 1}) if p == '/v1/health' else None
        self.assertEqual(api.call('GET', '/health')['status'], 'ok')
        self.assertNotIn('X-Agent-Session', self.calls[-1][3])
        self.assertEqual(self.calls[-1][3]['Authorization'], 'Bearer private-test-token')
        self.assertEqual(self.config.read_bytes(), original)

    def test_old_session_credential_config_is_rejected(self):
        self.settings['session_id'] = 'old-bound-id'
        self.write_config()
        code, result, _ = self.invoke('context', '--session-id', 'explicit')
        self.assertEqual((code, result['error']['code']), (1, 'configuration_error'))
        self.assertEqual(self.calls, [])

    def test_invalid_session_selection_never_sends_a_request(self):
        for value in ('', 'two words', 'session\nInjected: value', '\x00', 'nonascii-é'):
            with self.subTest(value=value):
                code, result, _ = self.invoke('context', '--session-id', value)
                self.assertEqual((code, result['error']['code']), (1, 'invalid_request'))
        os.environ['AGENT_WORK_SESSION_ID'] = ''
        code, result, _ = self.invoke('context')
        self.assertEqual((code, result['error']['code']), (1, 'invalid_request'))
        self.assertEqual(self.calls, [])

    def test_one_machine_config_registers_and_selects_multiple_chat_sessions(self):
        os.environ.pop('AGENT_WORK_SESSION_ID')
        original = self.config.read_bytes()
        registered = {}

        def sessions(method, path, body):
            selected = self.calls[-1][3]['X-Agent-Session']
            if method == 'POST' and path == '/v1/sessions':
                registered[selected] = dict(SESSION, id=selected, **body)
                return 201, registered[selected]
            if path == '/v1/sessions/me':
                return 200, registered[selected]

        self.handler = sessions
        ids = []
        for provider, chat in (('codex', 'chat-a'), ('codex', 'chat-b'), ('codex', 'chat-a'), ('claude', 'chat-a')):
            code, result, _ = self.invoke('session', 'register', '--provider', provider, '--native-chat-id', chat)
            self.assertEqual(code, 0, result)
            self.assertEqual(uuid.UUID(result['id']).version, 5)
            ids.append(result['id'])
        self.assertEqual(ids[0], ids[2])
        self.assertNotEqual(ids[0], ids[1])
        self.assertNotEqual(ids[0], ids[3])
        for selected in ids[:2]:
            code, result, _ = self.invoke('session', 'show', '--session-id', selected)
            self.assertEqual((code, result['id'], result['machine']), (0, selected, 'machine'))
            self.assertEqual(self.calls[-1][3]['X-Agent-Session'], selected)
        self.assertEqual({c[3]['Authorization'] for c in self.calls}, {'Bearer private-test-token'})
        self.assertEqual(len(registered), 3)
        self.assertEqual(self.config.read_bytes(), original)
        self.assertEqual(sorted(p.name for p in Path(self.tmp.name).iterdir()), ['config.json'])

    def test_registration_without_native_chat_generates_fresh_uuid4(self):
        os.environ.pop('AGENT_WORK_SESSION_ID')
        original = self.config.read_bytes()
        self.handler = lambda m, p, b: (201, dict(SESSION, id=self.calls[-1][3]['X-Agent-Session'], **b)) if p == '/v1/sessions' else None
        ids = []
        for _ in range(2):
            code, result, _ = self.invoke('session', 'register', '--provider', 'codex')
            self.assertEqual(code, 0, result)
            self.assertEqual(uuid.UUID(result['id']).version, 4)
            ids.append(result['id'])
            self.assertEqual(self.calls[-1][2], {'provider': 'codex', 'machine': 'machine', 'native_chat_id': None})
        self.assertNotEqual(*ids)
        self.assertEqual(self.config.read_bytes(), original)

    def test_registration_selection_precedes_generation_and_verifies_machine(self):
        self.handler = lambda m, p, b: (201, dict(SESSION, id=self.calls[-1][3]['X-Agent-Session'], **b)) if p == '/v1/sessions' else None
        os.environ['AGENT_WORK_SESSION_ID'] = 'environment'
        code, result, _ = self.invoke('session', 'register', '--provider', 'codex', '--native-chat-id', 'known')
        self.assertEqual((code, result['id']), (0, 'environment'))
        code, result, _ = self.invoke('session', 'register', '--provider', 'codex', '--native-chat-id', 'known', '--session-id', 'explicit')
        self.assertEqual((code, result['id']), (0, 'explicit'))
        self.handler = lambda m, p, b: (201, dict(SESSION, id='explicit', machine='wrong-machine')) if p == '/v1/sessions' else None
        code, result, _ = self.invoke('session', 'register', '--provider', 'codex', '--session-id', 'explicit')
        self.assertEqual((code, result['error']['code']), (1, 'identity_mismatch'))

    def test_lost_registration_response_replays_generated_session_and_key(self):
        os.environ.pop('AGENT_WORK_SESSION_ID')
        state = {'request': None, 'session': None, 'events': 0}

        def register(method, path, body):
            if path == '/v1/sessions':
                headers = self.calls[-1][3]
                request = (method, path, copy.deepcopy(body), headers['X-Agent-Session'], headers['Idempotency-Key'])
                if state['request'] is None:
                    state['request'] = request
                    state['session'] = dict(SESSION, id=headers['X-Agent-Session'], **body)
                    state['events'] += 1
                    return None, None
                if request != state['request']:
                    return 409, {'error': {'code': 'idempotency_conflict', 'message': 'Changed', 'details': {}}}
                return 201, state['session']

        self.handler = register
        original = self.config.read_bytes()
        code, result, _ = self.invoke('session', 'register', '--provider', 'codex')
        self.assertEqual((code, result['error']['code']), (1, 'service_unavailable'))
        details = result['error']['details']
        selected = details['request']['session_id']
        self.assertEqual(uuid.UUID(selected).version, 4)
        code, result, _ = self.invoke('session', 'register', '--session-id', selected,
            '--file', '-', '--idempotency-key', details['idempotency_key'], stdin=json.dumps(details['request']['body']))
        self.assertEqual((code, result['id'], state['events']), (0, selected, 1))
        self.assertEqual(self.config.read_bytes(), original)

    def test_removed_commands_and_flags_are_rejected(self):
        for command in ('plan', 'approve', 'ready', 'review', 'integrate', 'dependencies', 'renew',
                        'block', 'unblock', 'handoff', 'comment', 'submit', 'recover', 'run'):
            with self.subTest(command=command):
                code, data, _ = self.invoke(command)
                self.assertEqual((code, data['error']['code']), (1, 'invalid_request'))
        for argv in (['task', 'create', '--title', 'Work', '--priority', '1'],
                     ['claim', 'task', '--lease-id', 'old'], ['complete', 'task', '--commit', 'old']):
            code, data, _ = self.invoke(*argv)
            self.assertEqual((code, data['error']['code']), (1, 'invalid_request'))
        self.assertEqual(self.calls, [])

    def test_retained_get_routes(self):
        cases = [(['session', 'show'], '/v1/sessions/me'),
                 (['project', 'list'], '/v1/projects'),
                 (['project', 'show', '--project', 'project'], '/v1/projects/project'),
                 (['context', '--project', 'project'], '/v1/projects/project/context'),
                 (['status', '--project', 'project'], '/v1/projects/project/status'),
                 (['status', '--task', 'task'], '/v1/tasks/task'),
                 (['status', '--project', 'project', '--status', 'working'], '/v1/projects/project/tasks?status=working'),
                 (['events', '--project', 'project', '--after', '42', '--limit', '20', '--task', 'task'], '/v1/projects/project/events?after=42&limit=20&task_id=task')]
        for argv, path in cases:
            with self.subTest(argv=argv):
                code, _, err = self.invoke(*argv)
                self.assertEqual((code, err), (0, ''))
                self.assertEqual(self.calls[-1][:2], ('GET', path))
                self.assertEqual(self.calls[-1][3]['Authorization'], 'Bearer private-test-token')
                self.assertEqual(self.calls[-1][3]['X-Agent-Session'], 'session')
        self.assertFalse(any(c[0] == 'POST' for c in self.calls))

    def test_retained_mutation_routes_and_request_shapes(self):
        cases = [(['project', 'create'], {'name': 'Example'}, '/projects', None),
                 (['session', 'register'], {'provider': 'codex', 'native_chat_id': 'chat-123'}, '/sessions', None),
                 (['task', 'create', '--project', 'project'], {'title': 'Work', 'description': '', 'paths': ['src', 'docs'], 'workspace': 'local folder'}, '/projects/project/tasks', None),
                 (['claim', 'task'], {}, '/tasks/task/claim', 7),
                 (['checkpoint', 'task'], {'summary': 'Progress', 'blocker': None, 'workspace': 'local folder'}, '/tasks/task/checkpoint', 7),
                 (['release', 'task'], {'reason': 'Handing off'}, '/tasks/task/release', 7),
                 (['complete', 'task'], {'summary': 'Finished'}, '/tasks/task/complete', 7),
                 (['takeover', 'task'], {'reason': 'Inspected stale workspace'}, '/tasks/task/takeover', 7)]
        for argv, body, path, revision in cases:
            with self.subTest(argv=argv):
                code, result, err = self.invoke(*argv, '--file', '-', '--idempotency-key', 'fixed-key', stdin=json.dumps(body))
                self.assertEqual((code, err), (0, ''), result)
                method, actual_path, actual_body, headers = self.calls[-1]
                self.assertEqual((method, actual_path), ('POST', '/v1' + path))
                expected = dict(body)
                if revision is not None:
                    expected['expected_revision'] = revision
                if argv[:2] == ['session', 'register']:
                    expected['machine'] = 'machine'
                self.assertEqual(actual_body, expected)
                self.assertEqual(headers['Idempotency-Key'], 'fixed-key')
                self.assertEqual(headers['X-Agent-Session'], 'session')
                self.assertNotIn('session_id', actual_body)

    def test_done_sends_exactly_what_complete_sends(self):
        def run(verb, *extra, json_mode=True, stdin=''):
            start = len(self.calls)
            code, output, err = self.invoke(verb, 'task', *extra, '--idempotency-key', 'fixed-key',
                                            json_mode=json_mode, stdin=stdin)
            calls = [(method, path, body, headers.get('Idempotency-Key'), headers['X-Agent-Session'])
                     for method, path, body, headers in self.calls[start:]]
            return code, output, err, calls

        for extra, stdin in ((('--summary', 'Finished'), ''), (('--file', '-'), '{"summary": "Finished"}')):
            for json_mode in (True, False):
                with self.subTest(extra=extra, json_mode=json_mode):
                    complete = run('complete', *extra, json_mode=json_mode, stdin=stdin)
                    done = run('done', *extra, json_mode=json_mode, stdin=stdin)
                    self.assertEqual(done, complete)
                    self.assertEqual(complete[0], 0)
                    self.assertEqual(complete[3][-1][:3], ('POST', '/v1/tasks/task/complete',
                                                           {'summary': 'Finished', 'expected_revision': 7}))
        start = len(self.calls)
        self.assertEqual(self.invoke('done', 'task'), self.invoke('complete', 'task'))
        self.assertEqual(self.invoke('done', 'task')[1]['error']['code'], 'invalid_request')
        self.assertEqual(self.calls[start:], [])

    def test_task_create_requires_only_title_and_paths_flags_are_arrays(self):
        code, _, _ = self.invoke('task', 'create', '--project', 'project', '--title', 'Work')
        self.assertEqual(code, 0)
        self.assertEqual(self.calls[-1][2], {'title': 'Work'})
        code, _, _ = self.invoke('task', 'create', '--project', 'project', '--title', 'Work', '--paths', 'src', '--paths', 'docs', '--workspace', 'plain text')
        self.assertEqual(code, 0)
        self.assertEqual(self.calls[-1][2]['paths'], ['src', 'docs'])
        self.assertEqual(self.calls[-1][2]['workspace'], 'plain text')

    def test_scope_flags_accept_arrays_and_literal_names(self):
        code, _, _ = self.invoke('task', 'create', '--title', 'Mixed paths',
                                 '--paths', '["src/a","src/b"]', '--paths', '[tag]/read me',
                                 '--resources', '["board:a","board:b"]')
        self.assertEqual(code, 0)
        body = self.calls[-1][2]
        self.assertEqual(body['paths'], ['src/a', 'src/b', '[tag]/read me'])
        self.assertEqual(body['resources'], ['board:a', 'board:b'])
        self.calls.clear()
        for bad in ('["unfinished"', '[["nested"]]', '[123]'):
            code, data, _ = self.invoke('claim', 'task', '--paths', bad)
            self.assertEqual((code, data['error']['code']), (1, 'invalid_request'))
        self.assertEqual(self.calls, [])

    def test_file_stdin_overrides_null_blocker_and_pinned_revision(self):
        path = Path(self.tmp.name) / 'checkpoint.json'
        original = {'summary': 'Old', 'blocker': None, 'expected_revision': 4}
        path.write_text(json.dumps(original))
        code, _, _ = self.invoke('checkpoint', 'task', '--file', str(path), '--summary', 'New\nRésumé', '--expected-revision', '6')
        self.assertEqual(code, 0)
        self.assertEqual(self.calls[-1][2], dict(original, summary='New\nRésumé', expected_revision=6))
        self.assertEqual(json.loads(path.read_text()), original)
        self.assertFalse(any(c[1] == '/v1/tasks/task' for c in self.calls))
        code, _, _ = self.invoke('checkpoint', 'task', '--summary', 'Next')
        self.assertEqual(code, 0)
        self.assertNotIn('blocker', self.calls[-1][2])

    def test_invalid_files_required_fields_revisions_and_removed_fields(self):
        cases = [(['task', 'create'], {}), (['checkpoint', 'task'], {'summary': ' '}),
                 (['takeover', 'task'], {}), (['claim', 'task'], {'expected_revision': True}),
                 (['claim', 'task'], {'expected_revision': 0}), (['claim', 'task'], {'lease_id': 'old'}),
                 (['task', 'create'], {'title': 'Work', 'expected_revision': 1}),
                 (['session', 'register'], {'provider': 'codex', 'expected_revision': 1}),
                 (['release', 'task'], []), (['release', 'task'], {'reason': 'Fine', 'session_id': 'other'})]
        for argv, body in cases:
            with self.subTest(argv=argv, body=body):
                code, result, _ = self.invoke(*argv, '--file', '-', stdin=json.dumps(body))
                self.assertEqual((code, result['error']['code']), (1, 'invalid_request'))
        self.assertEqual(self.calls, [])

    def test_mapping_resolves_explicit_checkout_roots_and_keeps_config(self):
        with mock.patch.object(client, 'checkout_root', return_value='/local/clone'):
            code, _, _ = self.invoke('context')
            self.assertEqual(code, 0)
            self.assertIn('machine=machine&path=%2Flocal%2Fclone', self.calls[-2][1])
            code, _, _ = self.invoke('project', 'map', '--project', 'project', '--path', '/local/clone')
            self.assertEqual(code, 0)
            self.assertEqual(self.calls[-1][:3], ('POST', '/v1/projects/project/mappings',
                {'checkout_path': '/local/clone', 'machine': 'machine', 'expected_revision': 3}))
            code, _, _ = self.invoke('project', 'resolve', '--path', '/local/clone')
            self.assertEqual(code, 0)
            self.assertIn('/projects/resolve?', self.calls[-1][1])
        self.assertEqual(json.loads(self.config.read_text()), self.settings)

    def test_unmapped_checkout_fails_without_local_queue(self):
        self.handler = lambda m, p, b: (404, {'error': {'code': 'not_found', 'message': 'No mapping', 'details': {}}}) if '/resolve?' in p else None
        code, result, _ = self.invoke('context')
        for instruction in ("isn't mapped", 'project map', '--project'):
            self.assertIn(instruction, result['error']['message'])
        self.assertEqual((code, result['error']['code']), (1, 'not_found'))
        self.assertFalse(any(c[0] == 'POST' for c in self.calls))
        self.assertEqual(sorted(p.name for p in Path(self.tmp.name).iterdir()), ['config.json'])

    def test_worktrees_share_main_root_and_clones_remain_distinct(self):
        repo = Path(self.tmp.name) / 'repo'
        subprocess.run(['git', 'init', '-q', str(repo)], check=True)
        subprocess.run(['git', '-C', str(repo), '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid', 'commit', '-q', '--allow-empty', '-m', 'init'], check=True)
        worktree = repo / '.claude' / 'worktrees' / 'watching'
        worktree.parent.mkdir(parents=True)
        subprocess.run(['git', '-C', str(repo), 'worktree', 'add', '-q', str(worktree), '-b', 'other'], check=True)
        clone = Path(self.tmp.name) / 'clone'
        subprocess.run(['git', 'clone', '-q', str(repo), str(clone)], check=True)
        for root in (repo, worktree, clone):
            nested = root / 'nested'
            nested.mkdir()
            self.assertEqual(client.checkout_root(nested), str(repo if root == worktree else root))
            self.assertEqual(client.checkout_root(nested, shared=False), str(root))
        def mapping(method, path, body):
            if '/resolve?' in path:
                if client.urllib.parse.parse_qs(client.urllib.parse.urlsplit(path).query)['path'] == [str(repo)]:
                    return 200, PROJECT
                return 404, {'error': {'code': 'not_found', 'message': 'Object not found', 'details': {}}}
        self.handler = mapping
        code, result, _ = self.invoke('project', 'resolve', '--path', str(worktree / 'nested'))
        self.assertEqual((code, result), (0, PROJECT))
        resolves = [call for call in self.calls if '/resolve?' in call[1]]
        self.assertEqual(len(resolves), 2)
        self.assertIn('path=' + client.quote(worktree), resolves[0][1])
        self.assertIn('path=' + client.quote(repo), resolves[1][1])
        code, _, _ = self.invoke('project', 'map', '--project', 'project', '--path', str(worktree))
        self.assertEqual(code, 0)
        self.assertEqual(self.calls[-1][2]['checkout_path'], str(repo))
        # An explicit worktree mapping wins over the common mapping.
        self.handler = None
        self.calls.clear()
        code, _, _ = self.invoke('project', 'resolve', '--path', str(worktree))
        self.assertEqual(code, 0)
        self.assertEqual(sum('/resolve?' in call[1] for call in self.calls), 1)
        self.assertEqual(client.checkout_root(self.tmp.name), self.tmp.name)

    def test_linked_checkout_honors_separate_metadata_and_main_checkout_mappings(self):
        base = Path(self.tmp.name)
        main, metadata, linked = (base / name for name in ('child', 'metadata', 'linked'))
        subprocess.run(['git', 'init', '-q', f'--separate-git-dir={metadata}', str(main)], check=True)
        subprocess.run(['git', '-C', str(main), '-c', 'user.name=QA', '-c', 'user.email=qa@example.invalid',
                        'commit', '-q', '--allow-empty', '-m', 'initial'], check=True)
        subprocess.run(['git', '-C', str(main), 'worktree', 'add', '-q', '-b', 'linked', str(linked)], check=True)
        # Without a back-reference a fresh map uses the metadata path from either checkout.
        for checkout in (main, linked):
            code, _, _ = self.invoke('project', 'map', '--project', 'project', '--path', str(checkout))
            self.assertEqual(code, 0)
            self.assertEqual(self.calls[-1][2]['checkout_path'], str(metadata))
        # Git submodules store a relative core.worktree in their separate metadata.
        subprocess.run(['git', '--git-dir', str(metadata), 'config', 'core.worktree', '../child'], check=True)
        for mapped in (main, metadata):
            def resolve(method, path, body):
                if '/resolve?' in path:
                    if client.urllib.parse.parse_qs(client.urllib.parse.urlsplit(path).query)['path'] == [str(mapped)]:
                        return 200, PROJECT
                    return 404, {'error': {'code': 'not_found', 'message': 'No mapping', 'details': {}}}
            self.handler = resolve
            code, result, _ = self.invoke('project', 'resolve', '--path', str(linked))
            self.assertEqual((code, result), (0, PROJECT))

    def test_resource_and_stale_window_flags_and_json(self):
        code, _, _ = self.invoke('task', 'create', '--title', 'Watch', '--resources', 'board:imx95',
                                 '--resources', 'probe:one', '--stale-after-seconds', '7200')
        self.assertEqual(code, 0)
        self.assertEqual(self.calls[-1][2], {'title': 'Watch', 'resources': ['board:imx95', 'probe:one'],
                                           'stale_after_seconds': 7200})
        for action, extra in [('claim', []), ('checkpoint', ['--summary', 'Still watching'])]:
            code, _, _ = self.invoke(action, 'task', *extra, '--stale-after-seconds', '10800')
            self.assertEqual(code, 0)
            self.assertEqual(self.calls[-1][2]['stale_after_seconds'], 10800)
        for invalid in (0, -1, True, None, 1.5, '7200', 2**63):
            self.calls.clear()
            code, result, _ = self.invoke('task', 'create', '--file', '-',
                stdin=json.dumps({'title': 'Bad', 'stale_after_seconds': invalid}))
            self.assertEqual((code, result['error']['code']), (1, 'invalid_request'))
            self.assertEqual(self.calls, [])

    def test_shared_mapping_does_not_mask_service_or_auth_errors(self):
        for failure in ('service_unavailable', 'forbidden'):
            self.calls.clear()
            self.handler = lambda m, p, b: (403, {'error': {'code': failure, 'message': 'Failed', 'details': {}}}) if '/resolve?' in p else None
            with mock.patch.object(client, 'checkout_root', side_effect=['/worktree', '/main']):
                code, result, _ = self.invoke('context')
            self.assertEqual((code, result['error']['code']), (1, failure))
            self.assertEqual(sum('/resolve?' in call[1] for call in self.calls), 1)

    def test_identity_and_mapping_machine_checks_prevent_writes(self):
        code, result, _ = self.invoke('--session-id', 'different', 'claim', 'task')
        self.assertEqual((code, result['error']['code']), (1, 'identity_mismatch'))
        self.assertEqual(len(self.calls), 1)
        code, result, _ = self.invoke('project', 'map', '--project', 'project', '--file', '-', stdin='{"machine":"other"}')
        self.assertEqual((code, result['error']['code']), (1, 'identity_mismatch'))
        self.assertFalse(any(c[0] == 'POST' for c in self.calls))

    def test_registration_checks_identity_and_no_actor_authority_field(self):
        code, result, _ = self.invoke('session', 'register', '--provider', 'codex')
        self.assertEqual(code, 0)
        self.assertEqual(self.calls[-1][2], {'provider': 'codex', 'machine': 'machine', 'native_chat_id': None})
        code, result, _ = self.invoke('--session-id', 'other', 'session', 'register', '--provider', 'codex')
        self.assertEqual((code, result['error']['code']), (1, 'identity_mismatch'))

    def test_antigravity_registration_derives_stable_session_and_renders_owner(self):
        expected_id = str(uuid.uuid5(
            uuid.NAMESPACE_URL,
            'agent-work:' + json.dumps(['machine', 'antigravity', 'conv-123'], ensure_ascii=False, separators=(',', ':')),
        ))
        agy_session = dict(SESSION, id=expected_id, provider='antigravity', native_chat_id='conv-123')
        agy_context = dict(CONTEXT, session=agy_session, sessions=[agy_session],
                           tasks=[dict(TASK, owner_session_id=expected_id)])

        def handler(method, path, body):
            if path in ('/v1/sessions', '/v1/sessions/me'):
                return 201 if method == 'POST' else 200, agy_session
            if path == '/v1/projects/project/context':
                return 200, agy_context

        self.handler = handler
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop('AGENT_WORK_SESSION_ID', None)
            code, result, _ = self.invoke('session', 'register', '--provider', 'antigravity', '--native-chat-id', 'conv-123')
        self.assertEqual((code, result['id'], result['provider']), (0, expected_id, 'antigravity'))
        self.assertEqual(self.calls[-1][2], {'provider': 'antigravity', 'machine': 'machine', 'native_chat_id': 'conv-123'})
        code, text, err = self.invoke('--session-id', expected_id, 'context', '--project', 'project', json_mode=False)
        self.assertEqual((code, err), (0, ''))
        self.assertIn('(antigravity / machine / chat=conv-123)', text)

    def test_conflicts_preserve_details_without_automatic_retry_or_takeover(self):
        envelope = {'error': {'code': 'path_conflict', 'message': 'Held', 'details': {
            'task_id': 'other', 'owner_session_id': 'other-session', 'path': 'src', 'current_revision': 4}}}
        self.handler = lambda m, p, b: (409, envelope) if m == 'POST' else None
        for code_name in ('path_conflict', 'revision_conflict', 'not_stale'):
            envelope['error']['code'] = code_name
            code, result, _ = self.invoke('takeover' if code_name == 'not_stale' else 'claim', 'task',
                *(['--reason', 'Inspected'] if code_name == 'not_stale' else []))
            self.assertEqual((code, result), (1, envelope))
        self.assertEqual(sum(c[0] == 'POST' for c in self.calls), 3)

    def test_summary_blocker_marker_matches_unicode_whitespace_counts(self):
        for blocker, count in (('\x1c', 1), ('\x1d', 1), ('\x1e', 1), ('\x1f', 1), ('\u2003', 0)):
            with self.subTest(blocker=ascii(blocker)):
                counts = {'working': 1, 'blocked': count}
                summary = {'as_of': TASK['updated_at'], 'totals': counts,
                           'projects': [{'project': PROJECT, 'counts': counts}],
                           'owners': [{'session': SESSION, 'tasks': [dict(TASK, blocker=blocker)]}]}
                text = client.render(summary)
                self.assertIn(f'blocked={count}', text)
                owner_row = next(line for line in text.splitlines() if TASK['title'] in line)
                self.assertEqual(owner_row.count('[blocked]'), count)

    def test_text_status_shows_real_owner_paths_progress_blocker_and_freshness(self):
        owner = dict(SESSION, id='other-owner', provider='claude', machine='other-machine', native_chat_id='other-chat')
        context = dict(CONTEXT, tasks=[dict(TASK, owner_session_id=owner['id'])], sessions=[SESSION, owner])
        self.handler = lambda m, p, b: (200, context) if p.endswith('/context') or p.endswith('/status') else None
        for args in (['context', '--project', 'project'], ['status', '--task', 'task'],
                     ['status', '--project', 'project', '--status', 'working']):
            code, text, err = self.invoke(*args, json_mode=False)
            self.assertEqual((code, err), (0, ''))
            self.assertNotIn('Your stale claims', text)
            for needed in ('Parser work', 'other-owner', 'claude', 'other-machine', 'other-chat', 'src/parser', 'scratch clone',
                           'board:imx95', 'stale_after_seconds=7200', 'Investigating', 'Need board',
                           '2026-11-25T03:00:00Z', 'stale=True', 'latest_event_id: 42'):
                self.assertIn(needed, text)
        context['tasks'].append(dict(TASK, id='mine'))
        code, text, _ = self.invoke('context', '--project', 'project', json_mode=False)
        self.assertEqual(code, 0)
        self.assertEqual(text.splitlines()[1], 'Your stale claims (checkpoint, release or finish): mine')
        self.assertFalse(any(c[0] == 'POST' for c in self.calls))

    def test_outage_config_and_usage_errors_are_json_secret_free(self):
        self.settings['url'] = 'http://127.0.0.1:1'
        self.write_config()
        code, result, err = self.invoke('context')
        self.assertEqual((code, result['error']['code'], err), (1, 'service_unavailable', ''))
        self.assertNotIn(self.settings['token'], json.dumps(result))
        self.config.chmod(0o644)
        code, result, _ = self.invoke('context')
        self.assertEqual(result['error']['code'], 'configuration_error')
        self.write_config()
        self.settings['coordinator'] = True
        self.write_config()
        code, result, _ = self.invoke('context')
        self.assertEqual(result['error']['code'], 'configuration_error')

    def test_redirects_proxy_and_remote_token_echo_are_safe(self):
        api = client.API(self.config)
        self.assertIsNone(client.NoRedirect().redirect_request(None, None, 302, '', {}, 'http://other'))
        with mock.patch.dict(os.environ, {'http_proxy': 'http://127.0.0.1:1', 'HTTP_PROXY': 'http://127.0.0.1:1', 'no_proxy': '', 'NO_PROXY': ''}):
            self.assertEqual(api.call('GET', '/sessions/me')['id'], 'session')
        self.handler = lambda m, p, b: (401, {'error': {'code': 'unauthorized', 'message': self.settings['token'], 'details': {'value': self.settings['token']}}})
        code, result, _ = self.invoke('session', 'show')
        self.assertEqual(code, 1)
        self.assertNotIn(self.settings['token'], json.dumps(result))

    def test_lost_success_snapshot_replays_original_revision_and_key_once(self):
        state = {'revision': 7, 'events': 0, 'saved': None, 'request': None}

        def handler(method, path, body):
            if method == 'GET' and path == '/v1/tasks/task':
                return 200, dict(TASK, revision=state['revision'])
            if method == 'POST':
                request = (method, path, copy.deepcopy(body), self.calls[-1][3]['Idempotency-Key'], self.calls[-1][3]['X-Agent-Session'])
                if state['saved'] is None:
                    state['request'] = request
                    state['revision'] += 1
                    state['events'] += 1
                    state['saved'] = dict(TASK, revision=state['revision'])
                    return None, None
                if request != state['request']:
                    return 409, {'error': {'code': 'idempotency_conflict', 'message': 'Changed', 'details': {}}}
                return 200, state['saved']

        self.handler = handler
        code, error, _ = self.invoke('checkpoint', 'task', '--summary', 'Progress')
        details = error['error']['details']
        self.assertEqual((code, error['error']['code']), (1, 'service_unavailable'))
        self.assertEqual(details['request'], {'method': 'POST', 'path': '/v1/tasks/task/checkpoint',
            'session_id': 'session', 'body': {'summary': 'Progress', 'expected_revision': 7}})
        self.assertNotIn(self.settings['token'], json.dumps(error))
        reads = sum(c[1] == '/v1/tasks/task' for c in self.calls)
        code, result, _ = self.invoke('checkpoint', 'task', '--session-id', details['request']['session_id'], '--file', '-', '--idempotency-key',
            details['idempotency_key'], stdin=json.dumps(details['request']['body']))
        self.assertEqual((code, result['revision'], state['revision'], state['events']), (0, 8, 8, 1))
        self.assertEqual(sum(c[1] == '/v1/tasks/task' for c in self.calls), reads)
        self.assertEqual(sorted(p.name for p in Path(self.tmp.name).iterdir()), ['config.json'])

    def test_ambiguous_snapshot_redacts_secrets_and_marks_nonreplayable(self):
        api = client.API(self.config)
        with mock.patch.object(api.opener, 'open', side_effect=client.urllib.error.URLError('private internal detail')) as send:
            with self.assertRaises(client.WorkError) as failure:
                api.call('POST', '/tasks/task/checkpoint', {'summary': self.settings['token'], 'expected_revision': 7}, 'key')
        details = failure.exception.envelope['error']['details']
        self.assertEqual(send.call_count, 1)
        self.assertTrue(details['request_redacted'])
        self.assertEqual(details['request']['body']['summary'], '[redacted]')
        self.assertNotIn(self.settings['token'], json.dumps(details))
        self.assertNotIn('private internal detail', str(failure.exception))

    def test_executable_and_module_entrypoints_return_json_errors(self):
        for argv in ([str(Path(client.__file__).with_name('agent-work'))],
                     [sys.executable, '-m', 'agent_work']):
            result = subprocess.run([*argv, '--json', '--config', str(self.config), 'claim'],
                env=dict(os.environ, PYTHONPATH=str(Path(client.__file__).parent)), capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 1)
            self.assertEqual(json.loads(result.stdout)['error']['code'], 'invalid_request')
            self.assertEqual(result.stderr, '')


if __name__ == '__main__':
    unittest.main()
