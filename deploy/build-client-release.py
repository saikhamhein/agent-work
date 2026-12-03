#!/usr/bin/env python3
"""Build a deterministic client/skill release asset locally; never publishes it."""
import argparse
import importlib.util
from pathlib import Path

SPEC = importlib.util.spec_from_file_location('client_update', Path(__file__).with_name('client-update.py'))
UPDATER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(UPDATER)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--version', required=True, help='Stable semantic release tag, e.g. v1.2.3')
    parser.add_argument('--output-dir', type=Path, required=True)
    args = parser.parse_args()
    UPDATER.version_key(args.version)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    output = args.output_dir / ('agent-work-client-' + args.version + '.zip')
    UPDATER.build_bundle(Path(__file__).resolve().parents[1], args.version, output)
    print(output)


if __name__ == '__main__':
    main()
