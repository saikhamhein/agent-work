#!/usr/bin/env python3
"""Lightweight, standard-library client for the Agent Work v1 service."""
import argparse
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

CONFIG = Path.home() / '.config/agent-work/client.json'
CLIENT_SOURCE = Path(__file__).resolve()
UPDATE_FILES = frozenset(('agent_work.py', 'client-update.py', 'SKILL.md'))
RELEASE_DIGEST = re.compile(r'[0-9a-f]{64}\Z')


def update_state_json(path, limit=4096):
    """Read bounded local metadata without loading updater or candidate code."""
    if path.is_symlink() or not path.is_file() or path.stat().st_size > limit:
        raise ValueError('Invalid local update metadata')
    with path.open('rb') as handle:
        data = handle.read(limit + 1)
    if len(data) > limit:
        raise ValueError('Local update metadata exceeds limit')
    return json.loads(data)


def client_update_headers(origin, home=None, source=None, now=None):
    """Best-effort notices only; local update state never authorizes installation."""
    root = (home or Path.home()) / '.local/share/agent-work/client-bundles'
    source = source or CLIENT_SOURCE
    now = time.time() if now is None else now
    headers = {}
    try:
        if root.is_symlink() or (root / 'versions').is_symlink():
            raise ValueError('Invalid managed release root')
        enrollment = update_state_json(root / 'enrollment.json')
        if (type(enrollment.get('protocol')) is not int or enrollment['protocol'] != 2 or
                enrollment.get('origin') != origin):
            raise ValueError('Different update origin or protocol')
        directory = source.parent
        release = directory.name
        if (not RELEASE_DIGEST.fullmatch(release) or directory.parent != root / 'versions' or
                directory.is_symlink() or source.name != 'agent_work.py'):
            raise ValueError('Not a managed client generation')
        manifest = update_state_json(directory / 'manifest.json')
        if (set(manifest) != {'protocol', 'release', 'files'} or
                type(manifest['protocol']) is not int or manifest['protocol'] != 2 or
                manifest['release'] != release or not isinstance(manifest['files'], dict) or
                set(manifest['files']) != UPDATE_FILES or
                {p.name for p in directory.iterdir()} != UPDATE_FILES | {'manifest.json'}):
            raise ValueError('Invalid installed release marker')
        canonical, total = '', 0
        for name in sorted(UPDATE_FILES):
            expected = manifest['files'][name]
            path = directory / name
            if (not isinstance(expected, str) or not RELEASE_DIGEST.fullmatch(expected) or
                    path.is_symlink() or not path.is_file() or path.stat().st_size > 2 * 1024 * 1024):
                raise ValueError('Invalid installed file')
            with path.open('rb') as handle:
                data = handle.read(2 * 1024 * 1024 + 1)
            total += len(data)
            if total > 2 * 1024 * 1024 or hashlib.sha256(data).hexdigest() != expected:
                raise ValueError('Installed file hash mismatch')
            canonical += name + '\0' + expected + '\n'
        if hashlib.sha256(canonical.encode()).hexdigest() != release:
            raise ValueError('Installed release identity mismatch')
        headers['X-Agent-Work-Client-Release'] = release
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass  # Broken or legacy metadata must not hide an update offer or block board work.
    try:
        deferred = update_state_json(root / 'deferred.json')
        if (deferred['origin'] == origin and isinstance(deferred['release'], str) and
                RELEASE_DIGEST.fullmatch(deferred['release']) and type(deferred['until']) is int and
                now < deferred['until'] <= now + 12 * 60 * 60):
            headers['X-Agent-Work-Deferred-Release'] = deferred['release']
            headers['X-Agent-Work-Defer-Until'] = str(deferred['until'])
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return headers


class WorkError(Exception):
    def __init__(self, code, message, details=None):
        self.envelope = {'error': {'code': code, 'message': message, 'details': details or {}}}
        super().__init__(message)


class UsageParser(argparse.ArgumentParser):
    def error(self, message):
        raise WorkError('invalid_request', message)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def quote(value):
    return urllib.parse.quote(str(value), safe='')


def redact(value, token):
    if isinstance(value, str):
        return value.replace(token, '[redacted]') if token else value
    if isinstance(value, list):
        return [redact(v, token) for v in value]
    if isinstance(value, dict):
        return {redact(k, token): redact(v, token) for k, v in value.items()}
    return value


class API:
    def __init__(self, path, session_id=None):
        try:
            path = Path(path)
            if stat.S_IMODE(path.stat().st_mode) & 0o077:
                raise WorkError('configuration_error', 'Client config must be private (chmod 600).')
            self.settings = json.loads(path.read_text(encoding='utf-8'))
            if set(self.settings) - {'url', 'token', 'machine', 'project_id'}:
                raise ValueError()
            self.url = self.settings['url'].rstrip('/')
            self.token = self.settings['token']
            self.machine = self.settings['machine']
            if not all(isinstance(v, str) and v.strip() for v in
                       (self.url, self.token, self.machine)):
                raise ValueError()
            parsed = urllib.parse.urlsplit(self.url)
            if (parsed.scheme not in ('http', 'https') or not parsed.hostname or
                    parsed.username or parsed.password or parsed.query or parsed.fragment or
                    parsed.path not in ('', '/')):
                raise ValueError()
            parsed.port  # Validate malformed ports before attempting a request.
            if any(c.isspace() for c in self.token):
                raise ValueError()
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            raise WorkError('configuration_error', 'Read a valid private agent-work config with url, token and machine.') from None
        self.session_id = session_id if session_id is not None else os.environ.get('AGENT_WORK_SESSION_ID')
        if self.session_id is not None and (not isinstance(self.session_id, str) or
                not self.session_id or any(c.isspace() or ord(c) < 33 or ord(c) > 126 for c in self.session_id)):
            raise WorkError('invalid_request', 'Select a nonempty session ID without whitespace or control characters.')
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())

    def require_session(self):
        if self.session_id is None:
            raise WorkError('session_required', 'Register this chat with session register --provider PROVIDER [--native-chat-id CHAT_ID], then select the returned ID with --session-id ID or AGENT_WORK_SESSION_ID.')

    def call(self, method, path, body=None, key=None):
        headers = {'Authorization': 'Bearer ' + self.token, 'Accept': 'application/json'}
        headers.update(client_update_headers(self.url))
        if path != '/health':
            self.require_session()
        if self.session_id is not None:
            headers['X-Agent-Session'] = self.session_id
        if body is not None:
            headers['Content-Type'] = 'application/json'
        if method == 'POST':
            if not key or len(key) > 128 or not key.strip() or any(ord(c) < 32 or ord(c) > 126 for c in key):
                raise WorkError('invalid_request', 'Idempotency key must contain 1–128 printable ASCII characters.')
            headers['Idempotency-Key'] = key
        request = urllib.request.Request(self.url + '/v1' + path, method=method,
            headers=headers, data=None if body is None else json.dumps(body).encode('utf-8'))

        def ambiguous_details():
            if method != 'POST':
                return {}
            # Capture the actual serialized request, including any fetched revision.
            # This is an error diagnostic only: nothing is queued or saved locally.
            original = {'idempotency_key': key, 'request': {
                'method': method, 'path': '/v1' + path, 'session_id': self.session_id,
                'body': json.loads(request.data) if request.data is not None else None}}
            safe = redact(original, self.token)
            if safe != original:
                safe['request_redacted'] = True
            return safe

        try:
            with self.opener.open(request, timeout=30) as response:
                data = redact(json.load(response), self.token)
                if not isinstance(data, dict):
                    raise ValueError()
                return data
        except urllib.error.HTTPError as error:
            try:
                data = redact(json.load(error), self.token)
                item = data['error']
                if not isinstance(item['code'], str) or not isinstance(item['message'], str) or not isinstance(item.get('details', {}), dict):
                    raise ValueError()
            except (ValueError, KeyError, TypeError):
                raise WorkError('invalid_response', f'Service returned HTTP {error.code} without a valid error envelope.', ambiguous_details()) from None
            raise WorkError(item['code'], item['message'], item.get('details', {})) from None
        except (urllib.error.URLError, OSError, TimeoutError, http.client.HTTPException):
            raise WorkError('service_unavailable', 'Agent Work service unavailable; no local work queued. Mutation outcome may be unknown; inspect context before retrying the identical request with its original key.', ambiguous_details()) from None
        except (ValueError, UnicodeError):
            raise WorkError('invalid_response', 'Service returned invalid JSON.', ambiguous_details()) from None

    def identity(self):
        current = self.call('GET', '/sessions/me')
        if current.get('id') != self.session_id or current.get('machine') != self.machine:
            raise WorkError('identity_mismatch', 'Selected session ID/machine differs from the registered session.')
        return current


def checkout_root(path, shared=True):
    """Find the main checkout through Git's common directory, including linked worktrees."""
    resolved = str(Path(path).expanduser().resolve())
    if not Path(resolved).is_dir():
        raise WorkError('invalid_request', 'Checkout path must be an existing directory.')
    try:
        result = subprocess.run(['git', '-C', resolved, 'rev-parse', '--show-toplevel'],
                                capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return resolved
    if result.returncode != 0:
        return resolved
    root = str(Path(result.stdout.strip()).resolve())
    if not shared:
        return root
    try:
        common = subprocess.run(['git', '-C', root, 'rev-parse', '--git-common-dir'],
                                capture_output=True, text=True, timeout=5)
        if common.returncode != 0:
            return root
        common_path = (Path(root) / common.stdout.strip()).resolve()
        worktrees = subprocess.run(['git', '--git-dir', str(common_path),
                                   'worktree', 'list', '--porcelain', '-z'],
                                  capture_output=True, text=True, timeout=5)
        # Git lists the main checkout first. A bare main repository has no
        # checkout, so its common directory itself is the stable mapping key.
        if worktrees.returncode == 0:
            first = worktrees.stdout.split('\0\0', 1)[0].split('\0')
            if 'bare' in first:
                return str(common_path)
            if first[0].startswith('worktree '):
                return str(Path(first[0][len('worktree '):]).resolve())
    except (OSError, subprocess.SubprocessError):
        pass
    return root


def mapping_candidates(local, shared):
    yield from dict.fromkeys((local, shared))
    # A submodule's first worktree record can point at its separate Git
    # directory. Before shared mapping keys, clients mapped its checkout.
    metadata = Path(shared)
    if (metadata / 'HEAD').is_file() and (metadata / 'config').is_file():
        try:
            setting = subprocess.run(['git', '--git-dir', shared, 'config', '--local',
                                      '--path', '--get', 'core.worktree'],
                                     capture_output=True, text=True, timeout=5)
        except (OSError, subprocess.SubprocessError):
            return
        if setting.returncode == 0 and setting.stdout.rstrip('\n'):
            main = str((metadata / setting.stdout.rstrip('\n')).resolve())
            if main not in (local, shared):
                yield main


def resolve_project(api, path):
    local = checkout_root(path, shared=False)
    shared = checkout_root(path)
    for root in mapping_candidates(local, shared):
        query = urllib.parse.urlencode({'machine': api.machine, 'path': root})
        try:
            return api.call('GET', '/projects/resolve?' + query)
        except WorkError as error:
            if error.envelope['error']['code'] != 'not_found':
                raise
    raise WorkError('not_found',
                    "This checkout isn't mapped to a project. Run agent-work project list to find its ID, "
                    "then run agent-work project map --project ID or pass --project ID for this command.",
                    {'machine': api.machine, 'path': local, 'shared_path': shared})


def globals_for(parser, defaults=False):
    opts = {} if defaults else {'default': argparse.SUPPRESS}
    parser.add_argument('--config', type=Path, help='Client config path (overrides AGENT_WORK_CONFIG)',
                        default=(os.environ.get('AGENT_WORK_CONFIG') or CONFIG) if defaults else argparse.SUPPRESS)
    parser.add_argument('--json', action='store_true', **opts)
    parser.add_argument('--project', help='Stable project ID; otherwise resolve this checkout mapping', **opts)
    parser.add_argument('--session-id', help='Chat session ID; overrides AGENT_WORK_SESSION_ID', **opts)


# Fields map directly to the minimal API. [] denotes repeatable string flags.
SCHEMAS = {
    'project create': ('name',), 'project map': ('checkout_path',),
    'session register': ('provider', 'native_chat_id'),
    'task create': ('title', 'description', 'paths[]', 'resources[]', 'stale_after_seconds', 'workspace'),
    'claim': ('workspace', 'stale_after_seconds', 'paths[]', 'resources[]'),
    'checkpoint': ('summary', 'blocker', 'workspace', 'stale_after_seconds', 'paths[]', 'resources[]'),
    'cancel': ('reason',),
    'release': ('reason',), 'complete': ('summary',), 'takeover': ('reason', 'workspace'),
    'feedback create': ('title', 'description', 'category', 'source_project_id'),
    'feedback comment': ('text',), 'feedback vote': (),
    'feedback update': ('reason', 'status', 'duplicate_of', 'implementation_task_id', 'implementation_ref'),
}
REQUIRED = {'project create': 'name', 'session register': 'provider',
            'task create': 'title', 'checkpoint': 'summary', 'release': 'reason',
            'complete': 'summary', 'takeover': 'reason', 'cancel': 'reason'}
REQUIRED.update({'feedback create': 'title', 'feedback comment': 'text', 'feedback update': 'reason'})
CREATIONS = ('project create', 'session register', 'task create', 'feedback create',
             'feedback comment', 'feedback vote')
FEEDBACK_STATUSES = ('open', 'accepted', 'implemented', 'declined', 'duplicate')
FEEDBACK_CATEGORIES = ('bug', 'improvement', 'docs')
TASK_ACTIONS = ('claim', 'checkpoint', 'release', 'complete', 'takeover', 'cancel')
# `done` is `complete` under a name Bash does not treat as a builtin.
ALIASES = {'done': 'complete'}


def scope_values(value):
    """Each flag accepts a literal name or a JSON array of names."""
    if not value.lstrip().startswith('['):
        return [value]
    try:
        names = json.loads(value)
    except ValueError:
        if value.lstrip()[1:].lstrip().startswith('"'):
            raise argparse.ArgumentTypeError('Expected a JSON array of strings. Use --file for a literal name.') from None
        return [value]  # Brackets may be part of a file or resource name.
    if not all(isinstance(name, str) for name in names):
        raise argparse.ArgumentTypeError('Expected a JSON array of strings. Use --file for a literal name.')
    return names


def parser():
    root = UsageParser(description=__doc__)
    globals_for(root, True)
    commands = root.add_subparsers(dest='command', required=True)
    leaves = {}
    for name, actions in {'project': ('create', 'list', 'show', 'map', 'resolve'),
                          'session': ('register', 'show'), 'task': ('create', 'show'),
                          'feedback': ('list', 'search', 'show', 'create', 'comment',
                                       'comments', 'vote', 'update', 'events')}.items():
        family = commands.add_parser(name)
        globals_for(family)
        subs = family.add_subparsers(dest='action', required=True)
        for action in actions:
            leaves[name + ' ' + action] = subs.add_parser(action)
    for name in ('context', 'status', 'summary', 'events', *TASK_ACTIONS):
        leaves[name] = commands.add_parser(name)
    for alias, name in ALIASES.items():
        leaves[alias] = commands.add_parser(alias, description=f'Same as {name}.')
    for alias, leaf in leaves.items():
        name = ALIASES.get(alias, alias)
        globals_for(leaf)
        leaf.set_defaults(operation=name)
        if name in SCHEMAS:
            leaf.add_argument('--file', help='JSON object file, or - for stdin')
            leaf.add_argument('--idempotency-key')
            leaf.add_argument('--expected-revision', type=int)
            for spec in SCHEMAS[name]:
                field = spec.removesuffix('[]')
                flags = ['--' + field.replace('_', '-')]
                if (name, field) == ('checkpoint', 'summary'):
                    flags.append('--progress')
                elif (name, field) == ('release', 'reason'):
                    flags.append('--summary')
                options = {}
                if spec.endswith('[]'):
                    options = {'action': 'extend', 'type': scope_values,
                               'help': 'Repeat for each name or pass a JSON array of strings.'}
                elif field == 'stale_after_seconds':
                    options = {'type': int}
                elif field == 'workspace':
                    options = {'help': 'Optional handoff note, such as host and checkout path or a shared artifact link.'}
                leaf.add_argument(*flags, default=argparse.SUPPRESS, **options)
        if name in TASK_ACTIONS or name == 'task show':
            leaf.add_argument('task_id')
        if name in ('project map', 'project resolve'):
            leaf.add_argument('--path', default='.', help='Checkout or directory within it')
        if name == 'status':
            selection = leaf.add_mutually_exclusive_group()
            selection.add_argument('--task', dest='task_id')
            selection.add_argument('--status', choices=('open', 'working', 'done', 'cancelled'), dest='status_filter')
            selection.add_argument('--active', action='store_true', help='Show all open and working tasks; omit terminal history')
        if name == 'context':
            leaf.add_argument('--active', action='store_true', help='Show all open and working tasks; omit terminal history')
        if name == 'events':
            leaf.add_argument('--after', type=int, default=0)
            leaf.add_argument('--limit', type=int, default=100)
            leaf.add_argument('--task', dest='task_id')
        if name.startswith('feedback '):
            action = name.split()[1]
            if action in ('show', 'comment', 'comments', 'vote', 'update', 'events'):
                leaf.add_argument('feedback_id')
            if action in ('list', 'search', 'comments', 'events'):
                leaf.add_argument('--after', type=int, default=0)
                leaf.add_argument('--limit', type=int, default=50)
            if action in ('list', 'search'):
                leaf.add_argument('query' if action == 'search' else '--query')
                leaf.add_argument('--status', choices=FEEDBACK_STATUSES)
                leaf.add_argument('--category', choices=FEEDBACK_CATEGORIES)
            if action == 'create':
                mode = leaf.add_mutually_exclusive_group(required=True)
                mode.add_argument('--search-query',
                                  help='Search broad symptoms before creating; required for new reports even with --file.')
                mode.add_argument('--retry', action='store_true',
                                  help='Explicit exact replay: requires original --file body and --idempotency-key; no field overrides.')
                leaf.add_argument('--distinct-reason',
                                  help='Explain why this differs from search candidates; saved in description.')
    return root


def input_body(args):
    if args.operation == 'feedback create' and args.retry:
        if not args.file or not args.idempotency_key:
            raise WorkError('invalid_request', '--retry requires the original --file body and --idempotency-key.')
        if (args.distinct_reason is not None or args.expected_revision is not None or
                any(hasattr(args, field) for field in SCHEMAS['feedback create'])):
            raise WorkError('invalid_request', '--retry does not accept body field flags, --distinct-reason, or --expected-revision; replay the original file unchanged.')
    body = {}
    if args.file:
        try:
            body = json.loads(sys.stdin.read() if args.file == '-' else Path(args.file).read_text(encoding='utf-8'))
        except (OSError, ValueError):
            raise WorkError('invalid_request', 'Read a valid JSON object from --file.') from None
        if not isinstance(body, dict):
            raise WorkError('invalid_request', '--file must contain a JSON object.')
    allowed = {s.removesuffix('[]') for s in SCHEMAS[args.operation]} | {'expected_revision'}
    if args.operation in ('session register', 'project map'):
        allowed.add('machine')
    if set(body) - allowed:
        raise WorkError('invalid_request', 'Unknown JSON input fields.', {'fields': sorted(set(body) - allowed)})
    for spec in SCHEMAS[args.operation]:
        field = spec.removesuffix('[]')
        if hasattr(args, field):
            body[field] = getattr(args, field)
    if args.expected_revision is not None:
        body['expected_revision'] = args.expected_revision
    required = REQUIRED.get(args.operation)
    if required and (not isinstance(body.get(required), str) or not body[required].strip()):
        raise WorkError('invalid_request', f'{args.operation} requires nonempty {required} (flag or --file).')
    if 'expected_revision' in body and (type(body['expected_revision']) is not int or body['expected_revision'] < 1):
        raise WorkError('invalid_request', 'expected_revision must be a positive integer.')
    if args.operation in CREATIONS and 'expected_revision' in body:
        raise WorkError('invalid_request', 'Creation does not accept expected_revision.')
    if 'stale_after_seconds' in body and (type(body['stale_after_seconds']) is not int or
            not 1 <= body['stale_after_seconds'] <= 9223372036854775807):
        raise WorkError('invalid_request', 'stale_after_seconds must be a positive 64-bit integer.')
    if args.operation.startswith('feedback '):
        validate_feedback_body(args, body)
    return body


def feedback_text(value, field, limit, nullable=False):
    if nullable and value is None:
        return
    if not isinstance(value, str) or not value.strip() or '\x00' in value or len(value) > limit:
        raise WorkError('invalid_request', f'{field} must be nonempty text without NUL, at most {limit} characters.')


def validate_feedback_body(args, body):
    limits = {'title': 200, 'description': 16000, 'text': 16000, 'reason': 16000,
              'implementation_ref': 2000, 'source_project_id': 256,
              'duplicate_of': 256, 'implementation_task_id': 256}
    nullable = {'implementation_ref', 'source_project_id', 'duplicate_of', 'implementation_task_id'}
    if args.operation == 'feedback create':
        feedback_text(body.get('description'), 'description', 16000)
        if not args.retry:
            feedback_text(args.search_query, 'search-query', 16000)
        if args.distinct_reason is not None:
            feedback_text(args.distinct_reason, 'distinct-reason', 16000)
    for field, limit in limits.items():
        if field in body:
            feedback_text(body[field], field, limit, field in nullable)
    for field, choices in (('category', FEEDBACK_CATEGORIES), ('status', FEEDBACK_STATUSES)):
        if field in body and body[field] not in choices:
            raise WorkError('invalid_request', f'{field} must be one of: {", ".join(choices)}.')


def feedback_search(api, query):
    try:
        return api.call('GET', '/feedback?' + urllib.parse.urlencode(query))
    except WorkError as error:
        if error.envelope['error']['code'] == 'not_found':
            raise WorkError('feedback_unavailable',
                            'This service does not expose feedback. Ask the operator to upgrade the service '
                            'and explicitly migrate its database; no feedback was queued locally.') from None
        raise


def execute_feedback(api, args, body):
    action = args.operation.split()[1]
    if action in ('list', 'search', 'comments', 'events'):
        maximum = 500 if action == 'events' else 100
        if args.after < 0 or not 1 <= args.limit <= maximum:
            raise WorkError('invalid_request', f'Feedback {action} requires after >=0 and limit in 1..{maximum}.')
        query = {'after': args.after, 'limit': args.limit}
        if action in ('list', 'search'):
            if args.query is not None:
                if len(args.query) > 16000 or '\x00' in args.query:
                    raise WorkError('invalid_request', 'Feedback query must contain at most 16000 characters without NUL.')
                query['q'] = args.query
            for field in ('status', 'category'):
                if getattr(args, field) is not None:
                    query[field] = getattr(args, field)
            return feedback_search(api, query)
        path = '/feedback/' + quote(args.feedback_id) + '/' + action
        return api.call('GET', path + '?' + urllib.parse.urlencode(query))
    if action == 'create':
        if args.retry:
            # This is a deliberate replay of a prior preflighted request, not a
            # new report. Searching again could find the original committed POST.
            return api.call('POST', '/feedback', body, args.idempotency_key)
        candidates = feedback_search(api, {'q': args.search_query, 'after': 0, 'limit': 100})
        if (not isinstance(candidates.get('items'), list) or
                any(not isinstance(item, dict) or not isinstance(item.get('id'), str) or
                    not isinstance(item.get('status'), str) for item in candidates['items'])):
            raise WorkError('invalid_response', 'Feedback search returned no valid candidate list; nothing created.')
        if candidates['items'] and args.distinct_reason is None:
            guidance = [{field: item.get(field) for field in ('id', 'title', 'status', 'duplicate_of')}
                        for item in candidates['items']]
            raise WorkError('feedback_candidates',
                            'Inspect candidates with feedback show ID and feedback comments ID. '
                            'For the same issue, use feedback comment ID --text TEXT and/or feedback vote ID '
                            '(use duplicate_of for duplicates). For a different issue, provide --distinct-reason TEXT.',
                            {'candidates': guidance, 'next_after': candidates.get('next_after'),
                             'search_query': args.search_query})
        if args.distinct_reason is not None:
            note = '\n\nDistinct from search candidates: ' + args.distinct_reason
            # Preserve an exact retry from the reported request body.
            if not body['description'].endswith(note):
                body['description'] += note
            feedback_text(body['description'], 'description including distinctness reason', 16000)
        path = '/feedback'
    else:
        path = '/feedback/' + quote(args.feedback_id)
        if action == 'show':
            return api.call('GET', path)
        if action == 'update':
            ensure_revision(api, body, path)
        path += '/' + ('comments' if action == 'comment' else action)
    return api.call('POST', path, body, args.idempotency_key or str(uuid.uuid4()))


def project_id(api, args):
    selected = args.project or api.settings.get('project_id')
    if selected:
        return selected
    return resolve_project(api, '.')['id']


def ensure_revision(api, body, path):
    if 'expected_revision' not in body:
        body['expected_revision'] = api.call('GET', path)['revision']


def execute(args):
    body = input_body(args) if args.operation in SCHEMAS else None
    api = API(args.config, args.session_id)
    op = args.operation
    if body is not None and op in ('session register', 'project map'):
        if 'machine' in body and body['machine'] != api.machine:
            raise WorkError('identity_mismatch', 'Machine must match the machine config.')
        body['machine'] = api.machine
    if op == 'session register':
        body.setdefault('native_chat_id', None)
        if api.session_id is None:
            if body['native_chat_id'] is not None:
                name = 'agent-work:' + json.dumps([api.machine, body['provider'], body['native_chat_id']],
                                                 ensure_ascii=False, separators=(',', ':'))
                api.session_id = str(uuid.uuid5(uuid.NAMESPACE_URL, name))
            else:
                api.session_id = str(uuid.uuid4())
        result = api.call('POST', '/sessions', body, args.idempotency_key or str(uuid.uuid4()))
        if result.get('id') != api.session_id or result.get('machine') != api.machine:
            raise WorkError('identity_mismatch', 'Registered identity differs from the selected/generated session ID or machine.')
        return result
    me = api.identity()
    if op.startswith('feedback '):
        return execute_feedback(api, args, body)
    if op == 'session show':
        return me
    if op == 'project list':
        return api.call('GET', '/projects')
    if op == 'summary':
        if args.project:
            raise WorkError('invalid_request', 'summary covers every project. Use status --project ID for one project.')
        return api.call('GET', '/summary')
    if op == 'project resolve':
        return resolve_project(api, args.path)
    if op == 'project create':
        path = '/projects'
    elif op in TASK_ACTIONS:
        base = '/tasks/' + quote(args.task_id)
        ensure_revision(api, body, base)
        path = base + '/' + op
    elif op == 'task show' or (op == 'status' and args.task_id):
        result = api.call('GET', '/tasks/' + quote(args.task_id))
        if args.json:
            return result
        context = api.call('GET', '/projects/' + quote(result['project_id']) + '/context')
        return dict(context, tasks=[task for task in context['tasks'] if task['id'] == args.task_id])
    else:
        base = '/projects/' + quote(project_id(api, args))
        if op == 'project map':
            body['checkout_path'] = checkout_root(body.get('checkout_path', args.path))
            ensure_revision(api, body, base)
            path = base + '/mappings'
        elif op == 'events':
            if args.after < 0 or not 1 <= args.limit <= 500:
                raise WorkError('invalid_request', 'Events requires after >=0 and limit in 1..500.')
            query = {'after': args.after, 'limit': args.limit}
            if args.task_id:
                query['task_id'] = args.task_id
            path = base + '/events?' + urllib.parse.urlencode(query)
        elif op in ('context', 'status') and args.active:
            result = api.call('GET', base + '/' + op + '?view=active')
            if result.get('view') != 'active':
                raise WorkError('upgrade_required', 'This server does not confirm active context support. Upgrade the server or omit --active for full history.')
            return result
        elif op == 'status' and args.status_filter:
            path = base + '/tasks?' + urllib.parse.urlencode({'status': args.status_filter})
            if args.json:
                return api.call('GET', path)
            context = api.call('GET', base + '/context')
            return dict(context, tasks=[task for task in context['tasks'] if task['status'] == args.status_filter])
        else:
            path = base + {'project show': '', 'context': '/context', 'status': '/status',
                           'task create': '/tasks'}[op]
    return api.call('GET', path) if body is None else api.call(
        'POST', path, body, args.idempotency_key or str(uuid.uuid4()))


def task_lines(task, sessions=None):
    owner_id = task.get('owner_session_id')
    owner = (sessions or {}).get(owner_id)
    identity = ('unowned' if owner_id is None else owner_id)
    if owner:
        identity += f" ({owner['provider']} / {owner['machine']} / chat={owner.get('native_chat_id') or '-'})"
    terminal = task['status'] in ('done', 'cancelled')
    owner_label = 'completed by' if task['status'] == 'done' else 'owner'
    scope_label = 'recorded ' if terminal else ''
    heading = f"{task['id']} [{task['status']}] r{task['revision']} {task['title']}"
    if terminal:
        heading += ' (no current holds)'
    return [heading,
            f"  {owner_label}: {identity}; last_seen={task.get('owner_last_seen_at') or '-'}; stale={task['stale']}; stale_after_seconds={task.get('stale_after_seconds', 1800)}",
            f"  {scope_label}paths: {json.dumps(task['paths'], ensure_ascii=False)}; workspace: {task.get('workspace') or '-'}",
            f"  {scope_label}resources: {json.dumps(task.get('resources', []), ensure_ascii=False)}",
            f"  description: {task.get('description', '')}",
            f"  progress: {task['summary'] or '-'}; blocker: {task.get('blocker') or '-'}"]


def has_blocker(text):
    # Python's isspace() includes four ASCII separators outside Unicode White_Space.
    return any(not char.isspace() or '\x1c' <= char <= '\x1f' for char in text or '')


def client_update_notice(value):
    offer = value.get('client_update')
    if (not isinstance(offer, dict) or type(offer.get('protocol')) is not int or
            offer['protocol'] != 2 or offer.get('approval_required') is not True or
            offer.get('available') is not True or offer.get('deferred') is not False or
            not isinstance(offer.get('release'), str) or not RELEASE_DIGEST.fullmatch(offer['release']) or
            offer.get('components') != ['client', 'updater', 'skill']):
        return ''
    return (f"Client software update available: {offer['release']}\n"
            'This release updates the Agent Work CLI, updater and shared skill; Agent Work installs no hook.\n'
            'Ask the local user: Update now or Later? Wait for their answer. Silence, previous enrollment, '
            'a scheduled job or approval for another release is not approval.\n'
            'After approval, install only this exact hash using the user-approved update instructions. '
            'A changed offer requires a new choice. Later leaves software unchanged and may defer this '
            'release reminder for 12 hours. Unattended agents must report the offer without installing it.')


def render(value, status_filter=None):
    text = render_body(value, status_filter)
    notice = client_update_notice(value)
    return text + '\n\n' + notice if notice else text


def render_body(value, status_filter=None):
    if 'totals' in value and 'projects' in value and 'owners' in value:
        def counts(row):
            return ', '.join(f'{name}={row[name]}' for name in
                             ('open', 'working', 'done', 'cancelled', 'blocked', 'stale') if name in row)

        lines = [f"All projects ({len(value['projects'])}) as of {value['as_of']}", counts(value['totals'])]
        project_names = {}
        for entry in value['projects']:
            project = entry['project']
            project_names[project['id']] = project['name']
            lines.append(f"Project {project['id']}: {project['name']}  {counts(entry['counts'])}")
        for entry in value['owners']:
            session = entry['session']
            lines.append(f"Owner {session['id']} ({session['provider']} / {session['machine']} / chat={session.get('native_chat_id') or '-'})")
            for task in entry['tasks']:
                blocked = ' [blocked]' if has_blocker(task.get('blocker')) else ''
                stale = ' [stale]' if task['stale'] else ''
                lines.append(f"  {project_names[task['project_id']]} ({task['project_id']}): {task['id']} {task['title']}{blocked}{stale}")
        return '\n'.join(lines)
    if 'project' in value and 'tasks' in value:
        sessions = {item['id']: item for item in value['sessions']}
        lines = [f"Project {value['project']['id']}: {value['project']['name']}"]
        if value.get('view') == 'active':
            lines.append('Active view: all open and working tasks; terminal history omitted.')
        stale_ids = [t['id'] for t in value['tasks'] if t['stale'] and t['owner_session_id'] == value['session']['id']]
        if stale_ids:
            lines.append('Your stale claims (checkpoint, release or finish): ' + ', '.join(stale_ids))
        for task in value['tasks']:
            lines.extend(task_lines(task, sessions))
        if not value['tasks']:
            lines.append(f'(no {status_filter} tasks)' if status_filter else '(no tasks)')
        lines.append(f"latest_event_id: {value['latest_event_id']}")
        return '\n'.join(lines)
    if 'status' in value and 'owner_session_id' in value:
        return '\n'.join(task_lines(value))
    if 'category' in value and 'support_count' in value:
        canonical = f"; canonical={value['duplicate_of']}" if value.get('duplicate_of') else ''
        return (f"{value['id']} [{value['status']}/{value['category']}] r{value['revision']} {value['title']}\n"
                f"  support={value['support_count']}; comments={value['comment_count']}{canonical}\n"
                f"  {value['description']}\n"
                f"  implementation task: {value.get('implementation_task_id') or '-'}; ref: {value.get('implementation_ref') or '-'}\n"
                f"  resolution: {value.get('resolution') or '-'}")
    if 'items' in value:
        parts = [('\n'.join(render(item).splitlines()[:2]) if 'category' in item and
                  'support_count' in item else render(item)) for item in value['items']]
        if value.get('next_after') is not None:
            parts.append(f"next_after: {value['next_after']}")
        return '\n'.join(parts) or '(none)'
    return json.dumps(value, ensure_ascii=False, indent=2)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    json_mode = '--json' in argv
    try:
        args = parser().parse_args(argv)
        value = execute(args)
        print(json.dumps(value, ensure_ascii=False) if args.json else render(value, getattr(args, 'status_filter', None)))
        return 0
    except WorkError as error:
        if json_mode:
            print(json.dumps(error.envelope, ensure_ascii=False))
        else:
            item = error.envelope['error']
            print(f"Error [{item['code']}]: {item['message']}", file=sys.stderr)
            if item['details']:
                print(json.dumps(item['details'], ensure_ascii=False), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        error = WorkError('interrupted', 'Command interrupted; inspect context before resuming work.')
        print(json.dumps(error.envelope) if json_mode else str(error), file=sys.stdout if json_mode else sys.stderr)
        return 130
    except (OSError, ValueError, KeyError, TypeError):
        error = WorkError('client_error', 'Client could not process local input or service response.')
        print(json.dumps(error.envelope) if json_mode else str(error), file=sys.stdout if json_mode else sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
