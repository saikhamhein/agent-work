#!/usr/bin/env python3
"""Generate separate agent-work session credentials; print paths, never secrets."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import sys
import uuid


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-directory', required=True, type=Path)
    parser.add_argument('--database', required=True, type=Path)
    parser.add_argument('--sessions-file', required=True, type=Path)
    parser.add_argument('--url', default='http://127.0.0.1:8790')
    args = parser.parse_args()
    if not args.database.is_absolute():
        parser.error('--database must be absolute')
    from urllib.parse import urlsplit
    url = urlsplit(args.url)
    if url.scheme not in ('http', 'https') or not url.hostname or url.username or url.password or url.query or url.fragment:
        parser.error('--url must be an HTTP(S) service URL without credentials/query/fragment')
    if url.scheme == 'http' and url.hostname not in ('127.0.0.1', 'localhost', '::1'):
        parser.error('remote service URLs require HTTPS')
    sessions = json.loads(args.sessions_file.read_text())
    if not isinstance(sessions, list) or not sessions:
        parser.error('sessions file must contain a nonempty JSON list')
    names = set()
    for item in sessions:
        if not isinstance(item, dict) or set(item) != {'name', 'provider', 'machine', 'coordinator'}:
            parser.error('each session requires exactly name, provider, machine, coordinator')
        name = item['name']
        if not isinstance(name, str) or not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}', name) or name in names or name == 'sessions':
            parser.error('session names must be unique safe filenames (1-64 characters)')
        names.add(name)
        if any(not isinstance(item[k], str) or not item[k].strip() for k in ('provider', 'machine')):
            parser.error('provider and machine must be nonempty strings')
        if type(item['coordinator']) is not bool:
            parser.error('coordinator must be a JSON boolean')
    if not any(item['coordinator'] for item in sessions):
        parser.error('at least one coordinator credential is required')
    os.umask(0o077)
    output = args.output_directory.resolve()
    output.mkdir(mode=0o700, exist_ok=False)
    config = ['listen = "127.0.0.1:8790"', 'database = ' + json.dumps(str(args.database)), '']
    manifest = []
    for item in sessions:
        secret = secrets.token_urlsafe(32)
        session_id = str(uuid.uuid4())
        digest = hashlib.sha256(secret.encode()).hexdigest()
        client = {'url': args.url.rstrip('/'), 'token': secret, 'session_id': session_id, 'machine': item['machine']}
        with (output / (item['name'] + '.json')).open('x') as handle:
            json.dump(client, handle, indent=2)
            handle.write('\n')
        config += ['[[tokens]]', 'name = ' + json.dumps(item['name']), 'sha256 = ' + json.dumps(digest), 'session_id = ' + json.dumps(session_id), 'coordinator = ' + str(item['coordinator']).lower(), '']
        manifest.append({**item, 'session_id': session_id, 'client_file': item['name'] + '.json'})
    with (output / 'server.toml').open('x') as handle:
        handle.write('\n'.join(config))
    with (output / 'sessions.json').open('x') as handle:
        json.dump(manifest, handle, indent=2)
        handle.write('\n')
    print('Created private configuration directory: ' + str(output))
    print('Server: server.toml; session metadata: sessions.json; distribute one client JSON per session.')
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, ValueError, TypeError):
        print('Provisioning failed; check inputs and choose a new output directory. No existing files were overwritten.', file=sys.stderr)
        sys.exit(1)
