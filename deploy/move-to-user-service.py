#!/usr/bin/env python3
"""Retire the previous system installation after copying its board to the user.

One-time cleanup only. Run the ordinary-user installer afterwards. This command
does not install a service, change Tailscale, or remove client credentials.
"""
import argparse
import contextlib
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import shutil
import sqlite3
import stat
import sys
import tempfile

from _helpers import fingerprint, run

SOURCE = Path(__file__).resolve().parents[1]
LEGACY_UNIT = '''[Unit]
Description=Agent Work shared ownership board
After=network.target

[Service]
Type=simple
User=agent-work
Group=agent-work
ExecStartPre=/usr/local/bin/agent-work-server check --config /etc/agent-work/server.toml
ExecStart=/usr/local/bin/agent-work-server serve --config /etc/agent-work/server.toml
Restart=on-failure
RestartSec=3
TimeoutStopSec=30
UMask=0077
StateDirectory=agent-work
StateDirectoryMode=0700
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
PrivateDevices=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
RestrictSUIDSGID=yes
RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6
CapabilityBoundingSet=
AmbientCapabilities=
ReadOnlyPaths=/etc/agent-work

[Install]
WantedBy=multi-user.target
'''
LAYOUT = {
    'unit': Path('/etc/systemd/system/agent-work.service'),
    'server': Path('/usr/local/bin/agent-work-server'),
    'cli': Path('/usr/local/bin/agent-work'),
    'library': Path('/usr/local/lib/agent-work'),
    'shared': Path('/usr/local/share/agent-work'),
    'config': Path('/etc/agent-work'),
    'state': Path('/var/lib/agent-work'),
    'backups': Path('/var/backups/agent-work'),
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def checked_tree(directory, allowed, uid):
    """Refuse symlinks, foreign ownership, and content outside the old layout."""
    require(directory.is_dir() and not directory.is_symlink(), f'Expected directory: {directory}')
    for path in [directory, *directory.rglob('*')]:
        relative = path.relative_to(directory).as_posix()
        info = path.lstat()
        require(not stat.S_ISLNK(info.st_mode), f'Refusing symlink: {path}')
        require(info.st_uid == uid, f'Unexpected owner: {path}')
        require(stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode), f'Unexpected file type: {path}')
        require(relative == '.' or relative in allowed, f'Unrecognized content: {path}')


def validate_layout(layout, root_uid, service_uid):
    for key in ('unit', 'server', 'cli'):
        path = layout[key]
        require(path.is_file() and not path.is_symlink(), f'Expected regular file: {path}')
        require(path.stat().st_uid == root_uid, f'Unexpected owner: {path}')
    require(layout['unit'].read_text() == LEGACY_UNIT, 'System service differs from the known installation')
    checked_tree(layout['library'], {'agent_work.py'}, root_uid)
    checked_tree(layout['shared'], {'skill', 'skill/agent-work', 'skill/agent-work/SKILL.md'}, root_uid)
    config = layout['config']
    require(config.is_dir() and not config.is_symlink(), f'Expected directory: {config}')
    config_names = {'server.toml'} | {path.name for path in config.iterdir()
        if re.fullmatch(r'server\.toml\.backup-[0-9]{8}T[0-9]{6}Z-[0-9a-f]{8}', path.name)}
    checked_tree(config, config_names, root_uid)
    for name in config_names:
        require((config / name).is_file(), f'Expected installed config file: {config / name}')
    for path in (layout['library'] / 'agent_work.py', layout['shared'] / 'skill/agent-work/SKILL.md',
                 layout['config'] / 'server.toml'):
        require(path.is_file(), f'Expected installed file: {path}')
    # The installer wrote the report as root; database and sidecars are owned by
    # the service. Check each permitted state file explicitly.
    state = layout['state']
    require(state.is_dir() and not state.is_symlink(), f'Expected directory: {state}')
    require(state.stat().st_uid == service_uid, f'Unexpected owner: {state}')
    allowed = {'work.sqlite', 'work.sqlite-wal', 'work.sqlite-shm', 'work.sqlite-journal', 'deployment.json'}
    for path in state.iterdir():
        require(path.name in allowed and path.is_file() and not path.is_symlink(), f'Unrecognized state content: {path}')
        expected = root_uid if path.name == 'deployment.json' else service_uid
        require(path.stat().st_uid == expected, f'Unexpected owner: {path}')
    require((state / 'work.sqlite').is_file(), 'Previous board database is absent')
    backups = layout['backups']
    if backups.exists() or backups.is_symlink():
        require(backups.is_dir() and not backups.is_symlink(), f'Expected snapshot directory: {backups}')
        require(backups.stat().st_uid == root_uid, f'Unexpected owner: {backups}')
        for path in backups.iterdir():
            require(path.is_file() and not path.is_symlink() and path.stat().st_uid == root_uid,
                    f'Unrecognized snapshot content: {path}')


def private_parents(path, operator):
    """Create only absent parents beneath the selected real home directory."""
    home = Path(operator.pw_dir)
    require(home.is_dir() and not home.is_symlink(), 'Expected an ordinary home directory')
    require(home.stat().st_uid == operator.pw_uid, 'Home directory has an unexpected owner')
    current = home
    for part in path.relative_to(home).parts:
        current = current / part
        if not current.exists() and not current.is_symlink():
            current.mkdir(mode=0o700)
            os.chown(current, operator.pw_uid, operator.pw_gid)
        require(current.is_dir() and not current.is_symlink(), f'Unsafe destination parent: {current}')
        require(current.stat().st_uid == operator.pw_uid, f'Unexpected destination owner: {current}')


def copy_board(source, destination, operator, previous_backups):
    """Create a verified user-owned database and private preservation directory."""
    private_parents(destination.parent, operator)
    require(not destination.exists() and not destination.is_symlink(), f'Destination already exists: {destination}')
    before = fingerprint(source)
    with tempfile.TemporaryDirectory(prefix='.system-service-', dir=destination.parent) as temporary:
        staging = Path(temporary)
        database = staging / 'work.sqlite'
        descriptor = os.open(database, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(descriptor)
        with contextlib.closing(sqlite3.connect(source.as_uri() + '?mode=ro', uri=True)) as src:
            with contextlib.closing(sqlite3.connect(database)) as dst:
                src.backup(dst)
                require(dst.execute('PRAGMA quick_check').fetchall() == [('ok',)], 'Copied database failed quick_check')
        require(fingerprint(database) == before, 'Copied board data differs from source')
        # Preserve older operator snapshots, plus a second copy of the handoff
        # database. No old credential material is put into this directory.
        snapshots = staging / 'backups'
        snapshots.mkdir(mode=0o700)
        shutil.copyfile(database, snapshots / 'system-handoff.sqlite')
        if previous_backups.exists():
            old = snapshots / 'previous-system-snapshots'
            old.mkdir(mode=0o700)
            for path in previous_backups.iterdir():
                copied = old / path.name
                shutil.copyfile(path, copied)
                require(hashlib.sha256(path.read_bytes()).digest() == hashlib.sha256(copied.read_bytes()).digest(),
                        'Preserved snapshot differs from original')
        for path in [snapshots, *snapshots.rglob('*')]:
            path.chmod(0o700 if path.is_dir() else 0o600)
            os.chown(path, operator.pw_uid, operator.pw_gid)
        backup_parent = destination.parent / 'backups'
        private_parents(backup_parent, operator)
        backup_name = 'system-service-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + staging.name.rsplit('-', 1)[-1]
        backup = backup_parent / backup_name
        require(not backup.exists(), 'Snapshot destination already exists')
        os.rename(snapshots, backup)
        published = False
        try:
            os.chown(database, operator.pw_uid, operator.pw_gid)
            # A hard link publishes the complete staged file atomically and
            # refuses a destination created by a simultaneous installer.
            os.link(database, destination)
            published = True
            require(fingerprint(destination) == before, 'Installed user database differs from source')
        except Exception:
            # This destination did not exist before this operation. Leave the
            # checked snapshot intact, and make a failed handoff retry possible.
            if published:
                destination.unlink(missing_ok=True)
            raise
    return backup


def retire(layout, operator, execute=run):
    """Copy first; destructive operations begin only after verification."""
    destination = Path(operator.pw_dir) / '.local/share/agent-work/work.sqlite'
    require(not destination.exists() and not destination.is_symlink(), f'Destination already exists: {destination}')
    execute(['systemctl', 'stop', 'agent-work.service'])
    try:
        require(execute(['systemctl', 'show', 'agent-work.service', '--property=ActiveState', '--value']) == 'inactive',
                'System service did not stop')
        backup = copy_board(layout['state'] / 'work.sqlite', destination, operator, layout['backups'])
    except Exception:
        execute(['systemctl', 'start', 'agent-work.service'])
        raise
    execute(['systemctl', 'disable', 'agent-work.service'])
    for family in ('.agents', '.claude'):
        link = Path(operator.pw_dir) / family / 'skills/agent-work'
        if link.is_symlink() and link.resolve() == layout['shared'] / 'skill/agent-work':
            link.unlink()
    layout['unit'].unlink()
    for key in ('server', 'cli'):
        layout[key].unlink()
    for key in ('library', 'shared', 'config', 'state'):
        shutil.rmtree(layout[key])
    if layout['backups'].exists():
        shutil.rmtree(layout['backups'])
    execute(['systemctl', 'daemon-reload'])
    return {'database': str(destination), 'preserved_snapshots': str(backup),
            'system_service_removed': True, 'tailscale_changed': False,
            'next_step': 'Run deploy/install.py as the ordinary user; replace obsolete credentials after the new service starts.'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--client-user', required=True)
    parser.add_argument('--expected-commit', required=True)
    args = parser.parse_args()
    require(os.geteuid() == 0, 'This one-time system cleanup requires sudo')
    require(re.fullmatch(r'[a-f0-9]{40}', args.expected_commit) is not None, '--expected-commit must be a full lowercase Git SHA')
    operator = pwd.getpwnam(args.client_user)
    require(operator.pw_uid != 0, '--client-user must be an ordinary user')
    require(run(['git', '-c', 'safe.directory=' + str(SOURCE), '-C', SOURCE, 'rev-parse', 'HEAD']) == args.expected_commit,
            'Source commit differs from --expected-commit')
    require(not run(['git', '-c', 'safe.directory=' + str(SOURCE), '-C', SOURCE, 'status', '--porcelain']), 'Source checkout must be clean')
    require(run(['systemctl', 'show', 'agent-work.service', '--property=FragmentPath', '--value']) == str(LAYOUT['unit']),
            'System service is not the known installed unit')
    require(not run(['systemctl', 'show', 'agent-work.service', '--property=DropInPaths', '--value']), 'System service has unrecognized drop-ins')
    require(run(['systemctl', 'is-active', 'agent-work.service']) == 'active', 'Expected the existing system service to be active')
    validate_layout(LAYOUT, 0, pwd.getpwnam('agent-work').pw_uid)
    print(json.dumps(retire(LAYOUT, operator), indent=2))


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, RuntimeError, sqlite3.Error, KeyError) as error:
        print(f'System cleanup stopped: {error}', file=sys.stderr)
        sys.exit(1)
