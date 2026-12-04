"""Small real-server/CLI test for shared ownership visibility, using temporary state.

Run: python3 -m unittest discover -s tests -p 'test_board_cli.py' -v
The fixture builds the local server once; no real user configuration is used.
Optional AGENT_WORK_SERVER/AGENT_WORK_CLI select explicit executable paths.
"""
import contextlib
import hashlib
import json
import os
from pathlib import Path
import secrets
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
import uuid

ROOT = Path(__file__).resolve().parents[1]
SERVER = Path(os.environ.get('AGENT_WORK_SERVER', ROOT / 'target/debug/agent-work-server')).resolve()
CLI = Path(os.environ.get('AGENT_WORK_CLI', ROOT / 'client/agent-work')).resolve()


class BoardCLI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if 'AGENT_WORK_SERVER' not in os.environ:
            result = subprocess.run(['cargo', 'build', '--quiet', '--bin', 'agent-work-server'],
                                    cwd=ROOT, capture_output=True, text=True, timeout=120)
            if result.returncode:
                raise AssertionError('Server build failed:\n' + result.stderr)

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='ownership-board-qa-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.db = self.root / 'board.sqlite'
        self.log = self.root / 'server.log'
        self.config = self.root / 'server.toml'
        self.process = None
        self.project = None
        machine_token = secrets.token_urlsafe(32)
        self.tokens = {actor: machine_token for actor in ('a', 'b')}
        self.ids = {actor: str(uuid.uuid4()) for actor in self.tokens}
        self.clients = {}
        with socket.socket() as reserved:
            reserved.bind(('127.0.0.1', 0))
            port = reserved.getsockname()[1]
        self.url = f'http://127.0.0.1:{port}'
        config = [f'listen = "127.0.0.1:{port}"', f'database = {json.dumps(str(self.db))}']
        config += ['[[tokens]]', 'name = "qa-machine"',
                   f'sha256 = "{hashlib.sha256(machine_token.encode()).hexdigest()}"',
                   'machine = "qa-local"']
        for actor, token in self.tokens.items():
            home = self.root / 'clients' / actor
            home.mkdir(parents=True, mode=0o700)
            client = home / 'client.json'
            client.write_text(json.dumps({'url': self.url, 'token': token,
                                          'machine': 'qa-local'}))
            client.chmod(0o600)
            self.clients[actor] = client
        self.config.write_text('\n'.join(config) + '\n')
        self.config.chmod(0o600)
        self.addCleanup(self.stop)
        self.server_command('init', '--database', str(self.db))
        self.server_command('check', '--config', str(self.config))
        self.start()
        for actor in self.tokens:
            registered = self.call(actor, 'session', 'register', '--provider', 'codex',
                                   '--native-chat-id', f'local-simulation:{actor}')
            self.assertEqual(registered['id'], self.ids[actor])
        self.project = self.call('a', 'project', 'create', '--name', 'Shared ownership QA')

    def safe(self, text):
        for token in self.tokens.values():
            text = text.replace(token, '[redacted]')
        return text

    def server_command(self, *args):
        result = subprocess.run([str(SERVER), *args], cwd=self.root,
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, self.safe(result.stdout + result.stderr))

    def start(self):
        with self.log.open('ab') as output:
            self.process = subprocess.Popen([str(SERVER), 'serve', '--config', str(self.config)],
                                            cwd=self.root, stdout=output, stderr=output)
        deadline = time.monotonic() + 5
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                self.fail('Server exited: ' + self.safe(self.log.read_text()))
            request = urllib.request.Request(self.url + '/v1/health', headers={
                'Authorization': 'Bearer ' + self.tokens['a']})
            try:
                with opener.open(request, timeout=0.2) as response:
                    health = json.load(response)
                    self.assertEqual(health['status'], 'ok')
                    self.assertEqual(health['api_version'], 1)
                    return
            except (OSError, urllib.error.URLError):
                time.sleep(0.025)
        self.fail('Server startup timed out: ' + self.safe(self.log.read_text()))

    def stop(self):
        if self.process is None:
            return
        process, self.process = self.process, None
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
                self.fail('Server did not shut down on SIGTERM')
        self.assertEqual(process.returncode, 0, self.safe(self.log.read_text()))

    def invoke(self, actor, *args, body=None, readable=False, cwd=None, select_project=True):
        command = [sys.executable, str(CLI), '--config', str(self.clients[actor]), '--session-id', self.ids[actor]]
        if not readable:
            command += ['--json']
        if self.project and select_project:
            command += ['--project', self.project['id']]
        command += list(args)
        if body is not None:
            command += ['--file', '-']
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1')
        env.pop('AGENT_WORK_SESSION_ID', None)
        result = subprocess.run(command, cwd=cwd or self.root, env=env, input=None if body is None else json.dumps(body),
                                capture_output=True, text=True, timeout=10)
        self.assertFalse(any(token in result.stdout + result.stderr for token in self.tokens.values()),
                         'Secret leaked; output suppressed')
        return result

    def call(self, actor, *args, body=None, error=None, select_project=True):
        result = self.invoke(actor, *args, body=body, select_project=select_project)
        try:
            value = json.loads(result.stdout)
        except ValueError:
            self.fail(f'CLI exit {result.returncode} did not return JSON: ' + self.safe(result.stdout + result.stderr))
        if error:
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(value['error']['code'], error, self.safe(str(value)))
        else:
            self.assertEqual(result.returncode, 0, self.safe(result.stdout + result.stderr))
        return value

    def task(self, title, paths):
        return self.call('a', 'task', 'create', body={'title': title, 'paths': paths})

    def test_summary_ignores_existing_blank_blockers_without_rewriting_tasks_or_history(self):
        blockers = {}
        for actor, blocker in [('a', ''), ('b', ' \t\n')]:
            ticket = self.task(f'Legacy claim {actor}', [])['id']
            self.call(actor, 'claim', ticket)
            blockers[ticket] = blocker
        events = self.call('a', 'events')
        self.stop()
        with contextlib.closing(sqlite3.connect(self.db)) as db, db:
            for ticket, blocker in blockers.items():
                db.execute("UPDATE tasks SET body=json_set(body, '$.blocker', ?) WHERE id=?",
                           (blocker, ticket))
            stored = db.execute('SELECT id, body FROM tasks ORDER BY id').fetchall()
        self.start()
        summary = self.call('b', 'summary', select_project=False)
        self.assertEqual(self.call('b', 'events'), events)
        with contextlib.closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute('SELECT id, body FROM tasks ORDER BY id').fetchall(), stored)
        for counts in (summary['totals'], summary['projects'][0]['counts']):
            self.assertEqual((counts['working'], counts['blocked']), (2, 0))

    def test_checkpoint_blocker_omission_null_and_blank(self):
        ticket = self.task('Wait for equipment', [])['id']
        self.call('a', 'claim', ticket)
        for clear in (None, '', ' \t\n'):
            with self.subTest(clear=clear):
                self.call('a', 'checkpoint', ticket, '--summary', 'Waiting', '--blocker', 'Need probe')
                kept = self.call('a', 'checkpoint', ticket, '--summary', 'Still waiting')
                self.assertEqual(kept['blocker'], 'Need probe')
                # Submit raw JSON so CLI-side cleanup cannot hide a server regression.
                body = {'expected_revision': kept['revision'], 'summary': 'Probe ready', 'blocker': clear}
                request = urllib.request.Request(
                    f'{self.url}/v1/tasks/{ticket}/checkpoint', data=json.dumps(body).encode(), headers={
                        'Authorization': 'Bearer ' + self.tokens['a'], 'X-Agent-Session': self.ids['a'],
                        'Content-Type': 'application/json', 'Idempotency-Key': str(uuid.uuid4())})
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                with opener.open(request, timeout=5) as response:
                    self.assertIsNone(json.load(response)['blocker'])
                self.assertIsNone(self.call('b', 'task', 'show', ticket)['blocker'])

    def test_correct_claim_and_handoff_only_the_board(self):
        holder = self.call('a', 'task', 'create', '--title', 'License',
                           '--paths', '["src/license","docs"]', '--resources', 'board:lab')['id']
        self.call('a', 'claim', holder)
        waiting = self.task('Battery firmware', ['src'])['id']
        self.call('b', 'claim', waiting, error='path_conflict')
        owned = self.call('b', 'claim', waiting, '--paths', 'src/battery')
        self.assertEqual(owned['paths'], ['src/battery'])
        self.call('b', 'checkpoint', holder, '--summary', 'Foreign edit',
                  '--resources', '[]', error='forbidden')
        self.call('a', 'checkpoint', holder, '--summary', 'Release board and expand files',
                  '--paths', 'src', '--resources', '[]', error='path_conflict')
        self.call('b', 'checkpoint', waiting, '--summary', 'Request board',
                  '--resources', 'board:lab', error='resource_conflict')
        held = self.call('a', 'task', 'show', holder)
        self.assertEqual((held['revision'], held['summary'], held['resources']), (2, '', ['board:lab']))
        released = self.call('a', 'checkpoint', holder, '--progress', 'Board available',
                             '--resources', '[]')
        self.assertEqual((released['paths'], released['resources']), (['docs', 'src/license'], []))
        self.assertEqual(released['owner_session_id'], self.ids['a'])
        self.call('b', 'checkpoint', waiting, '--summary', 'Testing', '--resources', 'board:lab')
        conflict = self.call('b', 'checkpoint', waiting, '--summary', 'Request files',
                             '--paths', 'docs/readme', error='path_conflict')
        self.assertEqual(conflict['error']['details']['task_id'], holder)

    def test_cancel_open_ticket_keeps_history_and_summary_counts(self):
        ticket = self.task('Superseded', ['src'])['id']
        request = ('cancel', ticket, '--reason', 'Duplicate', '--expected-revision', '1',
                   '--idempotency-key', 'cancel-once')
        cancelled = self.call('b', *request)
        self.assertEqual(cancelled, self.call('b', *request))
        self.assertEqual((cancelled['status'], cancelled['revision'], cancelled['owner_session_id'],
                          cancelled['summary']), ('cancelled', 2, None, 'Duplicate'))
        self.call('a', 'claim', ticket, error='invalid_state')
        self.call('a', 'cancel', ticket, '--reason', 'Again', error='invalid_state')
        events = self.call('a', 'events', '--task', ticket)['items']
        self.assertEqual([e['kind'] for e in events], ['task.created', 'task.cancelled'])
        self.assertEqual((events[-1]['actor_session_id'], events[-1]['data']['reason']),
                         (self.ids['b'], 'Duplicate'))
        self.assertEqual(self.call('a', 'status', '--status', 'cancelled')['items'], [cancelled])
        active = self.task('Active', ['src'])['id']
        self.call('a', 'claim', active)
        self.call('b', 'cancel', active, '--reason', 'Race', '--expected-revision', '1',
                  error='revision_conflict')
        self.call('a', 'cancel', active, '--reason', 'Working', error='invalid_state')
        summary = self.invoke('b', 'summary', readable=True, select_project=False)
        self.assertEqual(summary.returncode, 0, self.safe(summary.stderr))
        for item in ('All projects (1)', self.project['name'], self.project['id'], 'done=0',
                     'cancelled=1', 'working=1', self.ids['a'], active):
            self.assertIn(item, summary.stdout)

    def test_worktree_resolution_named_resources_and_quiet_watchers(self):
        repo = self.root / 'repo'
        subprocess.run(['git', 'init', '-q', str(repo)], check=True)
        subprocess.run(['git', '-C', str(repo), '-c', 'user.name=QA',
                        '-c', 'user.email=qa@example.invalid', 'commit', '-q',
                        '--allow-empty', '-m', 'init'], check=True)
        worktree = repo / '.claude' / 'worktrees' / 'watching'
        worktree.parent.mkdir(parents=True)
        subprocess.run(['git', '-C', str(repo), 'worktree', 'add', '-q',
                        '-b', 'watching', str(worktree)], check=True)
        self.call('a', 'project', 'map', '--path', str(repo))
        nested = worktree / 'nested'
        nested.mkdir()
        context = self.invoke('b', 'context', cwd=nested, select_project=False)
        self.assertEqual(context.returncode, 0, self.safe(context.stdout + context.stderr))
        self.assertEqual(json.loads(context.stdout)['project']['id'], self.project['id'])

        ticket = self.call('a', 'task', 'create', '--title', 'IQ8 deployment',
                           '--resources', 'board:imx95', '--stale-after-seconds', '7200')
        owned = self.call('a', 'claim', ticket['id'])
        self.assertEqual(owned['paths'], [])
        waiting = self.call('b', 'task', 'create', '--title', 'Same board', '--resources', 'board:imx95')
        conflict = self.call('b', 'claim', waiting['id'], error='resource_conflict')
        self.assertEqual(conflict['error']['details']['task_id'], ticket['id'])
        self.stop()
        with contextlib.closing(sqlite3.connect(self.db)) as db, db:
            db.execute("UPDATE tasks SET body=json_set(body,'$.owner_last_seen_at',?) WHERE id=?",
                       (time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(time.time() - 3600)), ticket['id']))
        self.start()
        status = self.call('b', 'status', '--task', ticket['id'])
        self.assertFalse(status['stale'])
        self.assertEqual(status['stale_after_seconds'], 7200)
        self.assertEqual(status['resources'], ['board:imx95'])
        self.call('b', 'takeover', ticket['id'], '--reason', 'Continue', error='not_stale')
        text = self.invoke('b', 'status', readable=True)
        self.assertIn('board:imx95', text.stdout)
        self.assertIn('stale_after_seconds=7200', text.stdout)
        self.call('a', 'checkpoint', ticket['id'], '--summary', 'Still watching', '--stale-after-seconds', '10800')
        self.call('a', 'complete', ticket['id'], '--summary', 'Deploy complete')
        self.assertEqual(self.call('b', 'claim', waiting['id'])['status'], 'working')

    def test_new_chats_register_with_one_machine_config_without_server_or_credential_changes(self):
        original_config = self.clients['a'].read_bytes()
        original_server_config = self.config.read_bytes()
        pid = self.process.pid
        env = dict(os.environ)
        env.pop('AGENT_WORK_SESSION_ID', None)

        def chat(*arguments):
            result = subprocess.run([sys.executable, str(CLI), '--config', str(self.clients['a']),
                                     '--json', '--project', self.project['id'], *arguments],
                                    cwd=self.root, env=env, capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 0, self.safe(result.stdout + result.stderr))
            self.assertNotIn(self.tokens['a'], result.stdout + result.stderr)
            return json.loads(result.stdout)

        first = chat('session', 'register', '--provider', 'claude', '--native-chat-id', 'new-chat-one')
        second = chat('session', 'register', '--provider', 'deepseek', '--native-chat-id', 'new-chat-two')
        self.assertNotEqual(first['id'], second['id'])
        self.assertEqual(chat('session', 'register', '--provider', 'claude', '--native-chat-id', 'new-chat-one'), first)
        context = chat('--session-id', second['id'], 'context')
        self.assertEqual(context['session']['id'], second['id'])
        self.assertEqual(first['machine'], second['machine'])
        self.assertEqual(self.clients['a'].read_bytes(), original_config)
        self.assertEqual(self.config.read_bytes(), original_server_config)
        self.assertEqual(self.process.pid, pid)
        self.assertIsNone(self.process.poll())

    def test_another_agent_sees_owner_progress_conflicts_release_completion_and_restart(self):
        for name in ('checkout-a', 'checkout-b'):
            checkout = self.root / name
            checkout.mkdir()
            self.call('a', 'project', 'map', '--path', str(checkout))
            self.assertEqual(self.call('a', 'project', 'resolve', '--path', str(checkout))['id'], self.project['id'])
        task = self.task('Parser work', ['src/parser'])
        overlap = self.task('Overlapping work', ['src/parser/a.rs'])
        separate = self.task('Separate work', ['docs'])
        owned = self.call('a', 'claim', task['id'], '--workspace', 'optional note')
        self.assertEqual(owned['status'], 'working')
        progress = self.call('a', 'checkpoint', task['id'], '--summary', 'Investigating parser',
                             '--blocker', 'Waiting for an answer')
        context = self.call('b', 'context')
        visible = next(t for t in context['tasks'] if t['id'] == task['id'])
        self.assertEqual(visible, progress)
        owner = next(s for s in context['sessions'] if s['id'] == visible['owner_session_id'])
        self.assertEqual(owner['native_chat_id'], 'local-simulation:a')
        self.assertEqual(owner['provider'], 'codex')
        self.call('b', 'claim', overlap['id'], error='path_conflict')
        self.call('b', 'claim', separate['id'])
        self.call('b', 'checkpoint', task['id'], '--summary', 'Not my task', error='forbidden')
        for command in ('context', 'status'):
            text = self.invoke('b', command, readable=True)
            self.assertEqual(text.returncode, 0, self.safe(text.stderr))
            for expected in ('Parser work', 'Investigating parser', 'Waiting for an answer', 'src/parser', 'codex', 'qa-local', 'local-simulation:a'):
                self.assertIn(expected, text.stdout)
        before = self.call('b', 'context')
        events = self.call('b', 'events', '--limit', '500')
        self.stop()
        self.start()
        self.assertEqual(self.call('b', 'context'), before)
        self.assertEqual(self.call('b', 'events', '--limit', '500'), events)
        opened = self.call('a', 'release', task['id'], '--reason', 'Other agent can continue')
        self.assertEqual(opened['status'], 'open')
        self.assertIsNone(opened['owner_session_id'])
        self.call('b', 'claim', overlap['id'])
        done = self.call('b', 'complete', overlap['id'], '--summary', 'Finished work')
        self.assertEqual(done['status'], 'done')
        self.assertEqual(done['owner_session_id'], self.ids['b'])
        done_items = self.call('a', 'status', '--status', 'done')['items']
        self.assertEqual([t['id'] for t in done_items], [overlap['id']])
        history = self.call('a', 'events', '--task', task['id'])
        self.assertEqual([e['kind'] for e in history['items']],
                         ['task.created', 'task.claimed', 'task.checkpointed', 'task.released'])
        self.assertEqual(self.call('a', 'events', '--after', str(self.call('a', 'events')['next_after']))['items'], [])

    def test_stale_work_stays_owned_until_explicit_takeover_then_old_owner_is_fenced(self):
        task = self.task('Interrupted work', ['src'])
        self.call('a', 'claim', task['id'])
        self.call('b', 'takeover', task['id'], '--reason', 'Fresh owner', error='not_stale')
        self.stop()
        with contextlib.closing(sqlite3.connect(self.db)) as db:
            with db:
                data = json.loads(db.execute('SELECT body FROM tasks WHERE id=?', (task['id'],)).fetchone()[0])
                data['owner_last_seen_at'] = '2000-01-01T00:00:00Z'
                db.execute('UPDATE tasks SET body=? WHERE id=?', (json.dumps(data), task['id']))
        self.start()
        stale = self.call('b', 'status', '--task', task['id'])
        self.assertTrue(stale['stale'])
        self.assertEqual(stale['status'], 'working')
        conflict = self.task('Still held', ['src/file'])
        self.call('b', 'claim', conflict['id'], error='path_conflict')
        taken = self.call('b', 'takeover', task['id'], '--reason', 'Inspected old work; continuing')
        self.assertEqual(taken['owner_session_id'], self.ids['b'])
        self.assertFalse(taken['stale'])
        self.call('a', 'checkpoint', task['id'], '--summary', 'Superseded owner', error='forbidden')
        self.call('a', 'claim', conflict['id'], error='path_conflict')
        event = self.call('a', 'events', '--task', task['id'])['items'][-1]
        self.assertEqual(event['kind'], 'task.taken_over')
        self.assertEqual(event['data']['previous_owner_session_id'], self.ids['a'])
        files_before = {str(p): p.read_bytes() for p in (self.root / 'clients').rglob('*') if p.is_file()}
        self.stop()
        self.call('a', 'context', error='service_unavailable')
        self.call('b', 'checkpoint', task['id'], '--expected-revision', str(taken['revision']),
                  '--summary', 'Unavailable', error='service_unavailable')
        self.assertEqual({str(p): p.read_bytes() for p in (self.root / 'clients').rglob('*') if p.is_file()}, files_before)


class RemovedCommands(unittest.TestCase):
    def test_removed_command_families_have_no_help_or_usage_surface(self):
        # --help reaches the parser without reading credentials or a live server.
        # It also distinguishes a removed command from an accepted command with
        # missing action fields, which could otherwise fail for the wrong reason.
        for command in ('plan', 'approve', 'renew', 'review', 'integrate', 'recover',
                        'run', 'dependencies', 'block', 'handoff', 'ready'):
            with self.subTest(command=command):
                result = subprocess.run([sys.executable, str(CLI), '--json', command, '--help'],
                                        capture_output=True, text=True, timeout=5)
                self.assertNotEqual(result.returncode, 0, f'Removed command {command} still exists')
                self.assertEqual(json.loads(result.stdout)['error']['code'], 'invalid_request')


if __name__ == '__main__':
    unittest.main()
