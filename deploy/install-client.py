#!/usr/bin/env python3
"""Enroll the client, updater and skill after the local user accepts an exact service offer."""
import argparse
import importlib.util
import os
from pathlib import Path
import subprocess
import sys

SOURCE = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('client_enrollment', Path(__file__).with_name('client-enrollment.py'))
ENROLLMENT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ENROLLMENT)


def install_client(user_directory, check_only=False, update=False, enable_auto_update=False,
                   platform=None, auto_update_config=None, approved_release=None):
    # Legacy flags grant no consent, install no local-checkout fallback and never schedule anything.
    return ENROLLMENT.enroll(user_directory, SOURCE, update, check_only, platform,
                             auto_update_config, approved_release)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check-only', action='store_true', help='Fetch offer metadata only; install nothing')
    parser.add_argument('--approved-release', help='Exact content hash accepted by the local user')
    parser.add_argument('--update', action='store_true', help='Compatibility flag; approval is still required')
    parser.add_argument('--enable-auto-update', action='store_true', help='Deprecated compatibility flag; creates no timer and grants no approval')
    parser.add_argument('--config', '--auto-update-config', dest='config', type=Path, help='Existing machine config; preserved')
    args = parser.parse_args()
    if sys.version_info < (3, 9) or sys.platform not in ('linux', 'darwin'):
        parser.error('Requires Python 3.9+ on Linux or macOS')
    if not args.check_only and not args.approved_release:
        parser.error('Ask the local user Update now or Later, then supply --approved-release HASH')
    if os.geteuid() == 0 and not args.check_only:
        parser.error('Run as your ordinary user without sudo')
    if args.check_only:
        import json
        print(json.dumps(ENROLLMENT.UPDATER.check(Path.home(), args.config), sort_keys=True))
    else:
        executable, shared = install_client(Path.home(), args.check_only, args.update,
            args.enable_auto_update, auto_update_config=args.config, approved_release=args.approved_release)
        print(f'Installed approved CLI: {executable}')
        print(f'Installed approved shared skill: {shared}')
        print('Existing machine configuration preserved. Future releases require a new local-user decision.')


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, SyntaxError, subprocess.SubprocessError):
        print('Client enrollment stopped; check the accepted release, service access, managed files and host permissions.', file=sys.stderr)
        sys.exit(1)
