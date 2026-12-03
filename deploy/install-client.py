#!/usr/bin/env python3
"""Install the Agent Work CLI and shared skill for the current user, without sudo.

Requires Python 3.9+ on Linux or macOS. Credentials are configured separately.
"""
import argparse
import importlib.util
import os
from pathlib import Path
import sys
import tempfile

SOURCE = Path(__file__).resolve().parents[1]


def install_client(user_directory, check_only=False, update=False, enable_auto_update=False,
                   platform=None, auto_update_config=None):
    if enable_auto_update:
        spec = importlib.util.spec_from_file_location('client_enrollment', Path(__file__).with_name('client-enrollment.py'))
        enrollment = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(enrollment)
        return enrollment.enroll(user_directory, SOURCE, update, check_only, platform, auto_update_config)
    if (user_directory / '.local/share/agent-work/client-bundles/current').is_symlink():
        raise ValueError('This client uses release bundles; use agent-work-update or --enable-auto-update')
    user_directory = user_directory.resolve()
    shared = user_directory / '.local/share/agent-work/skill/agent-work'
    executable = user_directory / '.local/bin/agent-work'
    files = {
        executable: ((SOURCE / 'client/agent_work.py').read_bytes(), 0o755),
        shared / 'SKILL.md': ((SOURCE / 'skill/agent-work/SKILL.md').read_bytes(), 0o644),
    }
    links = [user_directory / '.agents/skills/agent-work',
             user_directory / '.claude/skills/agent-work']

    # Check the whole destination before writing, including dangling symlinks.
    # Identical installations can be run again; unrelated files stay untouched.
    for path in [*files, *links]:
        for parent in path.parents:
            if (parent.exists() or parent.is_symlink()) and not parent.is_dir():
                raise ValueError(f'Installation parent is not a directory: {parent}')
        if not path.exists() and not path.is_symlink():
            continue
        if path in files:
            if path.is_symlink() or not path.is_file() or (not update and path.read_bytes() != files[path][0]):
                raise ValueError(f'Refusing to replace existing content: {path}')
        elif not path.is_symlink() or path.resolve() != shared.resolve():
            raise ValueError(f'Refusing to replace existing skill: {path}')

    if check_only:
        return executable, shared
    for path, (contents, mode) in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, mode)
            with os.fdopen(descriptor, 'wb') as handle:
                handle.write(contents)
        elif path.read_bytes() != contents:
            with tempfile.NamedTemporaryFile(dir=path.parent, prefix='.agent-work-update-', delete=False) as handle:
                temporary = Path(handle.name)
                try:
                    handle.write(contents)
                    handle.flush()
                    temporary.chmod(mode)
                    os.replace(temporary, path)
                finally:
                    temporary.unlink(missing_ok=True)
        path.chmod(mode)
    for link in links:
        link.parent.mkdir(parents=True, exist_ok=True)
        if not link.is_symlink():
            link.symlink_to(shared, target_is_directory=True)
    return executable, shared


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check-only', action='store_true', help='Check inputs and destinations without installing')
    parser.add_argument('--update', action='store_true', help='Replace installed CLI/skill files; leave machine configuration untouched')
    parser.add_argument('--enable-auto-update', action='store_true', help='Enroll CLI and skill in daily published stable release updates')
    parser.add_argument('--auto-update-config', type=Path, help='Existing machine config checked by the scheduled updater')
    args = parser.parse_args()
    if sys.version_info < (3, 9) or sys.platform not in ('linux', 'darwin'):
        parser.error('Requires Python 3.9+ on Linux or macOS')
    if os.geteuid() == 0 and not args.check_only:
        parser.error('Run as your ordinary user without sudo')
    executable, shared = install_client(Path.home(), args.check_only, args.update, args.enable_auto_update, auto_update_config=args.auto_update_config)
    if args.check_only:
        print('Client preflight passed. No files were installed.')
        return
    if args.enable_auto_update:
        spec = importlib.util.spec_from_file_location('client_enrollment', Path(__file__).with_name('client-enrollment.py'))
        enrollment = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(enrollment)
        enrollment.enable_scheduler(Path.home(), sys.platform)
        print('Enabled daily published-release checks for this machine.')
    print(f'Installed CLI: {executable}')
    print(f'Installed shared Claude Code, Codex and DeepSeek Harness skill: {shared}')
    print('Configure this machine once in ~/.config/agent-work/client.json; chats register their own ownership IDs.')
    if str(executable.parent) not in os.environ.get('PATH', '').split(os.pathsep):
        print('Add the CLI to your shell PATH: export PATH="$HOME/.local/bin:$PATH"')


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError) as error:
        print(f'Client installation stopped: {error}', file=sys.stderr)
        sys.exit(1)
