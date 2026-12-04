#!/usr/bin/env python3
"""Offer client updates; install only the exact package accepted by the local user."""
import argparse
import base64
import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path
import plistlib
import re
import stat
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
import zipfile

FILES = ('SKILL.md', 'agent_work.py', 'client-update.py')
MAX_BUNDLE = 2 * 1024 * 1024
MAX_FILE = 1024 * 1024
DIGEST = re.compile(r'[0-9a-f]{64}\Z')
VERSION = re.compile(r'v?(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\Z')


def sha(data):
    return hashlib.sha256(data).hexdigest()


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


def valid_digest(value):
    return isinstance(value, str) and DIGEST.fullmatch(value) is not None


def release_id(hashes):
    return sha(''.join(name + '\0' + hashes[name] + '\n' for name in sorted(hashes)).encode())


def metadata(bundle):
    return {'protocol': 2, 'release': bundle['release'],
            'files': {name: bundle['files'][name]['sha256'] for name in FILES}}


def validate(bundle):
    if not isinstance(bundle, dict) or set(bundle) != {'protocol', 'release', 'files'}:
        raise ValueError('Invalid release envelope')
    if type(bundle['protocol']) is not int or bundle['protocol'] != 2:
        raise ValueError('Unsupported update protocol; local-user-approved migration is required')
    if not isinstance(bundle['files'], dict) or set(bundle['files']) != set(FILES):
        raise ValueError('Release must contain exactly client, updater and shared skill')
    if len(json_bytes(bundle)) > MAX_BUNDLE:
        raise ValueError('Release exceeds size limit')
    hashes = {}
    for name in FILES:
        entry = bundle['files'][name]
        if not isinstance(entry, dict) or set(entry) != {'content', 'sha256'} or not isinstance(entry['content'], str):
            raise ValueError('Invalid release file')
        data = entry['content'].encode('utf-8')
        if len(data) > MAX_FILE or not valid_digest(entry['sha256']) or sha(data) != entry['sha256']:
            raise ValueError('Release file size or hash mismatch')
        hashes[name] = entry['sha256']
    if not valid_digest(bundle['release']) or release_id(hashes) != bundle['release']:
        raise ValueError('Release identity mismatch')
    return bundle


def version_key(version):
    match = VERSION.fullmatch(version) if isinstance(version, str) else None
    if not match:
        raise ValueError('Release version must be a stable semantic version')
    return tuple(int(p) for p in match.groups())


def source_bundle(source):
    paths = {'agent_work.py': 'client/agent_work.py', 'client-update.py': 'deploy/client-update.py',
             'SKILL.md': 'skill/agent-work/SKILL.md'}
    entries = {name: {'content': (source / path).read_text(encoding='utf-8'),
                      'sha256': sha((source / path).read_bytes())} for name, path in paths.items()}
    return validate({'protocol': 2, 'release': release_id({n: v['sha256'] for n, v in entries.items()}), 'files': entries})


def build_bundle(source, version, output):
    """Publish format 2 so the exact v0.2.0 unattended updater rejects before execution."""
    version_key(version)
    bundle = source_bundle(source)
    contents = {name: bundle['files'][name]['content'].encode() for name in FILES}
    contents['manifest.json'] = json_bytes({'format': 2, 'version': version, **metadata(bundle)})
    with zipfile.ZipFile(output, 'x', compression=zipfile.ZIP_STORED) as archive:
        for name, data in sorted(contents.items()):
            entry = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = (stat.S_IFREG | (0o755 if name.endswith('.py') else 0o644)) << 16
            archive.writestr(entry, data)
    return output


def atomic_write(path, data, mode=0o600):
    path.parent.mkdir(parents=True, exist_ok=True)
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


def atomic_link(path, target):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name('.' + path.name + '-' + os.urandom(8).hex())
    try:
        temporary.symlink_to(target)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def safe_parents(path):
    for parent in [path, *path.parents]:
        if parent.is_symlink() or (parent.exists() and not parent.is_dir()):
            raise ValueError('Managed parent must be an ordinary directory')


@contextlib.contextmanager
def locked(root):
    safe_parents(root)
    root.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(root / 'update.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, 'w') as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError('Another client update is running') from None
        yield


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def trusted_url(url):
    if not isinstance(url, str) or any(c.isspace() or ord(c) < 32 for c in url):
        raise ValueError('Invalid service origin')
    parsed = urllib.parse.urlsplit(url)
    if (parsed.scheme not in ('https', 'http') or not parsed.hostname or parsed.username or
            parsed.password or parsed.query or parsed.fragment or parsed.path not in ('', '/')):
        raise ValueError('Updates require a plain HTTPS service origin')
    if parsed.scheme == 'http' and parsed.hostname not in ('127.0.0.1', '::1'):
        raise ValueError('HTTP updates require literal loopback')
    _ = parsed.port
    return url.rstrip('/')


def read_json(path, limit=MAX_BUNDLE):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > limit:
        raise ValueError('Invalid local update state')
    return unique_json(path.read_bytes())


def settings(config):
    value = read_json(config, 65536)
    token = value.get('token')
    if not isinstance(token, str) or not token or any(ord(c) < 33 or ord(c) > 126 for c in token):
        raise ValueError('Invalid machine credential')
    return trusted_url(value.get('url')), token


def locations(home):
    root = home / '.local/share/agent-work/client-bundles'
    skill = home / '.local/share/agent-work/skill/agent-work'
    return root, {
        home / '.local/bin/agent-work': root / 'current/agent_work.py',
        home / '.local/bin/agent-work-update': root / 'current/client-update.py',
        skill / 'SKILL.md': root / 'current/SKILL.md',
        home / '.agents/skills/agent-work': skill,
        home / '.claude/skills/agent-work': skill,
    }


def enrollment(root):
    path = root / 'enrollment.json'
    if not path.exists() and not path.is_symlink():
        return None
    value = read_json(path, 65536)
    if (not isinstance(value, dict) or set(value) != {'protocol', 'origin', 'config'} or
            type(value['protocol']) is not int or value['protocol'] != 2 or
            not isinstance(value['config'], str) or not Path(value['config']).is_absolute()):
        raise ValueError('Invalid consent enrollment')
    trusted_url(value['origin'])
    return value


def selection(root, name='current'):
    path = root / name
    if not path.exists() and not path.is_symlink():
        return None
    if not path.is_symlink():
        raise ValueError('Managed selection must be a symlink')
    target = path.readlink()
    if target.parent != Path('versions') or not (valid_digest(target.name) or VERSION.fullmatch(target.name) or re.fullmatch(r'local-[0-9a-f]{64}', target.name)):
        raise ValueError('Invalid selected release path')
    return target


def validate_directory(directory, legacy=False):
    if directory.is_symlink() or not directory.is_dir():
        raise ValueError('Invalid release directory')
    value = read_json(directory / 'manifest.json', 65536)
    if legacy:
        names = {'SKILL.md', 'agent_work.py'}
        if (set(value) != {'format', 'version', 'server_api', 'files'} or type(value['format']) is not int or
                value['format'] != 1 or value['version'] != directory.name or value['server_api'] != {'min': 1, 'max': 1}):
            raise ValueError('Invalid legacy manifest')
    else:
        names = set(FILES)
        if (set(value) != {'protocol', 'release', 'files'} or type(value['protocol']) is not int or
                value['protocol'] != 2 or value['release'] != directory.name):
            raise ValueError('Invalid consent manifest')
    if not isinstance(value['files'], dict) or set(value['files']) != names:
        raise ValueError('Invalid release file set')
    if {p.name for p in directory.iterdir()} != names | {'manifest.json'}:
        raise ValueError('Unexpected release contents')
    for name, digest in value['files'].items():
        path = directory / name
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_FILE or not valid_digest(digest) or sha(path.read_bytes()) != digest:
            raise ValueError('Installed release has local changes')
    if not legacy and release_id(value['files']) != value['release']:
        raise ValueError('Installed release identity mismatch')
    return value


def installed(root):
    target = selection(root)
    if target is None:
        return None
    validate_directory(root / target, legacy=not valid_digest(target.name))
    return target.name


def config_origin(home, config=None):
    root, _ = locations(home)
    enrolled = enrollment(root)
    config = Path(config or (enrolled['config'] if enrolled else home / '.config/agent-work/client.json')).absolute()
    origin, _ = settings(config)
    if enrolled and (origin != enrolled['origin'] or str(config) != enrolled['config']):
        raise ValueError('Pinned origin or configuration changed; explicit reviewed migration is required')
    return config, origin


def request(config, origin, path, limit=MAX_BUNDLE, headers=None):
    actual, token = settings(config)
    if actual != origin:
        raise ValueError('Pinned service origin changed')
    outgoing = urllib.request.Request(origin + path, headers={'Authorization': 'Bearer ' + token, **(headers or {})})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    try:
        with opener.open(outgoing, timeout=30) as response:
            data = response.read(limit + 1)
        if len(data) > limit:
            raise ValueError('Release response exceeds size limit')
        return unique_json(data)
    except Exception:
        raise ValueError('Authenticated release request failed; current installation retained') from None


def deferred(root, origin):
    path = root / 'deferred.json'
    if not path.exists() and not path.is_symlink():
        return None
    value = read_json(path, 65536)
    if (isinstance(value, dict) and set(value) == {'origin', 'release', 'until'} and value['origin'] == origin and
            valid_digest(value['release']) and type(value['until']) is int and time.time() < value['until'] <= time.time() + 43200):
        return value
    return None


def check(home, config=None):
    root, _ = locations(home)
    config, origin = config_origin(home, config)
    before = installed(root)
    headers = {'X-Agent-Work-Client-Release': before} if before and valid_digest(before) else {}
    delay = deferred(root, origin)
    if delay:
        headers.update({'X-Agent-Work-Deferred-Release': delay['release'], 'X-Agent-Work-Defer-Until': str(delay['until'])})
    value = request(config, origin, '/v1/client-release/offer', 65536, headers)
    if (not isinstance(value, dict) or value.get('protocol') != 2 or type(value.get('protocol')) is not int or
            value.get('approval_required') is not True or not valid_digest(value.get('release')) or
            type(value.get('available')) is not bool or type(value.get('deferred')) is not bool or
            value.get('components') != ['client', 'updater', 'skill']):
        raise ValueError('Service did not offer a supported consent release')
    return {**value, 'installed': before, 'available': before != value['release'],
            'origin': origin, 'question': 'Update now or Later?'}


def approved_bundle(config, origin, approved_release):
    if not valid_digest(approved_release):
        raise ValueError('Ask the local user first; --approved-release must name the exact accepted release')
    # Check metadata before downloading code; revalidate the full package against the same acceptance.
    offer = request(config, origin, '/v1/client-release/offer', 65536)
    if (offer.get('protocol') != 2 or offer.get('approval_required') is not True or offer.get('release') != approved_release):
        raise ValueError('The offered release changed; ask the local user about the new release')
    bundle = validate(request(config, origin, '/v1/client-release'))
    if bundle['release'] != approved_release:
        raise ValueError('The offered release changed; ask the local user about the new release')
    health = request(config, origin, '/v1/health', 65536)
    if (not isinstance(health, dict) or health.get('status') != 'ok' or
            type(health.get('api_version')) is not int or health['api_version'] != 1):
        raise ValueError('Service API compatibility could not be verified')
    return bundle


def smoke(directory):
    for name in ('agent_work.py', 'client-update.py'):
        compile((directory / name).read_bytes(), name, 'exec')
        result = subprocess.run([sys.executable, '-I', str(directory / name), '--help'],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20,
                                env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'})
        if result.returncode:
            raise ValueError('Candidate help validation failed')


def stage(root, bundle):
    release = bundle['release']
    versions = root / 'versions'
    safe_parents(versions)
    versions.mkdir(parents=True, exist_ok=True)
    destination = versions / release
    if destination.exists() or destination.is_symlink():
        if validate_directory(destination) != metadata(bundle):
            raise ValueError('Retained release differs from approved package')
        smoke(destination)
        if validate_directory(destination) != metadata(bundle):
            raise ValueError('Candidate changed during smoke validation')
        return destination
    with tempfile.TemporaryDirectory(prefix='.stage-', dir=versions) as temporary:
        candidate = Path(temporary) / release
        candidate.mkdir()
        for name in FILES:
            atomic_write(candidate / name, bundle['files'][name]['content'].encode(), 0o755 if name.endswith('.py') else 0o644)
        atomic_write(candidate / 'manifest.json', json_bytes(metadata(bundle)))
        smoke(candidate)
        if validate_directory(candidate) != metadata(bundle):
            raise ValueError('Candidate changed during smoke validation')
        candidate.rename(destination)
    return destination


def stop_legacy_timer(home, platform=None):
    platform = platform or sys.platform
    if platform == 'linux':
        timer = home / '.config/systemd/user/agent-work-client-update.timer'
        if timer.exists() or timer.is_symlink():
            for args in (['disable', '--now', 'agent-work-client-update.timer'], ['stop', 'agent-work-client-update.service']):
                subprocess.run(['systemctl', '--user', *args], check=True, capture_output=True, timeout=30)
    elif platform == 'darwin':
        path = home / 'Library/LaunchAgents/com.agent-work.client-update.plist'
        if path.exists() or path.is_symlink():
            if path.is_symlink() or not path.is_file() or path.stat().st_size > 65536:
                raise ValueError('Unrecognized legacy launchd job')
            raw = path.read_bytes()
            value = plistlib.loads(raw)
            args = value.get('ProgramArguments')
            if (value.get('Label') != 'com.agent-work.client-update' or not isinstance(args, list) or
                    len(args) not in (2, 4) or args[1] != str(home / '.local/bin/agent-work-update') or
                    (len(args) == 4 and args[2] != '--config')):
                raise ValueError('Unrecognized legacy launchd job')
            backup = home / '.local/share/agent-work/client-bundles/legacy-scheduler-backups' / path.name
            safe_parents(backup.parent)
            if backup.exists():
                if backup.is_symlink() or backup.read_bytes() != raw:
                    raise ValueError('Legacy scheduler backup differs; inspect it before migration')
            else:
                atomic_write(backup, raw)
            # Do not infer that an unload failure means the job is absent. If it was already
            # unloaded (or interruption occurred here), inspect/remove the backed-up plist
            # manually under host permissions before retrying the approved migration.
            subprocess.run(['launchctl', 'bootout', 'gui/' + str(os.getuid()), str(path)], check=True, capture_output=True, timeout=30)
            path.unlink()  # Prevent per-user LaunchAgents from reloading it at next login.
    else:
        raise ValueError('Client enrollment requires Linux or macOS')


def snapshot(path):
    if path.is_symlink():
        return ['link', str(path.readlink())]
    if not path.exists():
        return None
    if not path.is_file() or path.stat().st_size > MAX_BUNDLE:
        raise ValueError('Managed destination is not an ordinary bounded file')
    return ['file', base64.b64encode(path.read_bytes()).decode(), stat.S_IMODE(path.stat().st_mode)]


def restore(path, value):
    if value is None:
        path.unlink(missing_ok=True)
    elif value[0] == 'link':
        atomic_link(path, value[1])
    elif value[0] == 'file':
        atomic_write(path, base64.b64decode(value[1], validate=True), value[2])
    else:
        raise ValueError('Invalid recovery snapshot')


def journal_paths(root, links):
    return [*links, root / 'current', root / 'previous', root / 'enrollment.json', root / 'status.json']


def recover(home, root, links):
    path = root / 'transition.json'
    if not path.exists() and not path.is_symlink():
        return
    # Check every destination's parent chain before reading snapshots or restoring any
    # entry. A moved tree replaced by a symlink is an intervening edit, even if the
    # destination link itself still matches its recorded before/after value.
    safe_parents(root / 'versions')
    for destination in journal_paths(root, links):
        safe_parents(destination.parent)
    value = read_json(path, 16 * MAX_BUNDLE)
    expected = {str(p.relative_to(home)) for p in journal_paths(root, links)}
    if (not isinstance(value, dict) or set(value) != {'protocol', 'entries'} or value['protocol'] != 2 or
            not isinstance(value['entries'], dict) or set(value['entries']) != expected):
        raise ValueError('Invalid enrollment recovery journal')
    for name, entry in value['entries'].items():
        if not isinstance(entry, dict) or set(entry) != {'before', 'after'} or snapshot(home / name) not in (entry['before'], entry['after']):
            raise ValueError('Interrupted enrollment destination was changed; inspect before recovery')
    for name, entry in reversed(list(value['entries'].items())):
        restore(home / name, entry['before'])
    path.unlink()


def preflight(home, root, links):
    safe_parents(root)
    safe_parents(root / 'versions')
    if (root.parent / '.client-enrollment.json').exists():
        raise ValueError('Legacy enrollment was interrupted; recover it with the reviewed legacy installer first')
    enrolled = enrollment(root)
    current = selection(root)
    if current:
        validate_directory(root / current, legacy=not valid_digest(current.name))
    elif enrolled:
        raise ValueError('Consent enrollment has no selected release')
    for path, target in links.items():
        safe_parents(path.parent)
        old = snapshot(path)
        if enrolled:
            if old != ['link', str(target)]:
                raise ValueError('Managed installation changed locally')
        elif old is not None:
            if path.name == 'agent-work' and path.parent.name == 'skills':
                if old != ['link', str(target)]:
                    raise ValueError('Refusing foreign skill discovery link')
            elif current and path.name in ('agent-work', 'SKILL.md'):
                if old != ['link', str(target)]:
                    raise ValueError('Legacy managed entry point changed locally')
            elif old[0] != 'file':
                raise ValueError('Refusing foreign installed symlink')
    return current


def transition(home, root, links, release, config, origin):
    old = selection(root)
    paths = journal_paths(root, links)
    desired = {path: ['link', str(target)] for path, target in links.items()}
    desired[root / 'current'] = ['link', str(Path('versions') / release)]
    desired[root / 'previous'] = ['link', str(old)] if old and old.name != release else snapshot(root / 'previous')
    enrolled = {'protocol': 2, 'origin': origin, 'config': str(config)}
    result = {'installed': release, 'previous': old.name if old and old.name != release else (selection(root, 'previous').name if selection(root, 'previous') else None),
              'checked_at': int(time.time()), 'error': None}
    desired[root / 'enrollment.json'] = ['file', base64.b64encode(json_bytes(enrolled)).decode(), 0o600]
    desired[root / 'status.json'] = ['file', base64.b64encode(json_bytes(result)).decode(), 0o600]
    transaction = {'protocol': 2, 'entries': {str(path.relative_to(home)): {'before': snapshot(path), 'after': desired[path]} for path in paths}}
    journal = root / 'transition.json'
    if enrollment(root) is None:
        backup = root / 'bootstrap-backup.json'
        if not backup.exists():
            atomic_write(backup, json_bytes(transaction))
    atomic_write(journal, json_bytes(transaction))
    try:
        # Managed pointers are prepared while current still names the old generation.
        for path in [*links, root / 'previous', root / 'enrollment.json', root / 'status.json', root / 'current']:
            restore(path, desired[path])
        journal.unlink()  # Commit; an interrupted transition is rolled back on the next approved attempt.
    except BaseException:
        recover(home, root, links)
        raise
    return result


def update(home, approved_release=None, config=None, enroll=False, platform=None):
    home = home.resolve()
    root, links = locations(home)
    if not valid_digest(approved_release):
        raise ValueError('Ask the local user first; --approved-release must name the exact accepted release')
    config, origin = config_origin(home, config)
    if not enroll and enrollment(root) is None:
        raise ValueError('This machine needs approved enrollment or migration first')
    bundle = approved_bundle(config, origin, approved_release)
    with locked(root):
        current_config, current_origin = config_origin(home, config)
        if current_config != config or current_origin != origin:
            raise ValueError('Pinned service changed while fetching; inspect before retrying')
        recover(home, root, links)
        preflight(home, root, links)
        # Approved legacy migration is the only path that disables an existing scheduler.
        stop_legacy_timer(home, platform)
        stage(root, bundle)
        return transition(home, root, links, bundle['release'], config, origin)


def later(home, release, config=None):
    if not valid_digest(release):
        raise ValueError('Specify the exact release the local user deferred')
    root, _ = locations(home)
    _, origin = config_origin(home, config)
    value = {'origin': origin, 'release': release, 'until': int(time.time()) + 43200}
    with locked(root):
        atomic_write(root / 'deferred.json', json_bytes(value))
    return value


def status(home):
    root, _ = locations(home)
    value = read_json(root / 'status.json', 65536) if (root / 'status.json').exists() else {}
    return {'enrolled': enrollment(root) is not None, 'installed': installed(root),
            'transition_pending': (root / 'transition.json').exists(), 'last_result': value}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', nargs='?', default='check', choices=('check', 'run', 'enroll', 'apply', 'later', 'status'))
    parser.add_argument('--check-only', action='store_true', help='Metadata check only; never stage or execute candidate code')
    parser.add_argument('--approved-release', help='Exact content hash accepted by the actual local user')
    parser.add_argument('--release', help='Exact release the local user chose to defer')
    parser.add_argument('--config', type=Path, help='Existing machine config; never rewritten')
    args = parser.parse_args()
    if args.check_only and args.command not in ('check', 'run'):
        parser.error('--check-only cannot accompany a mutating command')
    if args.command in ('enroll', 'apply') and not args.approved_release:
        parser.error('Ask the local user Update now or Later, then pass --approved-release')
    if args.command == 'later' and not args.release:
        parser.error('later requires --release')
    if args.command not in ('enroll', 'apply') and args.approved_release:
        parser.error('--approved-release requires enroll or apply')
    config = args.config or (Path(os.environ['AGENT_WORK_CONFIG']) if os.environ.get('AGENT_WORK_CONFIG') else None)
    home = Path.home()
    if args.command in ('check', 'run'):
        result = check(home, config)
    elif args.command == 'status':
        result = status(home)
    elif args.command == 'later':
        result = later(home, args.release, config)
    else:
        result = update(home, args.approved_release, config, enroll=args.command == 'enroll')
    print(json.dumps(result, sort_keys=True))


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, SyntaxError, subprocess.SubprocessError):
        print('Client update stopped; inspect consent, service access, managed files and host permissions. No approval is inferred.', file=sys.stderr)
        sys.exit(1)
