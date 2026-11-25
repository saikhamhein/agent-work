"""Black-box CLI safety tests. Run: python3 -m unittest discover -s tests -p 'test_cli_*.py'.

AGENT_WORK_CLI may select an implementation in a separate checkout. No client
internals are imported and no production configuration or service is contacted.
"""
import contextlib
import http.server
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import unittest

CLI = Path(os.environ.get('AGENT_WORK_CLI', Path(__file__).resolve().parents[1] / 'client/agent_work.py'))
TOKEN = 'qa-test-only-secret'
SESSION = {'id': 'qa-cli', 'provider': 'codex', 'machine': 'qa-machine'}
TASK = {'id': 'task-qa', 'revision': 5, 'stage': 'working', 'owner_session_id': 'qa-cli',
        'recovery_required': False, 'lease': {'id': 'lease-qa', 'session_id': 'qa-cli'}}


@contextlib.contextmanager
def service(respond):
    requests = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def handle_request(self):
            length = int(self.headers.get('Content-Length', 0))
            body = json.loads(self.rfile.read(length)) if length else None
            requests.append((self.command, self.path, body, self.headers.get('Idempotency-Key')))
            result = respond(requests[-1], requests)
            if result is None:
                self.connection.shutdown(socket.SHUT_RDWR)
                self.connection.close()
                return
            status, value = result
            data = json.dumps(value).encode()
            self.send_response(status)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_GET = do_POST = handle_request

    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f'http://127.0.0.1:{server.server_port}', requests
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


class CLIFailures(unittest.TestCase):
    def setUp(self):
        self.assertTrue(CLI.is_file(), f'CLI not integrated at {CLI}; set AGENT_WORK_CLI to test a separate checkout')
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.config = self.root / 'client.json'

    def configure(self, url):
        self.config.write_text(json.dumps({'url': url, 'token': TOKEN, 'session_id': 'qa-cli',
                                          'machine': 'qa-machine', 'project_id': 'project-qa'}))
        self.config.chmod(0o600)

    def run_cli(self, *args):
        env = dict(os.environ, HOME=str(self.root), XDG_CONFIG_HOME=str(self.root / 'config'))
        return subprocess.run([sys.executable, str(CLI), '--config', str(self.config), '--json', *args],
                              cwd=self.root, env=env, capture_output=True, text=True, timeout=10)

    def assert_error(self, result, code):
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertNotIn(TOKEN, result.stdout + result.stderr)
        value = json.loads(result.stdout)
        self.assertEqual(value['error']['code'], code, value)
        self.assertIsInstance(value['error']['details'], dict)
        return value

    def test_unavailable_service_fails_without_creating_a_local_queue(self):
        # A bound but non-listening socket reserves the port while ensuring refusal.
        with socket.socket() as closed:
            closed.bind(('127.0.0.1', 0))
            self.configure(f'http://127.0.0.1:{closed.getsockname()[1]}')
            before = self.config.read_bytes()
            self.assert_error(self.run_cli('context'), 'service_unavailable')
            self.assertEqual(self.config.read_bytes(), before)
            self.assertEqual(sorted(p.name for p in self.root.iterdir()), ['client.json'])

    def test_revision_conflict_preserves_envelope_and_is_not_silently_retried(self):
        envelope = {'error': {'code': 'revision_conflict', 'message': 'Task changed',
                              'details': {'current_revision': 6}}}

        def respond(req, _):
            if req[1] == '/v1/sessions/me':
                return 200, SESSION
            return 409, envelope

        with service(respond) as (url, requests):
            self.configure(url)
            result = self.run_cli('renew', 'task-qa', '--lease-id', 'lease-qa',
                                  '--expected-revision', '5', '--idempotency-key', 'qa-known-retry')
            self.assertEqual(self.assert_error(result, 'revision_conflict'), envelope)
            posts = [r for r in requests if r[0] == 'POST']
            self.assertEqual(len(posts), 1)
            self.assertEqual(posts[0][2], {'lease_id': 'lease-qa', 'expected_revision': 5})
            self.assertEqual(posts[0][3], 'qa-known-retry')

    def test_connection_loss_after_mutation_reports_failure_and_keeps_no_queue(self):
        def respond(req, _):
            return (200, SESSION) if req[1] == '/v1/sessions/me' else None

        with service(respond) as (url, requests):
            self.configure(url)
            result = self.run_cli('renew', 'task-qa', '--lease-id', 'lease-qa',
                                  '--expected-revision', '5', '--idempotency-key', 'qa-ambiguous-outcome')
            self.assert_error(result, 'service_unavailable')
            posts = [r for r in requests if r[0] == 'POST']
            self.assertGreaterEqual(len(posts), 1)
            self.assertTrue(all(r[3] == 'qa-ambiguous-outcome' and r[2] == posts[0][2] for r in posts))
            self.assertEqual(sorted(p.name for p in self.root.iterdir()), ['client.json'])

    def test_identity_mismatch_prevents_mutation(self):
        with service(lambda *_: (200, dict(SESSION, id='another-session'))) as (url, requests):
            self.configure(url)
            self.assert_error(self.run_cli('renew', 'task-qa', '--lease-id', 'lease-qa',
                                           '--expected-revision', '5'), 'identity_mismatch')
            self.assertFalse(any(r[0] == 'POST' for r in requests))

    def test_wrapper_does_not_start_child_if_initial_renewal_fails(self):
        def respond(req, _):
            if req[1] == '/v1/sessions/me':
                return 200, SESSION
            if req[1].endswith('/context'):
                return 200, {'tasks': [TASK]}
            return 409, {'error': {'code': 'lease_expired', 'message': 'Expired', 'details': {}}}

        with service(respond) as (url, _):
            self.configure(url)
            result = self.run_cli('run', '--task', 'task-qa', '--', sys.executable, '-c',
                                  'from pathlib import Path; Path("child-started").touch()')
            self.assert_error(result, 'lease_expired')
            self.assertFalse((self.root / 'child-started').exists())

    def test_wrapper_terminates_child_when_later_renewal_loses_authority(self):
        def respond(req, requests):
            if req[1] == '/v1/sessions/me':
                return 200, SESSION
            if req[1].endswith('/context'):
                return 200, {'tasks': [TASK]}
            if req[0] == 'GET':
                return 200, TASK
            if sum(r[0] == 'POST' for r in requests) == 1:
                return 200, dict(TASK, revision=6)
            return 409, {'error': {'code': 'ownership_conflict', 'message': 'Transferred', 'details': {}}}

        with service(respond) as (url, requests):
            self.configure(url)
            child_code = ('import signal,time; from pathlib import Path; '
                          'signal.signal(signal.SIGTERM,lambda *_:(Path("child-stopped").touch(),exit(0))); '
                          'Path("child-started").touch(); time.sleep(30); Path("child-finished").touch()')
            result = self.run_cli('run', '--task', 'task-qa', '--interval', '0.2', '--',
                                  sys.executable, '-c', child_code)
            self.assert_error(result, 'ownership_conflict')
            self.assertTrue((self.root / 'child-started').exists())
            self.assertTrue((self.root / 'child-stopped').exists(), 'wrapper did not terminate child')
            self.assertFalse((self.root / 'child-finished').exists())
            self.assertGreaterEqual(sum(r[0] == 'POST' for r in requests), 2)


if __name__ == '__main__':
    unittest.main()
