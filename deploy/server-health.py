"""Read dedicated deployment credentials without consulting a session's client config."""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import urllib.parse


MISSING = ('Dedicated server health configuration is required. Use --server-health-config '
           'with a provisioned credential for this server, or copy that credential to '
           'server-health.json; never repurpose the default client.json.')


def config_path(config_dir, selected=None):
    path = Path(selected).absolute() if selected is not None else config_dir / 'server-health.json'
    client = config_dir / 'client.json'
    if path.resolve() == client.resolve() or (path.exists() and client.exists() and os.path.samefile(path, client)):
        raise ValueError('Server health checks must not use the default client.json, including aliases')
    return path


def load(path, server_text):
    """Accept generated JSON credentials bound to a generated local server token record.

    URL is metadata only for rollout: that caller derives its request target from
    the local server configuration. The installer additionally validates HTTPS
    against its actual Tailscale node before contacting that public endpoint.
    """
    if not path.is_file() or path.is_symlink():
        raise ValueError(MISSING)
    if stat.S_IMODE(path.stat().st_mode) != 0o600 or path.stat().st_size > 65536:
        raise ValueError('Dedicated server health config must be a bounded mode-0600 ordinary file')
    try:
        value = json.loads(path.read_bytes())
        token, machine, url = (value[key] for key in ('token', 'machine', 'url'))
        if (not isinstance(token, str) or not token or any(ord(c) < 33 or ord(c) > 126 for c in token)
                or not isinstance(machine, str) or not machine.strip() or '\0' in machine
                or not isinstance(url, str) or any(c.isspace() or ord(c) < 32 for c in url)):
            raise ValueError()
        parsed = urllib.parse.urlsplit(url)
        if (parsed.scheme not in ('https', 'http') or not parsed.hostname or parsed.username or parsed.password
                or parsed.query or parsed.fragment or parsed.path not in ('', '/')
                or (parsed.scheme == 'http' and parsed.hostname not in ('127.0.0.1', '::1'))
                or (parsed.port is not None and not 1 <= parsed.port <= 65535)):
            raise ValueError()
        token_hash = hashlib.sha256(token.encode()).hexdigest()
        matches = 0
        # Provisioning emits JSON-compatible quoted fields. Refuse unsupported
        # hand-written token shapes rather than guessing the authentication identity.
        for block in re.split(r'^\s*\[\[tokens\]\]\s*(?:#.*)?$', server_text, flags=re.MULTILINE)[1:]:
            block = re.split(r'^\s*\[', block, maxsplit=1, flags=re.MULTILINE)[0]
            fields = {}
            for key in ('machine', 'sha256'):
                values = re.findall(r'^\s*' + key + r'\s*=\s*("(?:[^"\\]|\\.)*")\s*(?:#.*)?$', block, re.MULTILINE)
                if len(values) == 1:
                    fields[key] = json.loads(values[0])
            if fields.get('machine') == machine and fields.get('sha256') == token_hash:
                matches += 1
        if matches != 1:
            raise ValueError()
    except (ValueError, TypeError, KeyError, AttributeError):
        raise ValueError('Dedicated health credential must name one matching machine/token in local server.toml; configuration contents are private') from None
    return {'url': url.rstrip('/'), 'token': token, 'machine': machine}
