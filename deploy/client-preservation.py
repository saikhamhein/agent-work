#!/usr/bin/env python3
"""Detach existing client bytes before editing/pulling their checkout; never install a release."""
import argparse
import fcntl
import hashlib
import json
import itertools
import os
from pathlib import Path
import shutil
import stat
import sys
import tempfile

MAX_BYTES = 16 * 1024 * 1024
MAX_ENTRIES = 1024
WRAPPER = "#!/usr/bin/env python3\nfrom agent_work import main\n\nif __name__ == '__main__':\n    raise SystemExit(main())\n"
# Reviewed release components and exact candidates covered by package/preservation tests.
# Unknown code is not inferred safe from imports; additions require independent review.
KNOWN_CODE = {
    # Active-context candidate; independent review recorded with its artifact hashes.
    'b0d5a5b75e9681db18919ba59c9c521529a53f952304d24441ed38947a2e72bb',
    '1806a6ba5c0c83b8c4cee298801e83ffe5c6b2df9ca0547e3d0fad35ab230aad',
    '457038d3656f66326ea80d14c254dc2b0ed695c9df7118aa71e77823d12faebb',
    '5618431e0863cffd815af7fd4ba7c2e837d7c6d0e0d02b63deab68648b8fa7c3',
    'dfad0793190b5d0d857995703374a807beb0d1efeeb3331bb4b19b1dfc15e2af',
}



def under(path, root):
    return path == root or root in path.parents


def paths(home):
    return [
        (home / '.local/share/agent-work/client-bundles', 'tree'),
        (home / '.local/share/agent-work/skill/agent-work', 'tree'),
        (home / '.agents/skills/agent-work', 'tree'),
        (home / '.claude/skills/agent-work', 'tree'),
        (home / '.local/bin/agent-work', 'code'),
        (home / '.local/bin/agent-work-update', 'code'),
    ]


def state_root(home):
    return home / '.local/share/agent-work/client-preservation'


def present(path):
    return path.exists() or path.is_symlink()


def ordinary_parents(path):
    for parent in [path, *path.parents]:
        if parent.is_symlink() or (parent.exists() and not parent.is_dir()):
            raise ValueError('Changed or linked parent directory; detach/inspect it before preservation: ' + str(parent))


def resolve(path):
    try:
        return path.resolve(strict=True)
    except (OSError, RuntimeError):
        raise ValueError('Dangling or cyclic installed artifact; inspect before source changes: ' + str(path)) from None


def bounded_bytes(path, limit=MAX_BYTES):
    with path.open('rb') as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            raise ValueError('Installed file exceeds preservation bounds or is not ordinary')
        data = handle.read(limit + 1)
    if len(data) > limit:
        raise ValueError('Installed file exceeds preservation bounds')
    return data


def children(path):
    entries = list(itertools.islice(path.iterdir(), MAX_ENTRIES + 1))
    if len(entries) > MAX_ENTRIES:
        raise ValueError('Installed tree exceeds preservation bounds')
    return sorted(entries)


def tree_files(path):
    """Bounded effective view, following links for detection/verification, never executing files."""
    result, total = {}, 0
    def walk(item, name, ancestry):
        nonlocal total
        actual = resolve(item)
        if len(ancestry) > 64:
            raise ValueError('Installed tree exceeds preservation depth bounds')
        if actual in ancestry:
            raise ValueError('Cyclic installed tree')
        mode = actual.stat().st_mode
        if stat.S_ISDIR(mode):
            result[name] = ('directory', stat.S_IMODE(mode))
            for child in children(item):
                walk(child, name + '/' + child.name if name else child.name, ancestry | {actual})
        elif stat.S_ISREG(mode):
            if actual.stat().st_size > MAX_BYTES:
                raise ValueError('Installed artifact exceeds preservation bounds')
            data = bounded_bytes(actual)
            total += len(data)
            result[name] = ('file', stat.S_IMODE(mode), data)
        else:
            raise ValueError('Only ordinary installed files/directories can be preserved')
        if total > MAX_BYTES or len(result) > MAX_ENTRIES:
            raise ValueError('Installed tree exceeds preservation bounds')
    walk(path, '', set())
    return result


def raw_state(path):
    """Relocation-independent identity for recovery; do not follow nested links."""
    if not present(path):
        return None
    result, total = {}, 0
    def walk(item, name):
        nonlocal total
        if name.count('/') > 64:
            raise ValueError('Installed tree exceeds preservation depth bounds')
        mode = item.lstat().st_mode
        if stat.S_ISLNK(mode):
            result[name] = ['link', str(item.readlink())]
        elif stat.S_ISDIR(mode):
            result[name] = ['directory', stat.S_IMODE(mode)]
            for child in children(item):
                walk(child, name + '/' + child.name if name else child.name)
        elif stat.S_ISREG(mode):
            if item.stat().st_size > MAX_BYTES:
                raise ValueError('Installed artifact exceeds preservation bounds')
            data = bounded_bytes(item); total += len(data)
            result[name] = ['file', stat.S_IMODE(mode), hashlib.sha256(data).hexdigest()]
        else:
            raise ValueError('Unsafe installed artifact')
        if total > MAX_BYTES or len(result) > MAX_ENTRIES:
            raise ValueError('Installed tree exceeds preservation bounds')
    walk(path, '')
    return hashlib.sha256(json.dumps(result, sort_keys=True).encode()).hexdigest()


def validate_python(path, source):
    data = bounded_bytes(resolve(path))
    if len(data) > MAX_BYTES:
        raise ValueError('Installed launcher exceeds preservation bounds')
    if data == WRAPPER.encode():
        companion = resolve(path).parent / 'agent_work.py'
        if resolve(companion) == resolve(path):
            raise ValueError('Cyclic installed wrapper')
        validate_python(companion, source)
        return companion
    if hashlib.sha256(data).hexdigest() not in KNOWN_CODE:
        raise ValueError('Unknown installed launcher; securely preserve its dependencies manually before source changes: ' + str(path))
    return None


def source_linked(path, source):
    if under(resolve(path), source):
        return True
    if resolve(path).is_dir():
        # Validate bounds/cycles first, then examine every effective payload path.
        view = tree_files(path)
        return any(under(resolve(path / name), source) for name in view if name)
    return False


def inspection(home, source):
    home, source = home.absolute(), source.resolve(strict=True)
    credential = home / '.config/agent-work/client.json'
    if present(credential) and under(resolve(credential), source):
        raise ValueError('Client credentials are checkout-linked; securely detach them without changing bytes/permissions before source changes')
    entries = []
    for path, kind in paths(home):
        if not present(path):
            continue
        companion = validate_python(path, source) if kind == 'code' else None
        linked = source_linked(path, source) or (companion is not None and source_linked(companion, source))
        if linked:
            entries.append((path, kind, companion))
    return entries


def assert_detached(home, source):
    home, source = Path(home).absolute(), Path(source).resolve(strict=True)
    root = state_root(home)
    if under(root.resolve(), source) or under(source, root.resolve()):
        raise ValueError('Preservation storage and edited checkout must not overlap')
    if present(root / 'pending.json'):
        raise ValueError('Client preservation was interrupted; rerun client-preservation.py before changing source')
    linked = inspection(home, source)
    if linked:
        raise ValueError('Installed clients still depend on this checkout; run client-preservation.py --source PATH before editing or pulling: ' + ', '.join(str(p) for p, _, _ in linked))


def atomic_json(path, value):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        temporary = Path(out.name)
        try:
            out.write(json.dumps(value, sort_keys=True).encode()); out.flush(); os.fsync(out.fileno())
            temporary.chmod(0o600); os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def atomic_link(path, target):
    temporary = path.with_name('.preserve-' + os.urandom(8).hex())
    try:
        temporary.symlink_to(target); os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def copy_tree(source, destination, checkout):
    """Keep internal relative links (bundle current/previous), materialize external links."""
    anchor = resolve(source)
    view = tree_files(source)
    def copy(item, target, relative):
        actual = resolve(item)
        if item.is_symlink() and relative:
            raw = item.readlink()
            lexical = Path(os.path.normpath(str(item.parent / raw))) if not raw.is_absolute() else raw
            if under(lexical, source):
                target.symlink_to(os.path.relpath(lexical, item.parent))
                return
            if raw.is_absolute() and under(raw, anchor):
                target.symlink_to(os.path.relpath(destination / raw.relative_to(anchor), target.parent))
                return
            # Files such as a linked SKILL.md may be the source dependency being detached.
            if not under(actual, anchor) and not under(actual, source):
                # Only the explicitly supplied checkout is accepted as an external source.
                if not under(actual, checkout):
                    raise ValueError('Installed tree link escapes its tree and checkout')
        if actual.is_dir():
            mode = stat.S_IMODE(actual.stat().st_mode)
            target.mkdir(mode=0o700)
            for child in children(item):
                copy(child, target / child.name, relative + '/' + child.name)
            target.chmod(mode)
        else:
            target.write_bytes(bounded_bytes(actual)); target.chmod(stat.S_IMODE(actual.stat().st_mode))
    copy(source, destination, '')
    if tree_files(destination) != view:
        raise ValueError('Preservation copy differs from installed bytes or permissions')


def allowed_targets(home):
    return {str(p.relative_to(home)) for p, _ in paths(home)}


def recover(home, root):
    journal = root / 'pending.json'
    if not present(journal):
        return
    ordinary_parents(root)
    if journal.is_symlink() or journal.stat().st_size > 65536:
        raise ValueError('Invalid preservation journal')
    value = json.loads(bounded_bytes(journal, 65536))
    if (not isinstance(value, dict) or set(value) != {'directory', 'entries'} or
            not isinstance(value['directory'], str) or not value['directory'].startswith('snapshot-') or
            Path(value['directory']).name != value['directory'] or not isinstance(value['entries'], list)):
        raise ValueError('Invalid preservation journal')
    snapshot = root / value['directory']; ordinary_parents(snapshot)
    ordinary_parents(snapshot / 'originals')
    ordinary_parents(snapshot / 'copies')
    allowed = allowed_targets(home)
    if len(value['entries']) > len(allowed) or len({e.get('path') for e in value['entries'] if isinstance(e, dict)}) != len(value['entries']):
        raise ValueError('Duplicate or excessive preservation journal entries')
    for index, entry in enumerate(value['entries']):
        if not isinstance(entry, dict) or set(entry) != {'path', 'before', 'target'} or entry['path'] not in allowed:
            raise ValueError('Invalid preservation journal entry')
        path = home / entry['path']; ordinary_parents(path.parent)
        target = snapshot / 'copies' / str(index) / ('entry' if entry['target'] == 'entry' else 'tree')
        if entry['target'] not in ('entry', 'tree'):
            raise ValueError('Invalid preservation target')
        backup = snapshot / 'originals' / str(index)
        if present(backup):
            if raw_state(backup) != entry['before']:
                raise ValueError('Preservation backup changed; inspect before recovery')
            if present(path) and (not path.is_symlink() or path.readlink() != target):
                raise ValueError('Preservation destination changed; inspect before recovery')
        elif raw_state(path) != entry['before']:
            raise ValueError('Preservation destination changed; inspect before recovery')
    # All destinations were validated before the first restoration.
    for index, entry in reversed(list(enumerate(value['entries']))):
        path = home / entry['path']; backup = snapshot / 'originals' / str(index)
        if present(backup):
            if present(path): path.unlink()
            os.replace(backup, path)
    journal.unlink()


def preserve(home, source, check_only=False):
    home, source = Path(home).absolute(), Path(source).resolve(strict=True)
    root = state_root(home)
    if under(root.resolve(), source) or under(source, root.resolve()):
        raise ValueError('Preservation storage and edited checkout must not overlap')
    if check_only:
        assert_detached(home, source)
        return {'detached': True, 'changed': []}
    ordinary_parents(root)
    # No-op does not create state or lock files.
    if not present(root / 'pending.json') and not inspection(home, source):
        return {'detached': True, 'changed': []}
    root.mkdir(parents=True, exist_ok=True, mode=0o700); root.chmod(0o700)
    descriptor = os.open(root / 'preserve.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, 'w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        recover(home, root)
        affected = inspection(home, source)
        selected = []
        for path, kind, companion in affected:
            if path == home / '.local/share/agent-work/client-bundles':
                raise ValueError('Managed bundles are checkout-linked; securely materialize this container before source changes; do not replace it with a symlink')
            ordinary_parents(path.parent)
            selected.append((path, kind, companion))
        if not selected:
            return {'detached': True, 'changed': []}
        snapshot = Path(tempfile.mkdtemp(prefix='snapshot-', dir=root))
        (snapshot / 'copies').mkdir(); (snapshot / 'originals').mkdir()
        entries, effective = [], []
        try:
            for index, (path, kind, companion) in enumerate(selected):
                copy = snapshot / 'copies' / str(index); copy.mkdir()
                before = raw_state(path)
                if kind == 'tree':
                    copy_tree(path, copy / 'tree', source)
                    effective.append(tree_files(copy / 'tree'))
                    target = 'tree'
                else:
                    actual = resolve(path)
                    data = bounded_bytes(actual); mode = stat.S_IMODE(actual.stat().st_mode)
                    companion_data = bounded_bytes(companion) if companion is not None else None
                    companion_mode = stat.S_IMODE(companion.stat().st_mode) if companion is not None else None
                    (copy / 'entry').write_bytes(data); (copy / 'entry').chmod(mode)
                    if companion is not None:
                        (copy / 'agent_work.py').write_bytes(companion_data)
                        (copy / 'agent_work.py').chmod(companion_mode)
                    effective.append((data, mode, companion_data, companion_mode))
                    target = 'entry'
                if raw_state(path) != before:
                    raise ValueError('Installed artifact changed while preserving')
                entries.append({'path': str(path.relative_to(home)), 'before': before, 'target': target})
            for index, (path, kind, companion) in enumerate(selected):
                current = tree_files(path) if kind == 'tree' else (bounded_bytes(resolve(path)), stat.S_IMODE(resolve(path).stat().st_mode), bounded_bytes(companion) if companion is not None else None, stat.S_IMODE(companion.stat().st_mode) if companion is not None else None)
                if raw_state(path) != entries[index]['before'] or current != effective[index]:
                    raise ValueError('Installed bytes changed during preservation')
            atomic_json(root / 'pending.json', {'directory': snapshot.name, 'entries': entries})
            for index, entry in enumerate(entries):
                path = home / entry['path']; ordinary_parents(path.parent)
                if raw_state(path) != entry['before']:
                    raise ValueError('Installed entrypoint changed before preservation')
                os.replace(path, snapshot / 'originals' / str(index))
                atomic_link(path, snapshot / 'copies' / str(index) / entry['target'])
            assert_detached_without_journal(home, source)
            (root / 'pending.json').unlink()
            return {'detached': True, 'changed': [entry['path'] for entry in entries], 'snapshot': str(snapshot)}
        except BaseException:
            if present(root / 'pending.json'):
                recover(home, root)
            else:
                shutil.rmtree(snapshot)
            raise


def assert_detached_without_journal(home, source):
    if inspection(home, source):
        raise ValueError('Preservation left a checkout dependency')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True, help='Checkout to preserve before any edit/pull')
    parser.add_argument('--check-only', action='store_true', help='Refuse linked clients without writing files')
    args = parser.parse_args()
    print(json.dumps(preserve(Path.home(), args.source, args.check_only), sort_keys=True))


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, RuntimeError):
        print('Client preservation refused; inspect installed links/dependencies and any pending journal before changing the checkout.', file=sys.stderr)
        raise SystemExit(1) from None
