"""Synthetic consent workflows against the real server; not real-user adoption evidence."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import urllib.request
import unittest

import test_board_cli as board


class ConsentFlow(unittest.TestCase):
    setUpClass = classmethod(board.BoardCLI.setUpClass.__func__)
    setUp = board.BoardCLI.setUp
    safe = board.BoardCLI.safe
    server_command = board.BoardCLI.server_command
    start = board.BoardCLI.start
    stop = board.BoardCLI.stop
    invoke = board.BoardCLI.invoke
    call = board.BoardCLI.call

    def fetch(self, route):
        request = urllib.request.Request(self.url + '/v1/' + route,
            headers={'Authorization': 'Bearer ' + self.tokens['a']})
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(request, timeout=5) as response:
            return json.load(response)

    def updater(self, *args, success=True):
        home = self.root / 'consent-home'
        home.mkdir(exist_ok=True)
        env = dict(os.environ, HOME=str(home), PYTHONDONTWRITEBYTECODE='1')
        env.pop('AGENT_WORK_CONFIG', None)
        result = subprocess.run([sys.executable, str(board.ROOT / 'deploy/client-update.py'),
                                 *args, '--config', str(self.clients['a'])],
                                env=env, capture_output=True, text=True, timeout=20)
        self.assertFalse(any(t in result.stdout + result.stderr for t in self.tokens.values()),
                         'Secret leaked; output suppressed')
        if success:
            self.assertEqual(result.returncode, 0, self.safe(result.stdout + result.stderr))
        else:
            self.assertNotEqual(result.returncode, 0, self.safe(result.stdout))
        return result

    def test_server_package_matches_source_and_offers_do_not_mutate_board(self):
        before = self.call('a', 'events')
        metadata = self.fetch('client-release/offer')
        package = self.fetch('client-release')
        self.assertNotIn('files', metadata)
        self.assertTrue(metadata['approval_required'])
        self.assertEqual(package['release'], metadata['release'])
        expected = {'agent_work.py': 'client/agent_work.py',
                    'client-update.py': 'deploy/client-update.py', 'SKILL.md': 'skill/agent-work/SKILL.md'}
        self.assertEqual(set(package['files']), set(expected))
        canonical = ''
        for name in sorted(expected):
            content = (board.ROOT / expected[name]).read_bytes()
            digest = hashlib.sha256(content).hexdigest()
            self.assertEqual(package['files'][name]['content'].encode(), content)
            self.assertEqual(package['files'][name]['sha256'], digest)
            canonical += name + '\0' + digest + '\n'
        self.assertEqual(package['release'], hashlib.sha256(canonical.encode()).hexdigest())
        self.assertEqual(self.call('a', 'context')['client_update'], metadata)
        readable = self.invoke('a', 'context', readable=True)
        self.assertIn('Update now or Later?', readable.stdout)
        self.assertEqual(self.call('a', 'events'), before)

    def test_metadata_check_and_rejected_approval_leave_installation_absent(self):
        self.updater('check')
        self.updater('--check-only')
        self.updater('enroll', success=False)
        self.updater('enroll', '--approved-release', '0' * 64, success=False)
        home = self.root / 'consent-home'
        self.assertFalse((home / '.local/bin/agent-work').exists())
        self.assertFalse((home / '.local/share/agent-work/client-bundles/current').exists())
        self.assertFalse(list(home.rglob('agent_work.py')))
        self.assertFalse(list(home.rglob('*.timer')))

    def test_accepted_exact_package_activates_and_installed_cli_reports_current(self):
        package = self.fetch('client-release')
        original = self.clients['a'].read_bytes()
        self.updater('enroll', '--approved-release', package['release'])
        home = self.root / 'consent-home'
        current = home / '.local/share/agent-work/client-bundles/current'
        for name, entry in package['files'].items():
            self.assertEqual((current / name).read_bytes(), entry['content'].encode())
        command = [str(home / '.local/bin/agent-work'), '--config', str(self.clients['a']),
                   '--session-id', self.ids['a'], '--project', self.project['id'], '--json', 'context']
        result = subprocess.run(command, env=dict(os.environ, HOME=str(home)),
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, self.safe(result.stdout + result.stderr))
        self.assertFalse(json.loads(result.stdout)['client_update']['available'])
        self.assertEqual(self.clients['a'].read_bytes(), original)
        self.assertEqual(self.clients['a'].stat().st_mode & 0o777, 0o600)
        self.assertFalse(list(home.rglob('*.timer')))
        self.updater('apply', '--approved-release', '0' * 64, success=False)
        self.assertEqual(current.readlink().name, package['release'])

    def test_later_retains_software_and_suppresses_only_same_origin_offer(self):
        release = self.fetch('client-release/offer')['release']
        self.updater('later', '--release', release)
        home = self.root / 'consent-home'
        self.assertFalse((home / '.local/bin/agent-work').exists())
        command = [sys.executable, str(board.CLI), '--config', str(self.clients['a']),
                   '--session-id', self.ids['a'], '--project', self.project['id'], '--json', 'context']
        result = subprocess.run(command, env=dict(os.environ, HOME=str(home)),
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, self.safe(result.stdout + result.stderr))
        notice = json.loads(result.stdout)['client_update']
        self.assertTrue(notice['available'])
        self.assertTrue(notice['deferred'])
        self.stop()
        deferred = home / '.local/share/agent-work/client-bundles/deferred.json'
        before = deferred.read_bytes()
        self.updater('check', success=False)
        self.assertEqual(deferred.read_bytes(), before)


if __name__ == '__main__':
    unittest.main()
