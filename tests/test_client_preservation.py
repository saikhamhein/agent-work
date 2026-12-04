"""Preserve actual existing client bytes; all paths and crashes are private fixtures."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('preservation', ROOT / 'deploy/client-preservation.py')
P = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(P)


class ClientPreservation(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory(prefix='agent-work-preserve-')
        self.addCleanup(work.cleanup)
        self.work = Path(work.name)
        self.home = self.work / 'home'; self.home.mkdir()
        self.source = self.work / 'checkout'; self.source.mkdir()
        (self.source / 'client').mkdir()
        self.component = self.source / 'client/agent_work.py'
        shutil.copyfile(ROOT / 'client/agent_work.py', self.component)
        self.component.chmod(0o755)
        self.wrapper = self.source / 'client/agent-work'
        self.wrapper.write_text(P.WRAPPER); self.wrapper.chmod(0o755)
        self.skill = self.source / 'skill/agent-work'; self.skill.mkdir(parents=True)
        (self.skill / 'SKILL.md').write_text('original skill\n')
        (self.skill / 'assets').mkdir(); (self.skill / 'assets/data.txt').write_text('original resource\n')
        self.executable = self.home / '.local/bin/agent-work'; self.executable.parent.mkdir(parents=True)
        self.root = P.state_root(self.home)

    def link(self, path, target):
        path.parent.mkdir(parents=True, exist_ok=True); path.symlink_to(target)
        return path

    def help(self):
        result = subprocess.run([str(self.executable), '--help'], capture_output=True, text=True,
                                env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'}, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def test_known_code_matches_reviewed_payloads(self):
        for path in (ROOT / 'client/agent_work.py', ROOT / 'deploy/client-update.py', ROOT / 'tests/fixtures/client_update_v1.py'):
            self.assertIn(hashlib.sha256(path.read_bytes()).hexdigest(), P.KNOWN_CODE)

    def test_noop_and_check_only_write_nothing(self):
        before = sorted(str(p.relative_to(self.home)) for p in self.home.rglob('*'))
        self.assertTrue(P.preserve(self.home, self.source, check_only=True)['detached'])
        self.assertEqual(P.preserve(self.home, self.source)['changed'], [])
        self.assertEqual(sorted(str(p.relative_to(self.home)) for p in self.home.rglob('*')), before)

    def test_standalone_client_survives_checkout_edit_and_removal(self):
        self.link(self.executable, self.component)
        expected, mode, help_text = self.component.read_bytes(), self.component.stat().st_mode & 0o777, self.help()
        with self.assertRaisesRegex(ValueError, 'still depend'):
            P.assert_detached(self.home, self.source)
        with self.assertRaises(ValueError): P.preserve(self.home, self.source, check_only=True)
        self.assertFalse(self.root.exists())
        P.preserve(self.home, self.source)
        self.component.write_text('raise RuntimeError("new unaccepted code")')
        self.assertEqual(self.executable.read_bytes(), expected)
        self.assertEqual(self.executable.stat().st_mode & 0o777, mode)
        self.assertEqual(self.help(), help_text)
        P.assert_detached(self.home, self.source)
        shutil.rmtree(self.source)
        self.assertEqual(self.help(), help_text)

    def test_wrapper_keeps_adjacent_module_after_source_removal(self):
        self.link(self.executable, self.wrapper)
        expected = self.help()
        P.preserve(self.home, self.source)
        self.assertEqual(self.executable.read_bytes(), P.WRAPPER.encode())
        self.assertEqual((self.executable.resolve().parent / 'agent_work.py').read_bytes(), self.component.read_bytes())
        shutil.rmtree(self.source)
        self.assertEqual(self.help(), expected)

    def test_regular_wrapper_with_checkout_linked_companion(self):
        self.executable.write_text(P.WRAPPER); self.executable.chmod(0o755)
        self.link(self.executable.parent / 'agent_work.py', self.component)
        P.preserve(self.home, self.source)
        self.component.write_text('raise RuntimeError("unaccepted")')
        self.assertIn('context', self.help())

    def test_two_independent_skill_links_preserve_all_resources_and_modes(self):
        a = self.link(self.home / '.agents/skills/agent-work', self.skill)
        b = self.link(self.home / '.claude/skills/agent-work', self.skill)
        (self.skill / 'assets/data.txt').chmod(0o640)
        result = P.preserve(self.home, self.source)
        self.assertEqual(len(result['changed']), 2)
        shutil.rmtree(self.skill)
        for path in (a, b):
            self.assertEqual((path / 'SKILL.md').read_text(), 'original skill\n')
            self.assertEqual((path / 'assets/data.txt').read_text(), 'original resource\n')
            self.assertEqual((path / 'assets/data.txt').stat().st_mode & 0o777, 0o640)
        P.assert_detached(self.home, self.source)

    def test_nested_skill_file_and_shared_discovery_aliases(self):
        shared = self.home / '.local/share/agent-work/skill/agent-work'; shared.mkdir(parents=True)
        self.link(shared / 'SKILL.md', self.skill / 'SKILL.md')
        a = self.link(self.home / '.agents/skills/agent-work', shared)
        b = self.link(self.home / '.claude/skills/agent-work', shared)
        P.preserve(self.home, self.source)
        (self.skill / 'SKILL.md').write_text('new instructions')
        for path in (shared, a, b):self.assertEqual((path / 'SKILL.md').read_text(), 'original skill\n')

    def test_internal_relative_skill_links_remain_working(self):
        (self.skill / 'assets/current').symlink_to('data.txt')
        installed = self.link(self.home / '.agents/skills/agent-work', self.skill)
        P.preserve(self.home, self.source)
        self.assertEqual((installed / 'assets/current').readlink(), Path('data.txt'))
        shutil.rmtree(self.skill)
        self.assertEqual((installed / 'assets/current').read_text(), 'original resource\n')

    def test_unknown_dynamic_wrappers_refused_without_inference(self):
        snippets = [
            'import runpy\nfrom pathlib import Path\nrunpy.run_path(str(Path(__file__).resolve().parents[2] / "checkout" / "agent.py"))\n',
            'import importlib.util\n', '#!/bin/sh\npython "$HOME/checkout/agent.py"\n',
            'from pathlib import Path\nexec((Path.home()/"checkout/agent.py").read_text())\n',
        ]
        for code in snippets:
            self.executable.write_text(code)
            with self.assertRaisesRegex(ValueError, 'Unknown installed launcher'):
                P.assert_detached(self.home, self.source)
            with self.assertRaises(ValueError):P.preserve(self.home, self.source)
            self.assertEqual(self.executable.read_text(), code)
            self.assertFalse(self.root.exists())

    def test_changed_ancestor_and_linked_managed_bundle_refused(self):
        self.executable.parent.rmdir()
        (self.source / 'bin').mkdir(); shutil.copyfile(self.component, self.source / 'bin/agent-work')
        self.executable.parent.symlink_to(self.source / 'bin')
        with self.assertRaisesRegex(ValueError, 'parent directory'):
            P.preserve(self.home, self.source)
        self.assertTrue(self.executable.parent.is_symlink())
        self.executable.parent.unlink(); self.executable.parent.mkdir()
        bundle = self.home / '.local/share/agent-work/client-bundles'
        self.link(bundle, self.source / 'client')
        with self.assertRaisesRegex(ValueError, 'Managed bundles'):
            P.preserve(self.home, self.source)
        self.assertTrue(bundle.is_symlink())

    def test_checkout_linked_credentials_are_not_copied_or_rewritten(self):
        credential = self.source / 'secret.json'; credential.write_text('private sentinel'); credential.chmod(0o600)
        destination = self.link(self.home / '.config/agent-work/client.json', credential)
        with self.assertRaisesRegex(ValueError, 'credentials'):
            P.preserve(self.home, self.source)
        self.assertEqual(destination.readlink(), credential)
        self.assertEqual(credential.stat().st_mode & 0o777, 0o600)
        self.assertFalse(self.root.exists())

    def test_snapshot_inside_source_is_refused(self):
        with self.assertRaisesRegex(ValueError, 'must not overlap'):
            P.preserve(self.home, self.home)
        self.assertFalse(self.root.exists())

    def test_skill_escape_cycle_and_bounds_refused_before_entrypoint_changes(self):
        destination = self.link(self.home / '.agents/skills/agent-work', self.skill)
        outside = self.work / 'unrelated'; outside.write_text('private')
        link = self.skill / 'escape';link.symlink_to(outside)
        with self.assertRaisesRegex(ValueError, 'escapes'):
            P.preserve(self.home, self.source)
        self.assertEqual(destination.readlink(), self.skill)
        link.unlink();link.symlink_to(self.skill)
        with self.assertRaisesRegex(ValueError, 'Cyclic'):
            P.preserve(self.home, self.source)
        link.unlink()
        with patch.object(P, 'MAX_ENTRIES', 2), self.assertRaisesRegex(ValueError, 'bounds'):
            P.preserve(self.home, self.source)
        self.assertEqual(destination.readlink(), self.skill)

    def test_failure_rolls_back_all_changed_entrypoints(self):
        self.link(self.executable, self.component)
        skill = self.link(self.home / '.agents/skills/agent-work', self.skill)
        real = P.atomic_link;calls = []
        def fail_second(path, target):
            calls.append(path)
            if len(calls) == 2:raise RuntimeError('injected write failure')
            return real(path, target)
        with patch.object(P, 'atomic_link', side_effect=fail_second), self.assertRaises(RuntimeError):
            P.preserve(self.home, self.source)
        self.assertEqual(self.executable.readlink(), self.component)
        self.assertEqual(skill.readlink(), self.skill)
        self.assertFalse((self.root / 'pending.json').exists())

    def crash(self):
        self.link(self.executable, self.component)
        script = '''import importlib.util,os,sys\nfrom pathlib import Path\ns=importlib.util.spec_from_file_location("p",sys.argv[1]);p=importlib.util.module_from_spec(s);s.loader.exec_module(p)\nreal=p.atomic_link\ndef crash(path,target):\n real(path,target)\n os._exit(77)\np.atomic_link=crash\np.preserve(Path(sys.argv[2]),Path(sys.argv[3]))\n'''
        result = subprocess.run([sys.executable, '-c', script, str(ROOT / 'deploy/client-preservation.py'),str(self.home),str(self.source)],capture_output=True,text=True,timeout=10)
        self.assertEqual(result.returncode,77,result.stderr)
        self.assertTrue((self.root / 'pending.json').exists())

    def test_real_interruption_is_recoverable_and_check_only_never_recovers(self):
        self.crash();before=(self.root / 'pending.json').read_bytes()
        with self.assertRaisesRegex(ValueError, 'interrupted'):
            P.preserve(self.home,self.source,check_only=True)
        self.assertEqual((self.root / 'pending.json').read_bytes(),before)
        P.preserve(self.home,self.source)
        self.assertFalse((self.root / 'pending.json').exists())
        P.assert_detached(self.home,self.source)
        self.component.write_text('unaccepted')
        self.assertIn('context',self.help())

    def test_recovery_refuses_intervening_parent_change_before_any_write(self):
        self.crash();journal=self.root/'pending.json';before=journal.read_bytes()
        moved=self.work/'moved-bin';self.executable.parent.rename(moved);self.executable.parent.symlink_to(moved)
        foreign=moved/'agent-work';inode=foreign.lstat().st_ino
        with self.assertRaisesRegex(ValueError,'parent directory'):
            P.preserve(self.home,self.source)
        self.assertEqual(foreign.lstat().st_ino,inode)
        self.assertEqual(journal.read_bytes(),before)

    def test_source_change_during_copy_does_not_switch_entrypoint(self):
        installed=self.link(self.home/'.agents/skills/agent-work',self.skill)
        real=P.copy_tree
        def change(source,destination,checkout):
            real(source,destination,checkout)
            (self.skill/'SKILL.md').write_text('changed concurrently')
        with patch.object(P,'copy_tree',side_effect=change),self.assertRaisesRegex(ValueError,'changed'):
            P.preserve(self.home,self.source)
        self.assertEqual(installed.readlink(),self.skill)
        self.assertFalse((self.root/'pending.json').exists())


if __name__ == '__main__':unittest.main()
