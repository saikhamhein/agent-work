"""Real CLI/service feedback and explicit migration acceptance tests.

Set AGENT_WORK_SERVER to the freshly built binary being evaluated. Fixtures are
private temporary state. schema2.sql is verbatim src/schema.sql at a3d80de.
"""
import contextlib
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import unittest
import urllib.error
import urllib.request
import uuid

import test_board_cli as board

ROOT, SERVER = board.ROOT, board.SERVER


class FeedbackCLI(unittest.TestCase):
    # Reuse service lifecycle helpers without rerunning inherited board tests.
    setUpClass = classmethod(board.BoardCLI.setUpClass.__func__)
    setUp = board.BoardCLI.setUp
    safe = board.BoardCLI.safe
    server_command = board.BoardCLI.server_command
    start = board.BoardCLI.start
    stop = board.BoardCLI.stop
    invoke = board.BoardCLI.invoke
    call = board.BoardCLI.call

    def api(self, route, body=None, key=None):
        headers = {'Authorization': 'Bearer ' + self.tokens['a'],
                   'X-Agent-Session': self.ids['a']}
        if body is not None:
            headers.update({'Content-Type': 'application/json',
                            'Idempotency-Key': key or str(uuid.uuid4())})
        request = urllib.request.Request(self.url + '/v1/' + route,
                                        data=None if body is None else json.dumps(body).encode(), headers=headers)
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(request, timeout=5) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as response:
            with response:
                return response.code, json.load(response)

    def test_feedback_endpoint_available_on_fresh_database(self):
        status, result = self.api('feedback', {'title': 'Visible service-wide', 'description': 'Small repro'})
        self.assertEqual(status, 201, result)
        self.assertEqual(result['category'], 'improvement')
        status, page = self.api('feedback')
        self.assertEqual(status, 200, page)
        self.assertEqual(page['items'], [result])

    def test_search_first_candidates_file_input_and_distinct_override(self):
        first = self.call('a', 'feedback', 'create', '--title', 'HTTP timeout',
                          '--description', 'Build local: first reproducible case',
                          '--search-query', 'timeout', select_project=False)
        self.call('b', 'feedback', 'comment', first['id'], '--text', 'needle only in comment', select_project=False)
        self.call('b', 'feedback', 'update', first['id'], '--status', 'implemented',
                  '--reason', 'Validation: regression passes locally', '--implementation-ref', 'local:sha', select_project=False)
        candidates = self.call('b', 'feedback', 'search', 'NEEDLE', select_project=False)
        self.assertEqual([i['id'] for i in candidates['items']], [first['id']])
        for body in (None, {'title': 'Different title', 'description': 'Same later evidence'}):
            args = ['feedback', 'create', '--search-query', 'needle']
            if body is None:
                args += ['--title', 'Different title', '--description', 'Same later evidence']
            rejected = self.invoke('b', *args, body=body, select_project=False)
            self.assertNotEqual(rejected.returncode, 0)
            output = rejected.stdout + rejected.stderr
            self.assertIn(first['id'], output)
            self.assertIn('implemented', output)
        self.assertEqual(len(self.api('feedback')[1]['items']), 1)
        missing = self.invoke('b', 'feedback', 'create', body={'title': 'Bypass', 'description': 'No search'}, select_project=False)
        self.assertNotEqual(missing.returncode, 0)
        distinct = self.call('b', 'feedback', 'create', '--search-query', 'needle',
                             '--distinct-reason', 'Different reproducible transport layer failure',
                             body={'title': 'Independent fault', 'description': 'Build local: minimal separate repro', 'category': 'bug'}, select_project=False)
        self.assertIn('Different reproducible transport layer failure', distinct['description'])
        self.assertIsNone(distinct['source_project_id'])
        self.assertEqual(len(self.api('feedback')[1]['items']), 2)
        shown = self.call('a', 'feedback', 'show', distinct['id'], select_project=False)
        self.assertEqual(shown, distinct)

    def test_cli_retry_canonical_guidance_and_unmapped_workflow(self):
        first = self.call('a', 'feedback', 'create', '--title', 'Canonical', '--description', 'Repro', '--search-query', 'canonical', select_project=False)
        second = self.call('b', 'feedback', 'create', '--title', 'Separate report', '--description', 'Independent observation', '--search-query', 'no matches', select_project=False)
        args = ('feedback', 'comment', second['id'], '--text', 'Retained evidence', '--idempotency-key', 'comment-replay')
        comment = self.call('a', *args, select_project=False)
        self.assertEqual(self.call('a', *args, select_project=False), comment)
        vote = self.call('a', 'feedback', 'vote', second['id'], select_project=False)
        self.assertEqual(self.call('a', 'feedback', 'vote', second['id'], select_project=False), vote)
        self.call('b', 'feedback', 'update', second['id'], '--status', 'duplicate', '--duplicate-of', first['id'], '--reason', 'Same minimal reproduction', select_project=False)
        rejected = self.invoke('b', 'feedback', 'vote', second['id'], select_project=False)
        self.assertNotEqual(rejected.returncode, 0)
        self.assertIn(first['id'], rejected.stdout + rejected.stderr)
        self.assertEqual(self.call('b', 'feedback', 'comments', second['id'], select_project=False)['items'], [comment])
        history = self.call('b', 'feedback', 'events', second['id'], '--limit', '2', select_project=False)
        self.assertEqual(len(history['items']), 2)
        after = self.call('b', 'feedback', 'events', second['id'], '--after', str(history['next_after']), select_project=False)
        self.assertEqual([e['kind'] for e in history['items'] + after['items']], ['feedback.created', 'feedback.commented', 'feedback.voted', 'feedback.updated'])
        self.stop()
        self.start()
        self.assertEqual(self.call('a', *args, select_project=False), comment)


class ExplicitMigration(unittest.TestCase):
    setUpClass = classmethod(board.BoardCLI.setUpClass.__func__)

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='feedback-migration-qa-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.database = self.root / 'legacy.sqlite'
        self.config = self.root / 'server.toml'
        self.config.write_text('listen = "127.0.0.1:0"\ndatabase = ' + json.dumps(str(self.database)) +
                               '\n[[tokens]]\nname = "qa"\nmachine = "qa"\nsha256 = "' + hashlib.sha256(b'local-only-test').hexdigest() + '"\n')
        self.config.chmod(0o600)
        with contextlib.closing(sqlite3.connect(self.database)) as db, db:
            db.executescript((ROOT / 'tests/fixtures/schema2.sql').read_text())
            db.execute('INSERT INTO sessions VALUES (?,?)', ('s', '{"id":"s","machine":"qa"}'))
            db.execute('INSERT INTO projects VALUES (?,?)', ('p', '{"id":"p","name":"Preserve"}'))
            db.execute('INSERT INTO tasks VALUES (?,?,?)', ('t', 'p', '{"id":"t","project_id":"p","status":"done"}'))
            db.execute('INSERT INTO mappings VALUES (?,?,?,?)', ('qa', '/old/checkout', 'p', 's'))
            db.execute('INSERT INTO events(project_id,task_id,actor_session_id,kind,data,created_at) VALUES (?,?,?,?,?,?)',
                       ('p', 't', 's', 'task.created', '{"original":true}', '2026-01-01T00:00:00Z'))
            db.execute('INSERT INTO idempotency VALUES (?,?,?,?,?,?,?)',
                       ('s', 'old-key', 'POST', '/v1/projects/p/tasks', '{"title":"Original"}', 201, '{"original_snapshot":true}'))

    def run_server(self, *args):
        return subprocess.run([str(SERVER), *args], capture_output=True, text=True, timeout=10)

    def rows(self):
        with contextlib.closing(sqlite3.connect(self.database)) as db:
            return {table: db.execute('SELECT * FROM ' + table + ' ORDER BY rowid').fetchall()
                    for table in ('sessions', 'projects', 'tasks', 'mappings', 'events', 'idempotency')}

    def test_explicit_migration_preserves_all_legacy_rows_and_retry_snapshots(self):
        before = self.rows()
        binary_before = self.database.read_bytes()
        refused = self.run_server('check', '--config', str(self.config))
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn('migrat', refused.stderr.lower())
        self.assertEqual(self.database.read_bytes(), binary_before)
        migrated = self.run_server('migrate', '--database', str(self.database))
        self.assertEqual(migrated.returncode, 0, migrated.stdout + migrated.stderr)
        self.assertEqual(self.rows(), before)
        with contextlib.closing(sqlite3.connect(self.database)) as db:
            self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0], 3)
            for table in ('feedback', 'feedback_comments', 'feedback_votes'):
                self.assertEqual(db.execute('SELECT COUNT(*) FROM ' + table).fetchone()[0], 0)
            self.assertEqual(db.execute('PRAGMA foreign_key_check').fetchall(), [])
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute('DELETE FROM events')
        self.assertEqual(self.run_server('check', '--config', str(self.config)).returncode, 0)
        again = self.run_server('migrate', '--database', str(self.database))
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertIn('3', again.stdout)
        self.assertEqual(self.rows(), before)

    def test_failed_and_missing_migrations_leave_no_partial_state(self):
        missing = self.root / 'absent.sqlite'
        self.assertNotEqual(self.run_server('migrate', '--database', str(missing)).returncode, 0)
        self.assertFalse(missing.exists())
        # A late DDL name collision must roll back preceding feedback table/index DDL.
        with contextlib.closing(sqlite3.connect(self.database)) as db, db:
            db.execute('CREATE TABLE feedback_votes(conflict TEXT)')
        before = self.database.read_bytes()
        self.assertNotEqual(self.run_server('migrate', '--database', str(self.database)).returncode, 0)
        self.assertEqual(self.database.read_bytes(), before)
        with contextlib.closing(sqlite3.connect(self.database)) as db, db:
            self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0], 2)
            self.assertEqual(db.execute("SELECT name FROM sqlite_master WHERE name='feedback'").fetchall(), [])
            db.execute('PRAGMA user_version=99')
        before = self.database.read_bytes()
        self.assertNotEqual(self.run_server('migrate', '--database', str(self.database)).returncode, 0)
        self.assertEqual(self.database.read_bytes(), before)


if __name__ == '__main__':
    unittest.main()
