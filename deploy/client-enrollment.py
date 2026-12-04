"""Compatibility wrapper for local-user-approved enrollment; never creates a scheduler."""
import importlib.util
from pathlib import Path

SPEC = importlib.util.spec_from_file_location('client_updater', Path(__file__).with_name('client-update.py'))
UPDATER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(UPDATER)


def enroll(home, source=None, update=False, check_only=False, platform=None, config=None, approved_release=None):
    if check_only:
        UPDATER.check(home, config)
    else:
        UPDATER.update(home, approved_release, config, enroll=True, platform=platform)
    return home / '.local/bin/agent-work', home / '.local/share/agent-work/skill/agent-work'


def enable_scheduler(*args, **kwargs):
    raise ValueError('Unattended installation is no longer supported; ask the local user about each exact release')
