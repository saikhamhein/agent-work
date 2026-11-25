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
from urllib.parse import urlsplit


def validate_url(address):
    url = urlsplit(address)
    if url.scheme not in ('http', 'https') or not url.hostname or url.username or url.password or url.query or url.fragment or url.path not in ('', '/'):
        raise ValueError('URL must be an HTTP(S) service URL without credentials/query/fragment')
    if url.scheme == 'http' and url.hostname not in ('127.0.0.1', 'localhost', '::1'):
        raise ValueError('remote service URLs require HTTPS')
    if url.port is not None and not 1 <= url.port <= 65535:
        raise ValueError('invalid URL port')
    return url


def load_sessions(path):
    sessions = json.loads(Path(path).read_text())
    if not isinstance(sessions, list) or not sessions:
        raise ValueError('sessions file must contain a nonempty JSON list')
    names = set()
    for item in sessions:
        if not isinstance(item, dict) or not {'name', 'provider', 'machine'} <= set(item) or set(item) - {'name', 'provider', 'machine', 'native_chat_id'}:
            raise ValueError('each session requires name, provider, machine; native_chat_id is optional')
        name = item['name']
        if not isinstance(name, str) or not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}', name) or name in names or name == 'sessions':
            raise ValueError('session names must be unique safe filenames (1-64 characters)')
        names.add(name)
        keys = ('provider', 'machine', 'native_chat_id') if 'native_chat_id' in item else ('provider', 'machine')
        if any(not isinstance(item[k], str) or not item[k].strip() or '\0' in item[k] for k in keys):
            raise ValueError('provider, machine and supplied native_chat_id must be nonempty strings')
    return sessions


def provision(output, database, sessions, url, listen_port=8790):
    """Write a fresh private bundle. Inputs must come from load_sessions."""
    if not database.is_absolute():
        raise ValueError('database must be absolute')
    validate_url(url)
    if not 1 <= listen_port <= 65535:
        raise ValueError('listen port must be between 1 and 65535')
    os.umask(0o077)
    output.mkdir(mode=0o700, exist_ok=False)
    config = [f'listen = "127.0.0.1:{listen_port}"', 'database = ' + json.dumps(str(database)), '']
    manifest = []
    for item in sessions:
        secret = secrets.token_urlsafe(32)
        session_id = str(uuid.uuid4())
        digest = hashlib.sha256(secret.encode()).hexdigest()
        client = {'url': url.rstrip('/'), 'token': secret, 'session_id': session_id, 'machine': item['machine']}
        with (output / (item['name'] + '.json')).open('x') as handle:
            json.dump(client, handle, indent=2)
            handle.write('\n')
        config += ['[[tokens]]', 'name = ' + json.dumps(item['name']), 'sha256 = ' + json.dumps(digest), 'session_id = ' + json.dumps(session_id), '']
        manifest.append({**item, 'session_id': session_id, 'client_file': item['name'] + '.json'})
    with (output / 'server.toml').open('x') as handle:
        handle.write('\n'.join(config))
    with (output / 'sessions.json').open('x') as handle:
        json.dump(manifest, handle, indent=2)
        handle.write('\n')
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-directory', required=True, type=Path)
    parser.add_argument('--database', required=True, type=Path)
    parser.add_argument('--sessions-file', required=True, type=Path)
    parser.add_argument('--url', default='http://127.0.0.1:8790')
    parser.add_argument('--listen-port', default=8790, type=int)
    args = parser.parse_args()
    sessions = load_sessions(args.sessions_file)
    output = args.output_directory.resolve()
    provision(output, args.database, sessions, args.url, args.listen_port)
    print('Created private configuration directory: ' + str(output))
    print('Server: server.toml; session metadata: sessions.json; distribute one client JSON per session.')
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, ValueError, TypeError):
        print('Provisioning failed; check inputs and choose a new output directory. No existing files were overwritten.', file=sys.stderr)
        sys.exit(1)
