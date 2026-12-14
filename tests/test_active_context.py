"""Active context against an isolated service with synthetic task history."""
import contextlib
import json
import sqlite3
import unittest
import urllib.request

import test_board_cli as board


class ActiveContext(unittest.TestCase):
    setUpClass = classmethod(board.BoardCLI.setUpClass.__func__)
    setUp = board.BoardCLI.setUp
    safe = board.BoardCLI.safe
    server_command = board.BoardCLI.server_command
    start = board.BoardCLI.start
    stop = board.BoardCLI.stop
    invoke = board.BoardCLI.invoke
    call = board.BoardCLI.call

    def fetch(self, suffix):
        request = urllib.request.Request(self.url + '/v1/projects/' + self.project['id'] + suffix,
            headers={'Authorization': 'Bearer ' + self.tokens['a'], 'X-Agent-Session': self.ids['a']})
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=15) as response:
            return response.read()

    def seed(self, template, other, terminal_count=0, unrelated_count=0, open_count=0):
        # Seed only private fixtures. Production writes always use the API.
        with contextlib.closing(sqlite3.connect(self.db)) as db, db:
            for kind, count, project, status in [('terminal', terminal_count, self.project['id'], 'done'),
                    ('unrelated', unrelated_count, other, 'working'),
                    ('open', open_count, self.project['id'], 'open')]:
                for i in range(count):
                    value = dict(template, id=f'{kind}-{i:06}', project_id=project, status=status,
                                 paths=['shared'], resources=['bench'], description='history payload ' * 50)
                    if status == 'open':
                        value.update(owner_session_id=None, owner_last_seen_at=None)
                    db.execute('INSERT INTO tasks(id,project_id,body) VALUES(?,?,?)',
                               (value['id'], project, json.dumps(value)))

    def test_history_growth_keeps_active_output_complete_and_conflicts_atomic(self):
        opened = self.call('a', 'task', 'create', '--title', 'Open task')
        held = self.call('b', 'task', 'create', '--title', 'Held task', '--paths', 'shared', '--resources', 'bench')
        held = self.call('b', 'claim', held['id'])
        other = self.call('a', 'project', 'create', '--name', 'Unrelated')['id']
        before = json.loads(self.fetch('/context?view=active'))
        self.seed(held, other, terminal_count=1000, unrelated_count=1000)
        after = json.loads(self.fetch('/context?view=active'))
        self.assertEqual(before, after)
        full = json.loads(self.fetch('/context'))
        self.assertEqual(len(full['tasks']), 1002)
        self.assertNotIn('view', full)
        self.assertGreater(len(json.dumps(full)), len(json.dumps(after)) * 100)
        self.assertEqual(self.call('a', 'context', '--active'), after)
        self.assertEqual(self.call('a', 'status', '--active'), after)
        self.assertEqual(len(self.call('a', 'status', '--status', 'done')['items']), 1000)
        self.assertEqual(self.call('a', 'task', 'show', 'terminal-000000')['status'], 'done')
        self.call('a', 'claim', opened['id'], '--paths', 'shared/child', error='path_conflict')
        self.call('a', 'claim', opened['id'], '--resources', 'bench', error='resource_conflict')
        self.assertEqual(self.call('a', 'task', 'show', opened['id'])['revision'], 1)
        self.call('b', 'done', held['id'], '--summary', 'Release holds')
        # The many terminal/unrelated tickets have identical scopes but hold nothing here.
        claimed = self.call('a', 'claim', opened['id'], '--paths', 'shared', '--resources', 'bench')
        self.assertEqual(claimed['status'], 'working')
        self.seed(held, other, open_count=125)
        active = self.call('a', 'context', '--active')
        self.assertEqual(len(active['tasks']), 126)  # No page cap can hide a competing task.
        self.assertEqual({t['status'] for t in active['tasks']}, {'open', 'working'})
