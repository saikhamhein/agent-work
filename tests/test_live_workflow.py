"""Local simulation through the REAL server and CLI, using temporary state only.

Run: python3 -m unittest discover -s tests -p 'test_live_workflow.py' -v
Requires Cargo, Git and Python 3.9+. Builds the current checkout's server once.
AGENT_WORK_SERVER and AGENT_WORK_CLI may select explicit executable paths.
Provider labels below are metadata, not active Codex/Claude/DeepSeek sessions.
"""
import contextlib
import hashlib
import json
import os
from pathlib import Path
import secrets
import signal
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


REPO = Path(__file__).resolve().parents[1]
CLI = Path(os.environ.get('AGENT_WORK_CLI', REPO / 'client/agent-work')).resolve()
SERVER = Path(os.environ.get('AGENT_WORK_SERVER', REPO / 'target/debug/agent-work-server')).resolve()


class LiveWorkflow(unittest.TestCase):
    """Each test provisions an independent server, credentials, DB and Git repos."""

    @classmethod
    def setUpClass(cls):
        if 'AGENT_WORK_SERVER' not in os.environ:
            result = subprocess.run(['cargo', 'build', '--quiet', '--bin', 'agent-work-server'],
                                    cwd=REPO, capture_output=True, text=True, timeout=120)
            if result.returncode:
                raise AssertionError('Server build failed:\n' + result.stderr)
        if not SERVER.is_file() or not CLI.is_file():
            raise AssertionError('Build the server and supply the real CLI before running this suite')

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='agent-work-live-qa-')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.db = self.root / 'work.sqlite'
        self.server_config = self.root / 'server.toml'
        self.server_log = self.root / 'server.log'
        self.process = None
        self.project = None
        self.identities = {}
        self.clients = {}
        self.secrets = []
        # Port 0 chooses a fresh local port. The socket is released just before
        # the real server binds; readiness verifies authenticated service health.
        with socket.socket() as reserved:
            reserved.bind(('127.0.0.1', 0))
            port = reserved.getsockname()[1]
        self.url = f'http://127.0.0.1:{port}'
        config = [f'listen = "127.0.0.1:{port}"', f'database = {json.dumps(str(self.db))}']
        for actor, provider in [('coordinator', 'codex'), ('left', 'claude'),
                                ('right', 'deepseek'), ('reviewer', 'codex')]:
            token = secrets.token_urlsafe(32)
            session_id = str(uuid.uuid4())
            self.secrets.append(token)
            self.identities[actor] = {'id': session_id, 'provider': provider, 'token': token,
                                      'machine': 'qa-local-simulation'}
            home = self.root / 'clients' / actor
            home.mkdir(parents=True, mode=0o700)
            client = home / 'client.json'
            client.write_text(json.dumps({'url': self.url, 'token': token,
                                          'session_id': session_id, 'machine': 'qa-local-simulation'}))
            client.chmod(0o600)
            self.clients[actor] = client
            config += ['[[tokens]]', f'name = "local-qa-{actor}"',
                       f'sha256 = "{hashlib.sha256(token.encode()).hexdigest()}"',
                       f'session_id = "{session_id}"',
                       f'coordinator = {str(actor == "coordinator").lower()}']
        self.server_config.write_text('\n'.join(config) + '\n')
        self.server_config.chmod(0o600)
        self.addCleanup(self.stop_server)
        self.server_command('init', '--database', str(self.db))
        self.server_command('check', '--config', str(self.server_config))
        self.start_server()
        for actor, identity in self.identities.items():
            registered = self.call(actor, 'session', 'register', '--provider', identity['provider'],
                                   '--native-chat-id', f'local-simulation:{actor}')
            self.assertEqual(registered['id'], identity['id'])
            self.assertEqual(registered['provider'], identity['provider'])
        self.project = self.call('coordinator', 'project', 'create', '--name', 'Local QA simulation')
        self.repo = self.root / 'integration-repo'
        self.repo.mkdir()
        self.git(self.repo, 'init', '--quiet', '--initial-branch=main')
        (self.repo / 'README.md').write_text('Temporary local Agent Work QA simulation.\n')
        self.git(self.repo, 'add', 'README.md')
        self.git(self.repo, 'commit', '--quiet', '-m', 'QA simulation base')
        self.base = self.git(self.repo, 'rev-parse', 'HEAD')
        self.workspaces = {}
        for actor in ('left', 'right'):
            path = self.root / f'workspace-{actor}'
            self.git(self.root, 'clone', '--quiet', '--no-hardlinks', str(self.repo), str(path))
            self.git(path, 'switch', '--quiet', '-c', f'qa-{actor}')
            self.workspaces[actor] = path
            mapped = self.call(actor, 'project', 'map', '--path', str(path))
            self.assertEqual(mapped['id'], self.project['id'])
            resolved = self.call(actor, 'project', 'resolve', '--path', str(path))
            self.assertEqual(resolved['id'], self.project['id'])

    def safe(self, text):
        for token in self.secrets:
            text = text.replace(token, '[redacted]')
        return text

    def server_command(self, *args):
        result = subprocess.run([str(SERVER), *args], cwd=self.root,
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, self.safe(result.stdout + result.stderr))

    def start_server(self):
        self.assertIsNone(self.process)
        with self.server_log.open('ab') as log:
            self.process = subprocess.Popen([str(SERVER), 'serve', '--config', str(self.server_config)],
                                            cwd=self.root, stdout=log, stderr=log)
        deadline = time.monotonic() + 10
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                self.fail('Server exited during startup: ' + self.safe(self.server_log.read_text()))
            request = urllib.request.Request(self.url + '/v1/health', headers={
                'Authorization': 'Bearer ' + self.identities['coordinator']['token']})
            try:
                with opener.open(request, timeout=0.2) as response:
                    self.assertEqual(json.load(response), {'status': 'ok', 'api_version': 1})
                    return
            except (urllib.error.URLError, OSError):
                time.sleep(0.025)
        self.fail('Real server did not become healthy: ' + self.safe(self.server_log.read_text()))

    def stop_server(self):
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
                self.fail('Real server did not drain on SIGTERM')
        self.assertEqual(process.returncode, 0, self.safe(self.server_log.read_text()))

    def cli_command(self, actor, args, json_mode=True, body=None):
        command = [sys.executable, str(CLI), '--config', str(self.clients[actor])]
        if json_mode:
            command.append('--json')
        if self.project:
            command += ['--project', self.project['id']]
        command += list(args)
        if body is not None:
            command += ['--file', '-']
        env = dict(os.environ, HOME=str(self.clients[actor].parent),
                   XDG_CONFIG_HOME=str(self.clients[actor].parent / 'config'),
                   PYTHONDONTWRITEBYTECODE='1')
        return command, env

    def invoke(self, actor, *args, body=None, json_mode=True):
        command, env = self.cli_command(actor, args, json_mode, body)
        result = subprocess.run(command, input=None if body is None else json.dumps(body),
                                cwd=self.root, env=env, capture_output=True, text=True, timeout=12)
        self.assertFalse(any(token in result.stdout + result.stderr for token in self.secrets),
                         'CLI leaked a temporary bearer credential; output suppressed')
        return result

    def parse(self, result):
        try:
            return json.loads(result.stdout)
        except ValueError:
            self.fail(f'CLI exit {result.returncode} did not return JSON: '
                      + self.safe(result.stdout + result.stderr))

    def call(self, actor, *args, body=None, error=None):
        result = self.invoke(actor, *args, body=body)
        value = self.parse(result)
        if error:
            self.assertNotEqual(result.returncode, 0, self.safe(str(value)))
            self.assertIn(value['error']['code'], error if isinstance(error, tuple) else (error,))
            self.assertTrue(value['error']['message'])
            self.assertIsInstance(value['error']['details'], dict)
        else:
            self.assertEqual(result.returncode, 0, self.safe(result.stdout + result.stderr))
        return value

    def git(self, cwd, *args):
        env = dict(os.environ, HOME=str(self.root), GIT_CONFIG_NOSYSTEM='1',
                   GIT_AUTHOR_NAME='Local QA simulation', GIT_AUTHOR_EMAIL='qa@example.invalid',
                   GIT_COMMITTER_NAME='Local QA simulation', GIT_COMMITTER_EMAIL='qa@example.invalid')
        result = subprocess.run(['git', *args], cwd=cwd, env=env,
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, self.safe(result.stdout + result.stderr))
        return result.stdout.strip()

    def task_spec(self, key, resource):
        return {'key': key, 'title': f'Local QA {key}', 'purpose': 'Exercise local workflow',
                'acceptance_criteria': ['Recorded local validation evidence'],
                'declared_scope': resource['value'], 'priority': 10, 'resources': [resource]}

    def approve_tasks(self, *specs):
        plan = self.call('left', 'plan', 'propose', body={
            'title': 'Local simulation plan', 'scope': 'Temporary test repositories only',
            'acceptance_criteria': ['Local lifecycle invariants hold'], 'tasks': list(specs)})
        self.assertEqual(plan['status'], 'proposed')
        ready = self.call('left', 'ready')
        self.assertFalse(any(t['plan_id'] == plan['id'] for t in ready['items']))
        self.call('right', 'approve', plan['id'], '--message-ref', 'simulation:not-user-approval',
                  error='forbidden')
        plan = self.call('coordinator', 'approve', plan['id'], '--message-ref',
                         'local-simulation:approval-reference')
        self.assertEqual(plan['status'], 'approved')
        return [self.call('coordinator', 'status', '--task', task_id) for task_id in plan['task_ids']]

    def workspace(self, actor, suffix=None):
        path = self.workspaces[actor] if suffix is None else self.root / suffix
        path.mkdir(exist_ok=True)
        return {'machine': 'qa-local-simulation', 'path': str(path), 'branch': f'qa-{actor}',
                'base_commit': self.base, 'current_commit': self.base}

    def claim_body(self, task, actor, suffix=None):
        return {'expected_revision': task['revision'], 'workspace': self.workspace(actor, suffix)}

    def commit_change(self, actor, relative, contents):
        repo = self.workspaces[actor]
        target = repo / relative
        target.parent.mkdir(exist_ok=True, parents=True)
        target.write_text(contents)
        self.git(repo, 'add', relative)
        self.git(repo, 'commit', '--quiet', '-m', f'QA local change {actor}')
        commit = self.git(repo, 'rev-parse', 'HEAD')
        self.assertEqual(len(commit), 40)
        return commit

    def review(self, actor, working, commit):
        submitted = self.call(actor, 'submit', working['id'], '--lease-id', working['lease']['id'],
                              '--commit', commit, '--evidence', f'local-simulation:checked:{commit}')
        self.assertEqual(submitted['stage'], 'review')
        self.call(actor, 'review', 'claim', working['id'], '--commit', commit, error='forbidden')
        reviewing = self.call('reviewer', 'review', 'claim', working['id'], '--commit', commit)
        reviewed = self.call('reviewer', 'review', 'approve', working['id'],
                             '--lease-id', reviewing['lease']['id'], '--commit', commit,
                             '--summary', 'Local simulated independent session review',
                             '--evidence', f'local-simulation:review:{commit}')
        self.assertEqual(reviewed['review']['commit'], commit)
        self.assertEqual(reviewed['review']['reviewer_session_id'], self.identities['reviewer']['id'])
        self.assertNotEqual(reviewed['review']['reviewer_session_id'], reviewed['owner_session_id'])
        return reviewed

    def integrate(self, task, commit, actor):
        integrating = self.call('coordinator', 'integrate', task['id'], '--commit', commit,
                                '--validation-evidence', f'local-simulation:validation:{commit}',
                                '--authorization-ref', 'local-simulation:merge-authorization')
        self.assertEqual(integrating['stage'], 'integrating')
        self.git(self.repo, 'fetch', '--quiet', str(self.workspaces[actor]), f'qa-{actor}')
        self.assertEqual(self.git(self.repo, 'rev-parse', 'FETCH_HEAD'), commit)
        self.git(self.repo, 'merge', '--quiet', '--no-ff', '--no-edit', 'FETCH_HEAD')
        resulting = self.git(self.repo, 'rev-parse', 'HEAD')
        return integrating, resulting

    def complete(self, integrating, reviewed_commit, resulting):
        done = self.call('coordinator', 'complete', integrating['id'],
                         '--lease-id', integrating['lease']['id'], '--reviewed-commit', reviewed_commit,
                         '--resulting-commit', resulting, '--evidence',
                         f'local-simulation:acceptance:{resulting}')
        self.assertEqual(done['stage'], 'done')
        self.assertEqual(done['completion']['commit'], resulting)
        self.assertIsNone(done['lease'])
        return done

    def test_real_cli_lifecycle_concurrency_review_integration_and_restart(self):
        left, right, conflict = self.approve_tasks(
            self.task_spec('left', {'kind': 'path', 'value': 'src', 'mode': 'directory'}),
            self.task_spec('right', {'kind': 'path', 'value': 'docs', 'mode': 'directory'}),
            self.task_spec('conflict', {'kind': 'path', 'value': 'src/left.txt', 'mode': 'file'}))
        left_body, right_body = self.claim_body(left, 'left'), self.claim_body(right, 'right')
        # Start both real CLI processes before awaiting either, through real TCP.
        processes = []
        for actor, task, body, key in [('left', left, left_body, 'local-left-claim'),
                                      ('right', right, right_body, 'local-right-claim')]:
            command, env = self.cli_command(actor, ('claim', task['id'], '--idempotency-key', key), body=body)
            process = subprocess.Popen(command, cwd=self.root, env=env, stdin=subprocess.PIPE,
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            self.addCleanup(self.kill_child, process)
            process.stdin.write(json.dumps(body))
            process.stdin.close()
            process.stdin = None
            processes.append(process)
        claimed = []
        for process in processes:
            stdout, stderr = process.communicate(timeout=12)
            self.assertEqual(process.returncode, 0, self.safe(stdout + stderr))
            claimed.append(json.loads(stdout))
        left, right = claimed
        self.assertEqual([t['stage'] for t in claimed], ['working', 'working'])
        overlap = self.call('right', 'claim', conflict['id'], body=self.claim_body(conflict, 'right', 'conflict-workspace'), error='resource_conflict')
        self.assertEqual(overlap['error']['details']['task_id'], left['id'])
        self.assertEqual(overlap['error']['details']['owner_session_id'], self.identities['left']['id'])
        self.assertEqual(self.call('coordinator', 'status', '--task', conflict['id']), conflict)
        left_commit = self.commit_change('left', 'src/left.txt', 'left change\n')
        right_commit = self.commit_change('right', 'docs/right.txt', 'right change\n')
        left = self.call('left', 'checkpoint', left['id'], body={
            'lease_id': left['lease']['id'], 'summary': 'Left implementation checkpoint',
            'decisions': ['Keep resource boundary'], 'next_steps': ['Independent review'],
            'evidence': [f'local-simulation:checkpoint:{left_commit}'], 'current_commit': left_commit})
        left = self.call('left', 'handoff', left['id'], body={
            'lease_id': left['lease']['id'], 'summary': 'Durable local handoff',
            'decisions': ['Keep explicit commits'], 'next_steps': ['Review exact commit'],
            'evidence': ['local-simulation:handoff-evidence']})
        right = self.call('right', 'checkpoint', right['id'], body={
            'lease_id': right['lease']['id'], 'summary': 'Right implementation checkpoint',
            'current_commit': right_commit})
        self.call('reviewer', 'comment', left['id'], '--message', 'Local review question recorded')
        before = self.call('coordinator', 'status')
        events_before = self.call('coordinator', 'events', '--limit', '500')
        self.stop_server()
        self.start_server()
        self.assertEqual(self.call('coordinator', 'status'), before)
        self.assertEqual(self.call('coordinator', 'events', '--limit', '500'), events_before)
        replay = self.call('left', 'claim', left['id'], '--idempotency-key', 'local-left-claim', body=left_body)
        self.assertEqual(replay, claimed[0], 'restart retry must return original response')
        self.assertEqual(self.call('coordinator', 'status'), before, 'retry changed current state')
        for command in ('status', 'context'):
            result = self.invoke('coordinator', command, json_mode=False)
            self.assertEqual(result.returncode, 0, self.safe(result.stderr))
            for expected in ('approved', left['id'], self.identities['left']['id'], 'Durable local handoff'):
                self.assertIn(expected, result.stdout)
        context = self.call('left', 'context')
        self.assertIn(left['id'], context['owned_task_ids'])
        self.assertEqual(context['latest_event_id'], events_before['next_after'])
        self.call('left', 'submit', left['id'], '--lease-id', left['lease']['id'],
                  '--commit', right_commit, '--evidence', 'local-simulation:wrong-commit', error='invalid_state')
        left = self.review('left', left, left_commit)
        right = self.review('right', right, right_commit)
        review_text = self.invoke('coordinator', 'context', json_mode=False)
        self.assertEqual(review_text.returncode, 0, self.safe(review_text.stderr))
        self.assertIn('ready_to_merge', review_text.stdout)
        self.assertIn(left_commit, review_text.stdout)
        self.call('right', 'integrate', left['id'], '--commit', left_commit,
                  '--validation-evidence', 'local-simulation:validation',
                  '--authorization-ref', 'local-simulation:authorization', error='forbidden')
        integrating, resulting_left = self.integrate(left, left_commit, 'left')
        self.call('coordinator', 'integrate', right['id'], '--commit', right_commit,
                  '--validation-evidence', 'local-simulation:validation',
                  '--authorization-ref', 'local-simulation:authorization', error='integration_busy')
        left = self.complete(integrating, left_commit, resulting_left)
        integrating, resulting_right = self.integrate(right, right_commit, 'right')
        right = self.complete(integrating, right_commit, resulting_right)
        self.assertEqual((self.repo / 'src/left.txt').read_text(), 'left change\n')
        self.assertEqual((self.repo / 'docs/right.txt').read_text(), 'right change\n')
        self.assertIn(conflict['id'], [t['id'] for t in self.call('right', 'ready')['items']])
        completed_status = self.call('coordinator', 'status')
        self.assertIsNone(completed_status['integration'])
        text = self.invoke('coordinator', 'status', json_mode=False)
        self.assertIn(f'local-simulation:acceptance:{resulting_right}', text.stdout)
        events = self.call('coordinator', 'events', '--limit', '500')
        kinds = {event['kind'] for event in events['items']}
        for kind in ('task.claimed', 'task.checkpoint', 'task.handoff', 'task.comment', 'task.completed'):
            self.assertIn(kind, kinds)
        ids = [event['id'] for event in events['items']]
        self.assertEqual(ids, sorted(set(ids)))
        self.assertEqual(self.call('coordinator', 'events', '--after', str(events['next_after']))['items'], [])
        event_text = self.invoke('coordinator', 'events', '--task', left['id'], json_mode=False)
        self.assertEqual(event_text.returncode, 0, self.safe(event_text.stderr))
        self.assertIn('Local review question recorded', event_text.stdout)
        self.stop_server()
        self.start_server()
        self.assertEqual(self.call('coordinator', 'status'), completed_status)

    def test_expired_owner_recovery_retains_hold_and_fences_old_lease(self):
        owner, competitor = self.approve_tasks(
            self.task_spec('interrupted', {'kind': 'named', 'value': 'hardware:local-simulation-board'}),
            self.task_spec('competitor', {'kind': 'named', 'value': 'hardware:local-simulation-board'}))
        owner = self.call('left', 'claim', owner['id'], body=self.claim_body(owner, 'left'))
        owner = self.call('left', 'handoff', owner['id'], '--lease-id', owner['lease']['id'],
                          '--summary', 'Interrupted local work', '--next-steps', 'Inspect before transfer')
        self.stop_server()
        # Contract-authorized test clock adjustment in a stopped temporary DB.
        with contextlib.closing(sqlite3.connect(self.db)) as db:
            with db:
                changed = db.execute('UPDATE leases SET expires_at=? WHERE id=?',
                                     ('2000-01-01T00:00:00Z', owner['lease']['id'])).rowcount
                self.assertEqual(changed, 1)
                body = json.loads(db.execute('SELECT body FROM tasks WHERE id=?', (owner['id'],)).fetchone()[0])
                body['lease']['expires_at'] = '2000-01-01T00:00:00Z'
                db.execute('UPDATE tasks SET body=? WHERE id=?', (json.dumps(body), owner['id']))
        self.start_server()
        context = self.call('coordinator', 'context')
        self.assertIn(owner['id'], context['recovery_task_ids'])
        expired = self.call('coordinator', 'status', '--task', owner['id'])
        self.assertEqual(expired['stage'], 'working')
        self.assertTrue(expired['recovery_required'])
        self.assertEqual(expired['handoff'], owner['handoff'])
        self.call('right', 'claim', competitor['id'], body=self.claim_body(competitor, 'right'), error='resource_conflict')
        self.call('left', 'renew', owner['id'], '--lease-id', owner['lease']['id'], error=('recovery_required', 'lease_expired'))
        transfer = {'action': 'transfer', 'reason': 'Local simulation inspected interruption',
                    'inspection_evidence': ['local-simulation:inspected-workspace-and-handoff'],
                    'target_session_id': self.identities['right']['id'],
                    'workspace': self.workspace('right')}
        self.call('left', 'recover', owner['id'], body=transfer, error='forbidden')
        transferred = self.call('coordinator', 'recover', owner['id'], body=transfer)
        self.assertEqual(transferred['owner_session_id'], self.identities['right']['id'])
        self.assertNotEqual(transferred['lease']['id'], owner['lease']['id'])
        self.assertFalse(transferred['recovery_required'])
        self.call('left', 'handoff', owner['id'], '--lease-id', owner['lease']['id'],
                  '--summary', 'Stale actor attempt', error=('ownership_conflict', 'forbidden'))
        self.call('right', 'claim', competitor['id'], body=self.claim_body(competitor, 'right', 'competitor-new'), error='resource_conflict')
        renewed = self.call('right', 'renew', owner['id'], '--lease-id', transferred['lease']['id'])
        self.assertEqual(renewed['lease']['id'], transferred['lease']['id'])
        self.assertEqual(renewed['owner_session_id'], self.identities['right']['id'])

    @staticmethod
    def kill_child(process):
        if process.poll() is None:
            # Let the CLI's interrupt handler reap any wrapped process group.
            process.send_signal(signal.SIGINT) if os.name == 'posix' else process.terminate()
            try:
                process.wait(timeout=7)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=3)

    def test_real_outage_is_explicit_and_wrapper_terminates_its_running_child(self):
        task = self.approve_tasks(self.task_spec('wrapper', {'kind': 'path', 'value': 'src', 'mode': 'directory'}))[0]
        task = self.call('left', 'claim', task['id'], body=self.claim_body(task, 'left'))
        # Normal wrapper exit propagates a real child's status with one JSON result.
        result = self.invoke('left', 'run', '--task', task['id'], '--', sys.executable, '-c',
                             'import sys; print("child-output"); sys.exit(7)')
        self.assertEqual(result.returncode, 7)
        self.assertEqual(self.parse(result)['exit_code'], 7)
        self.assertIn('child-output', result.stderr)
        clients_before = {str(p.relative_to(self.root / 'clients')): p.read_bytes()
                          for p in (self.root / 'clients').rglob('*') if p.is_file()}
        marker = self.root / 'child-started'
        stopped = self.root / 'child-stopped'
        finished = self.root / 'child-finished'
        child_code = ('import signal,time; from pathlib import Path; '
                      f'signal.signal(signal.SIGTERM,lambda *_:(Path({str(stopped)!r}).touch(),exit(0))); '
                      f'Path({str(marker)!r}).touch(); time.sleep(30); Path({str(finished)!r}).touch()')
        command, env = self.cli_command('left', ('run', '--task', task['id'], '--interval', '0.2',
                                                 '--', sys.executable, '-c', child_code))
        process = subprocess.Popen(command, cwd=self.root, env=env, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, text=True)
        self.addCleanup(self.kill_child, process)
        deadline = time.monotonic() + 5
        while not marker.exists() and time.monotonic() < deadline and process.poll() is None:
            time.sleep(0.025)
        self.assertTrue(marker.exists(), 'Wrapper child failed to start')
        self.stop_server()
        stdout, stderr = process.communicate(timeout=8)
        self.assertNotEqual(process.returncode, 0, self.safe(stdout + stderr))
        self.assertEqual(json.loads(stdout)['error']['code'], 'service_unavailable')
        self.assertTrue(stopped.exists(), 'Wrapper failed to terminate real child after service outage')
        self.assertFalse(finished.exists())
        # Neither read nor mutation failure writes a fallback operational queue.
        self.assertEqual({str(p.relative_to(self.root / 'clients')): p.read_bytes()
                          for p in (self.root / 'clients').rglob('*') if p.is_file()}, clients_before)
        self.call('left', 'context', error='service_unavailable')
        self.call('left', 'renew', task['id'], '--lease-id', task['lease']['id'],
                  '--expected-revision', str(task['revision']), error='service_unavailable')
        self.assertEqual({str(p.relative_to(self.root / 'clients')): p.read_bytes()
                          for p in (self.root / 'clients').rglob('*') if p.is_file()}, clients_before)
        self.start_server()
        persisted = self.call('coordinator', 'status', '--task', task['id'])
        self.assertEqual(persisted['stage'], 'working')
        self.assertEqual(persisted['owner_session_id'], self.identities['left']['id'])
        self.assertEqual(persisted['lease']['id'], task['lease']['id'])


if __name__ == '__main__':
    unittest.main()
