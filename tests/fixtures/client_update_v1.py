#!/usr/bin/env python3
"""Explicit release updater; ordinary agent-work commands never call this program."""
import argparse
import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request
import zipfile

REPOSITORY = 'github.com/saikhamhein/agent-work'
FILES = ('agent_work.py', 'SKILL.md')
MAX_BUNDLE = 4 * 1024 * 1024
MAX_FILE = 2 * 1024 * 1024
VERSION = re.compile(r'v?(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\Z')


def version_key(version):
    match = VERSION.fullmatch(version) if isinstance(version, str) else None
    if not match:
        raise ValueError('Release version must be a stable semantic version, for example v1.2.3')
    return tuple(int(part) for part in match.groups())


def sha(data):
    return hashlib.sha256(data).hexdigest()


def manifest(version, contents):
    return {'format': 1, 'version': version, 'server_api': {'min': 1, 'max': 1},
            'files': {name: sha(contents[name]) for name in FILES}}


def json_bytes(value):
    return (json.dumps(value, sort_keys=True, indent=2) + '\n').encode()


def unique_json(data):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError('Duplicate JSON field')
            result[key] = value
        return result
    return json.loads(data, object_pairs_hook=pairs)


def validate_manifest(value, expected=None, local=False):
    if not isinstance(value, dict) or set(value) != {'format', 'version', 'server_api', 'files'}:
        raise ValueError('Invalid bundle manifest fields')
    if type(value['format']) is not int or value['format'] != 1:
        raise ValueError('Unsupported bundle format')
    version = value['version']
    if not (local and isinstance(version, str) and re.fullmatch(r'local-[0-9a-f]{64}', version)):
        version_key(version)
    if expected is not None and version != expected:
        raise ValueError('Release tag and bundle version differ')
    api = value['server_api']
    if not isinstance(api, dict) or set(api) != {'min', 'max'} or any(type(api[k]) is not int for k in api):
        raise ValueError('Invalid server API range')
    if api != {'min': 1, 'max': 1}:
        raise ValueError('Unsupported server API range')
    hashes = value['files']
    if not isinstance(hashes, dict) or set(hashes) != set(FILES) or any(
            not isinstance(v, str) or not re.fullmatch(r'[0-9a-f]{64}', v) for v in hashes.values()):
        raise ValueError('Invalid bundle file hashes')
    return value


def build_bundle(source, version, output):
    version_key(version)
    contents = {'agent_work.py': (source / 'client/agent_work.py').read_bytes(),
                'SKILL.md': (source / 'skill/agent-work/SKILL.md').read_bytes()}
    if any(len(value) > MAX_FILE for value in contents.values()):
        raise ValueError('Bundle source exceeds size limit')
    contents['manifest.json'] = json_bytes(manifest(version, contents))
    with zipfile.ZipFile(output, 'x', compression=zipfile.ZIP_STORED) as archive:
        for name in sorted(contents):
            entry = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = (stat.S_IFREG | (0o755 if name == 'agent_work.py' else 0o644)) << 16
            archive.writestr(entry, contents[name])
    return output


def unpack_bundle(archive_path, destination, expected):
    if archive_path.stat().st_size > MAX_BUNDLE:
        raise ValueError('Release bundle exceeds size limit')
    with zipfile.ZipFile(archive_path) as archive:
        entries = archive.infolist()
        if len(entries) != 3 or {e.filename for e in entries} != {*FILES, 'manifest.json'}:
            raise ValueError('Unexpected, duplicate, or unsafe archive paths')
        contents = {}
        for entry in entries:
            mode = entry.external_attr >> 16
            if entry.is_dir() or stat.S_IFMT(mode) not in (0, stat.S_IFREG) or entry.flag_bits & 1:
                raise ValueError('Archive must contain only ordinary files')
            if entry.file_size > MAX_FILE or entry.compress_size > MAX_BUNDLE:
                raise ValueError('Archive member exceeds size limit')
            with archive.open(entry) as handle:
                contents[entry.filename] = handle.read(MAX_FILE + 1)
            if len(contents[entry.filename]) > MAX_FILE:
                raise ValueError('Archive member exceeds size limit')
    value = validate_manifest(unique_json(contents['manifest.json']), expected)
    if any(sha(contents[name]) != value['files'][name] for name in FILES):
        raise ValueError('Bundle hash mismatch')
    destination.mkdir()
    for name, data in contents.items():
        path = destination / name
        path.write_bytes(data)
        path.chmod(0o755 if name == 'agent_work.py' else 0o644)
    return value


def validate_directory(directory):
    if directory.is_symlink() or not directory.is_dir() or {p.name for p in directory.iterdir()} != {*FILES, 'manifest.json'}:
        raise ValueError('Invalid installed bundle directory')
    for name in (*FILES, 'manifest.json'):
        path = directory / name
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_FILE:
            raise ValueError('Invalid installed bundle file')
    value = validate_manifest(unique_json((directory / 'manifest.json').read_bytes()), local=True)
    if any(sha((directory / name).read_bytes()) != value['files'][name] for name in FILES):
        raise ValueError('Installed bundle hash mismatch')
    return value


def smoke(directory):
    # No API request, configuration load or registration occurs for --help.
    result = subprocess.run([sys.executable, str(directory / 'agent_work.py'), '--help'],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20,
                            env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'})
    if result.returncode:
        raise ValueError('Candidate CLI help validation failed')


def atomic_link(path, target):
    temporary = path.with_name('.' + path.name + '-' + os.urandom(8).hex())
    try:
        temporary.symlink_to(target)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def atomic_write(path, data, mode=0o600):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temporary = Path(handle.name)
        try:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
            temporary.chmod(mode)
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def rollback_hold(root):
    path = root / 'rollback-hold.json'
    if not path.exists() and not path.is_symlink():
        return None
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 1024:
        raise ValueError('Invalid rollback release hold')
    value = unique_json(path.read_bytes())
    if not isinstance(value, dict) or set(value) != {'through'}:
        raise ValueError('Invalid rollback release hold')
    version_key(value['through'])
    return value['through']


def selected(root, name='current'):
    link = root / name
    if not link.is_symlink():
        raise ValueError('Client bundle enrollment is missing or invalid')
    target = link.readlink()
    if target.is_absolute() or len(target.parts) != 2 or target.parts[0] != 'versions':
        raise ValueError('Invalid bundle selection')
    if (root / 'versions').is_symlink():
        raise ValueError('Invalid bundle versions directory')
    directory = root / target
    validate_directory(directory)
    return target


@contextlib.contextmanager
def locked(root):
    root.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(root / 'update.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, 'w') as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError('Another client update is running') from None
        yield


def activate(root, target):
    old = selected(root)
    previous = (root / 'previous').readlink() if (root / 'previous').is_symlink() else None
    try:
        atomic_link(root / 'previous', old)
        atomic_link(root / 'current', target)
        smoke(root / 'current')
    except BaseException:
        atomic_link(root / 'current', old)
        if previous is None:
            (root / 'previous').unlink(missing_ok=True)
        else:
            atomic_link(root / 'previous', previous)
        raise


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def compatible_service(config, value):
    if not config.exists():
        raise ValueError('Update deferred: configured service file is unavailable')
    try:
        settings = unique_json(config.read_bytes())
        url, token = settings['url'].rstrip('/'), settings['token']
        parsed = urllib.parse.urlsplit(url)
        if (parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username or
                parsed.password or parsed.query or parsed.fragment or
                (parsed.scheme == 'http' and parsed.hostname not in ('localhost', '127.0.0.1', '::1')) or
                not isinstance(token, str) or not token or any(c.isspace() for c in token)):
            raise ValueError()
        request = urllib.request.Request(url + '/v1/health', headers={'Authorization': 'Bearer ' + token})
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
        with opener.open(request, timeout=15) as response:
            health = unique_json(response.read(65537))
        api = health['api_version']
        if health.get('status') != 'ok' or type(api) is not int or not value['server_api']['min'] <= api <= value['server_api']['max']:
            raise ValueError()
    except Exception:
        # Do not expose URLs, response bodies, configuration or token-bearing exceptions.
        raise ValueError('Update deferred: configured service health/API compatibility could not be verified') from None


def gh(arguments):
    try:
        result = subprocess.run(['gh', *arguments], capture_output=True, timeout=120,
                                env={**os.environ, 'GH_PROMPT_DISABLED': '1'})
    except (OSError, subprocess.TimeoutExpired):
        raise ValueError('Release check unavailable: gh, existing authentication, or network is unavailable') from None
    if result.returncode:
        raise ValueError('Release check unavailable: verify existing gh authentication and repository access')
    return result.stdout


def latest_release():
    try:
        value = unique_json(gh(['release', 'view', '--repo', REPOSITORY,
                                '--json', 'tagName,isDraft,isPrerelease,publishedAt,assets']))
        if value.get('isDraft') is not False or value.get('isPrerelease') is not False or not value.get('publishedAt'):
            raise ValueError('Only published stable releases are eligible')
        tag = value['tagName']
        version_key(tag)
        asset = 'agent-work-client-' + tag + '.zip'
        matches = [a for a in value['assets'] if a.get('name') == asset]
        if len(matches) != 1 or type(matches[0].get('size')) is not int or not 0 < matches[0]['size'] <= MAX_BUNDLE:
            raise ValueError('Release must contain one bounded client bundle asset')
        return tag, asset
    except (KeyError, TypeError, json.JSONDecodeError):
        raise ValueError('Invalid GitHub release metadata') from None


def update(user_directory, config=None, check_only=False, rollback=False):
    root = user_directory / '.local/share/agent-work/client-bundles'
    config = config or user_directory / '.config/agent-work/client.json'
    if not root.is_dir():
        raise ValueError('Enroll this machine with install-client.py --enable-auto-update first')
    with locked(root):
        if (root.parent / '.client-enrollment.json').exists():
            raise ValueError('Interrupted enrollment must be recovered before updating')
        current = selected(root)
        installed = validate_directory(root / current)
        if rollback:
            target = selected(root, 'previous')
            smoke(root / target)
            hold = rollback_hold(root)
            if not installed['version'].startswith('local-'):
                if hold is None or version_key(installed['version']) > version_key(hold):
                    hold = installed['version']
            if hold is not None:
                # Persist before switching: a crash can delay updates, never undo the rollback.
                atomic_write(root / 'rollback-hold.json', json_bytes({'through': hold}))
            activate(root, target)
            return 'Rolled back to ' + target.name + '; automatic updates wait for a newer release'
        tag, asset = latest_release()
        hold = rollback_hold(root)
        if hold is not None and version_key(tag) <= version_key(hold):
            return 'Automatic activation paused by rollback through ' + hold + '; waiting for a newer release'
        if not installed['version'].startswith('local-') and version_key(tag) <= version_key(installed['version']):
            return 'Current version is already at or above latest published release: ' + installed['version']
        with tempfile.TemporaryDirectory(prefix='.download-', dir=root) as scratch:
            scratch = Path(scratch)
            archive = scratch / asset
            gh(['release', 'download', tag, '--repo', REPOSITORY, '--pattern', asset, '--output', str(archive)])
            candidate = scratch / 'candidate'
            value = unpack_bundle(archive, candidate, tag)
            compatible_service(config, value)
            smoke(candidate)
            if check_only:
                return 'Validated available release ' + tag + '; no activation performed'
            destination = root / 'versions' / tag
            if destination.exists() or destination.is_symlink():
                existing = validate_directory(destination)
                if existing != value:
                    raise ValueError('Release version already exists with different contents')
            else:
                candidate.rename(destination)
            activate(root, Path('versions') / tag)
            return 'Activated client and shared skill ' + tag


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--check-only', action='store_true', help='Download and validate, without activation')
    group.add_argument('--rollback', action='store_true', help='Atomically select the retained previous bundle')
    parser.add_argument('--config', type=Path, help='Existing machine config to check; never modified')
    args = parser.parse_args()
    config = args.config or (Path(os.environ['AGENT_WORK_CONFIG']) if os.environ.get('AGENT_WORK_CONFIG') else None)
    print(update(Path.home(), config, args.check_only, args.rollback))


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, zipfile.BadZipFile, subprocess.TimeoutExpired):
        # Error details from external commands, candidate code and configuration are private.
        print('Client update deferred or failed; current installation retained. Check enrollment, release bundle, gh access and service compatibility.', file=sys.stderr)
        sys.exit(1)
