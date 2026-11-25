#!/usr/bin/env python3
"""Generate separate agent-work machine credentials; print paths, never secrets."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import sys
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


def load_machines(path):
    machines = json.loads(Path(path).read_text())
    if not isinstance(machines, list) or not machines:
        raise ValueError('machines file must contain a nonempty JSON list')
    names = set()
    identities = set()
    for item in machines:
        if not isinstance(item, dict) or set(item) != {'name', 'machine'}:
            raise ValueError('each machine requires exactly name and machine')
        name = item['name']
        if not isinstance(name, str) or not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}', name) or name in names or name == 'machines':
            raise ValueError('machine credential names must be unique safe filenames (1-64 characters)')
        names.add(name)
        machine = item['machine']
        if not isinstance(machine, str) or not machine.strip() or '\0' in machine or machine in identities:
            raise ValueError('machine names must be nonempty and unique')
        identities.add(machine)
    return machines


def provision(output, database, machines, url, listen_port=8790):
    """Write a fresh private bundle. Inputs must come from load_machines."""
    if not database.is_absolute():
        raise ValueError('database must be absolute')
    validate_url(url)
    if not 1 <= listen_port <= 65535:
        raise ValueError('listen port must be between 1 and 65535')
    os.umask(0o077)
    output.mkdir(mode=0o700, exist_ok=False)
    config = [f'listen = "127.0.0.1:{listen_port}"', 'database = ' + json.dumps(str(database)), '']
    manifest = []
    for item in machines:
        secret = secrets.token_urlsafe(32)
        digest = hashlib.sha256(secret.encode()).hexdigest()
        client = {'url': url.rstrip('/'), 'token': secret, 'machine': item['machine']}
        with (output / (item['name'] + '.json')).open('x') as handle:
            json.dump(client, handle, indent=2)
            handle.write('\n')
        config += ['[[tokens]]', 'name = ' + json.dumps(item['name']), 'sha256 = ' + json.dumps(digest), 'machine = ' + json.dumps(item['machine']), '']
        manifest.append({**item, 'client_file': item['name'] + '.json'})
    with (output / 'server.toml').open('x') as handle:
        handle.write('\n'.join(config))
    with (output / 'machines.json').open('x') as handle:
        json.dump(manifest, handle, indent=2)
        handle.write('\n')
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-directory', required=True, type=Path)
    parser.add_argument('--database', required=True, type=Path)
    parser.add_argument('--machines-file', required=True, type=Path)
    parser.add_argument('--url', default='http://127.0.0.1:8790')
    parser.add_argument('--listen-port', default=8790, type=int)
    args = parser.parse_args()
    machines = load_machines(args.machines_file)
    output = args.output_directory.resolve()
    provision(output, args.database, machines, args.url, args.listen_port)
    print('Created private configuration directory: ' + str(output))
    print('Server: server.toml; machine metadata: machines.json; distribute one client JSON per machine.')
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, ValueError, TypeError):
        print('Provisioning failed; check inputs and choose a new output directory. No existing files were overwritten.', file=sys.stderr)
        sys.exit(1)
