"""One-time, explicit user enrollment in release-only client updates."""
import base64
import contextlib
import importlib.util
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import tempfile

SPEC = importlib.util.spec_from_file_location('client_updater', Path(__file__).with_name('client-update.py'))
UPDATER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(UPDATER)


def scheduler_files(home, platform, config=None):
    executable = home / '.local/bin/agent-work-update'
    command = [sys.executable, str(executable)]
    if config:
        command += ['--config', str(config.resolve())]
    search_path = os.environ.get('PATH', '/usr/local/bin:/usr/bin:/bin')
    if any(any(ord(c) < 32 for c in value) for value in [*command, search_path]):
        raise ValueError('Scheduler paths must not contain control characters')
    if platform == 'linux':
        def quote(value, command=False):
            if command:
                value = value.replace('$', '$$')
            return '"' + value.replace('\\', '\\\\').replace('"', '\\"').replace('%', '%%') + '"'
        directory = home / '.config/systemd/user'
        return {
            directory / 'agent-work-client-update.service': (
                '[Unit]\nDescription=Check published Agent Work client releases\n\n[Service]\nType=oneshot\n'
                + 'Environment=' + quote('PATH=' + search_path) + '\n'
                + 'ExecStart=' + ' '.join(quote(value, command=True) for value in command) + '\n').encode(),
            directory / 'agent-work-client-update.timer': (
                '[Unit]\nDescription=Daily Agent Work client release check\n\n[Timer]\nOnCalendar=daily\n'
                'Persistent=true\nRandomizedDelaySec=1h\n\n[Install]\nWantedBy=timers.target\n').encode()}
    if platform == 'darwin':
        return {home / 'Library/LaunchAgents/com.agent-work.client-update.plist': plistlib.dumps({
            'Label': 'com.agent-work.client-update', 'ProgramArguments': command,
            'EnvironmentVariables': {'PATH': search_path}, 'StartInterval': 86400,
            'ProcessType': 'Background'})}
    raise ValueError('Auto-update enrollment requires Linux or macOS')


def enable_scheduler(home, platform):
    commands = ([['systemctl', '--user', 'daemon-reload'],
                 ['systemctl', '--user', 'enable', '--now', 'agent-work-client-update.timer']]
                if platform == 'linux' else
                [['launchctl', 'bootstrap', 'gui/' + str(os.getuid()),
                  str(home / 'Library/LaunchAgents/com.agent-work.client-update.plist')]])
    for command in commands:
        result = subprocess.run(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
        if result.returncode:
            raise ValueError('Client files enrolled, but scheduler activation failed; enable it using docs/client-updates.md')


def snapshot(path):
    if path.is_symlink():
        return ['link', str(path.readlink())]
    if path.exists():
        if not path.is_file():
            raise ValueError('Enrollment destination is not an ordinary file')
        return ['file', base64.b64encode(path.read_bytes()).decode(), path.stat().st_mode & 0o777]
    return None


def restore(path, value):
    if value is None:
        path.unlink(missing_ok=True)
    elif value[0] == 'link':
        UPDATER.atomic_link(path, value[1])
    else:
        UPDATER.atomic_write(path, base64.b64decode(value[1], validate=True), value[2])


def recovery(home, root, journal, allowed):
    """Restore a recognized interrupted first enrollment; refuse intervening edits."""
    if journal.is_symlink() or not journal.is_file() or journal.stat().st_size > 16 * 1024 * 1024:
        raise ValueError('Invalid enrollment recovery journal')
    value = UPDATER.unique_json(journal.read_bytes())
    if (not isinstance(value, dict) or set(value) != {'format', 'nonce', 'entries'} or value['format'] != 1
            or not isinstance(value['nonce'], str) or len(value['nonce']) != 32
            or set(value['entries']) != {str(p.relative_to(home)) for p in allowed}):
        raise ValueError('Unrecognized enrollment recovery journal')
    if root.is_symlink():
        raise ValueError('Refusing changed enrollment bundle directory')
    if root.exists() and any(root.iterdir()):
        marker = root / '.enrollment-id'
        if marker.is_symlink() or not marker.is_file() or marker.read_text() != value['nonce']:
            raise ValueError('Refusing unrecognized interrupted enrollment directory')
    for name, entry in value['entries'].items():
        if not isinstance(entry, dict) or set(entry) != {'before', 'after'}:
            raise ValueError('Invalid enrollment recovery entry')
        if snapshot(home / name) not in (entry['before'], entry['after']):
            raise ValueError('Interrupted enrollment destination was changed; inspect it before recovery: ' + name)
    # All entries checked before restoring any; journal remains until restoration is complete.
    for name, entry in value['entries'].items():
        restore(home / name, entry['before'])
    if root.exists():
        shutil.rmtree(root)
    journal.unlink()


def enroll(home, source, update=False, check_only=False, platform=None, config=None):
    platform = platform or sys.platform
    home = home.resolve()
    root = home / '.local/share/agent-work/client-bundles'
    executable = home / '.local/bin/agent-work'
    skill = home / '.local/share/agent-work/skill/agent-work/SKILL.md'
    updater = home / '.local/bin/agent-work-update'
    links = [home / name / 'skills/agent-work' for name in ('.agents', '.claude')]
    schedule = scheduler_files(home, platform, config)
    contents = {'agent_work.py': (source / 'client/agent_work.py').read_bytes(),
                'SKILL.md': (source / 'skill/agent-work/SKILL.md').read_bytes()}
    updater_bytes = Path(__file__).with_name('client-update.py').read_bytes()
    targets = {executable: root / 'current/agent_work.py', skill: root / 'current/SKILL.md'}
    journal = root.parent / '.client-enrollment.json'
    allowed = [*targets, updater, *links, *schedule]
    if journal.exists() or journal.is_symlink():
        if check_only:
            raise ValueError('Interrupted enrollment detected; rerun enrollment without --check-only to recover')
        with UPDATER.locked(root.parent):
            with UPDATER.locked(root) if root.is_dir() and not root.is_symlink() else contextlib.nullcontext():
                recovery(home, root, journal, allowed)
    enrolled = (root / 'current').is_symlink()
    # Preflight every destination before creating files. Foreign/dangling links refuse.
    for path in [*targets, updater, *links, *schedule, root]:
        for parent in path.parents:
            if (parent.exists() or parent.is_symlink()) and not parent.is_dir():
                raise ValueError('Installation parent is not a directory: ' + str(parent))
        if not (path.exists() or path.is_symlink()):
            continue
        if path == root:
            if path.is_symlink() or not path.is_dir() or not enrolled:
                raise ValueError('Refusing an unrecognized client bundle directory')
        elif path in links:
            if not path.is_symlink() or path.resolve() != skill.parent.resolve():
                raise ValueError('Refusing to replace existing skill: ' + str(path))
        elif path in targets:
            if enrolled:
                if not path.is_symlink() or path.readlink() != targets[path]:
                    raise ValueError('Refusing a non-managed installed file: ' + str(path))
            elif path.is_symlink() or not path.is_file() or not update:
                raise ValueError('Existing direct installation requires --update; foreign links are refused')
        elif path.is_symlink() or not path.is_file() or (
                path.read_bytes() != (updater_bytes if path == updater else schedule[path]) and not (update and enrolled)):
            raise ValueError('Refusing to replace existing updater or scheduler file: ' + str(path))
    if enrolled:
        UPDATER.selected(root)
        # Re-enrollment refreshes the updater/schedule but never downgrades the selected bundle.
    elif any(p.exists() for p in targets) and not all(p.exists() for p in targets):
        raise ValueError('Incomplete direct installation; restore both CLI and skill before enrollment')
    if check_only:
        return executable, skill.parent
    root.parent.mkdir(parents=True, exist_ok=True)
    # The parent lock exists before the root, closing the first-directory interruption gap.
    with UPDATER.locked(root.parent):
        if journal.exists():
            raise ValueError('Another enrollment needs recovery; rerun enrollment')
        if enrolled != (root / 'current').is_symlink() or (not enrolled and root.exists()):
            raise ValueError('Installation changed during preflight; rerun enrollment')
        if not enrolled:
            intended = {path: ['link', str(target)] for path, target in targets.items()}
            intended.update({link: ['link', str(skill.parent)] for link in links})
            intended.update({path: ['file', base64.b64encode(data).decode(), 0o755 if path == updater else 0o644]
                             for path, data in {updater: updater_bytes, **schedule}.items()})
            nonce = os.urandom(16).hex()
            transaction = {'format': 1, 'nonce': nonce, 'entries': {
                str(path.relative_to(home)): {'before': snapshot(path), 'after': intended[path]} for path in allowed}}
            UPDATER.atomic_write(journal, UPDATER.json_bytes(transaction))
            staging = Path(tempfile.mkdtemp(prefix='.enrollment-root-', dir=root.parent))
            try:
                UPDATER.atomic_write(staging / '.enrollment-id', nonce.encode())
                staging.rename(root)
            finally:
                shutil.rmtree(staging, ignore_errors=True)
        else:
            root.mkdir(exist_ok=True)
        return enroll_locked(home, root, executable, skill, updater, links, schedule,
                             contents, updater_bytes, targets, enrolled, journal)


def enroll_locked(home, root, executable, skill, updater, links, schedule,
                  contents, updater_bytes, targets, enrolled, journal):
    with UPDATER.locked(root):
        (root / 'versions').mkdir(exist_ok=True)
        originals = {}
        for path in [*targets, updater, *links, *schedule, root / 'current', root / 'previous']:
            if path.is_symlink():
                originals[path] = ('link', path.readlink())
            elif path.exists():
                originals[path] = ('file', path.read_bytes(), path.stat().st_mode & 0o777)
            else:
                originals[path] = None
        def local_bundle(files):
            version = 'local-' + UPDATER.sha(b''.join(files[name] for name in UPDATER.FILES))
            directory = root / 'versions' / version
            if not directory.exists():
                with tempfile.TemporaryDirectory(prefix='.enroll-', dir=root) as scratch:
                    candidate = Path(scratch) / version
                    candidate.mkdir()
                    for name, data in files.items():
                        (candidate / name).write_bytes(data)
                        (candidate / name).chmod(0o755 if name == 'agent_work.py' else 0o644)
                    (candidate / 'manifest.json').write_bytes(UPDATER.json_bytes(UPDATER.manifest(version, files)))
                    UPDATER.validate_directory(candidate)
                    UPDATER.smoke(candidate)
                    candidate.rename(directory)
            UPDATER.validate_directory(directory)
            return Path('versions') / version
        try:
            if not enrolled:
                candidate = local_bundle(contents)
                old = local_bundle({'agent_work.py': executable.read_bytes(), 'SKILL.md': skill.read_bytes()}) if executable.exists() else candidate
                # Point current at old bytes while replacing the two entry points, then switch once.
                UPDATER.atomic_link(root / 'current', old)
                for path, target in targets.items():
                    path.parent.mkdir(parents=True, exist_ok=True)
                    UPDATER.atomic_link(path, target)
                if old != candidate:
                    UPDATER.activate(root, candidate)
            for path, data in {updater: updater_bytes, **schedule}.items():
                path.parent.mkdir(parents=True, exist_ok=True)
                with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
                    temporary = Path(handle.name)
                    try:
                        handle.write(data)
                        handle.flush()
                        temporary.chmod(0o755 if path == updater else 0o644)
                        os.replace(temporary, path)
                    finally:
                        temporary.unlink(missing_ok=True)
            for link in links:
                link.parent.mkdir(parents=True, exist_ok=True)
                if not link.is_symlink():
                    link.symlink_to(skill.parent, target_is_directory=True)
        except BaseException:
            for path, original in reversed(list(originals.items())):
                if original:
                    if original[0] == 'link':
                        UPDATER.atomic_link(path, original[1])
                    else:
                        UPDATER.atomic_write(path, original[1], original[2])
                else:
                    path.unlink(missing_ok=True)
            if not enrolled:
                shutil.rmtree(root)
                journal.unlink(missing_ok=True)
            raise
        if not enrolled:
            # Removing journal commits enrollment. A remaining marker is harmless.
            journal.unlink()
            (root / '.enrollment-id').unlink(missing_ok=True)
    return executable, skill.parent
