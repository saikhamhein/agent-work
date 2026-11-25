#!/usr/bin/env python3
"""Lightweight, standard-library client for the Agent Work v1 service."""
import argparse
import http.client
import json
import math
import os
from pathlib import Path
import signal
import stat
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid

CONFIG = Path.home() / '.config/agent-work/client.json'


class WorkError(Exception):
    def __init__(self, code, message, details=None):
        self.envelope = {'error': {'code': code, 'message': message, 'details': details or {}}}
        super().__init__(message)


class RunInterrupted(WorkError):
    def __init__(self, signum):
        super().__init__('interrupted', 'Wrapper interrupted; child process group stopped. Inspect context before resuming.',
                         {'signal': signum})
        self.exit_code = 128 + signum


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
    def __init__(self, path):
        try:
            path = Path(path)
            if stat.S_IMODE(path.stat().st_mode) & 0o077:
                raise WorkError('configuration_error', 'Client config must be private (chmod 600).')
            self.settings = json.loads(path.read_text(encoding='utf-8'))
            self.url = self.settings['url'].rstrip('/')
            self.token = self.settings['token']
            self.session_id = self.settings['session_id']
            self.machine = self.settings['machine']
            if not all(isinstance(v, str) and v.strip() for v in
                       (self.url, self.token, self.session_id, self.machine)):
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
            raise WorkError('configuration_error', 'Read a valid private agent-work config with url, token, session_id and machine.') from None
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())

    def call(self, method, path, body=None, key=None):
        headers = {'Authorization': 'Bearer ' + self.token, 'Accept': 'application/json'}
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
                'method': method, 'path': '/v1' + path,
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
            raise WorkError('identity_mismatch', 'Config session_id/machine differs from the credential-bound registered session.')
        return current


def checkout_root(path):
    """Resolve this checkout's root, never the common Git directory or a remote name."""
    resolved = str(Path(path).expanduser().resolve())
    if not Path(resolved).is_dir():
        raise WorkError('invalid_request', 'Checkout path must be an existing directory.')
    try:
        result = subprocess.run(['git', '-C', resolved, 'rev-parse', '--show-toplevel'],
                                capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return resolved
    return str(Path(result.stdout.strip()).resolve()) if result.returncode == 0 else resolved


def globals_for(parser, defaults=False):
    opts = {} if defaults else {'default': argparse.SUPPRESS}
    parser.add_argument('--config', type=Path, **({'default': CONFIG} if defaults else opts))
    parser.add_argument('--json', action='store_true', **opts)
    parser.add_argument('--project', help='Stable project ID; otherwise resolve this checkout mapping', **opts)


# field name -> scalar, integer, or repeatable string list; --file accepts the same JSON fields.
SCHEMAS = {
    'project create': ('name',), 'project map': ('checkout_path',),
    'session register': ('provider', 'native_chat_id'),
    'plan propose': ('title', 'scope', 'acceptance_criteria[]', 'tasks:json'),
    'plan add-task': ('scope_basis', 'title', 'purpose', 'acceptance_criteria[]', 'declared_scope', 'priority:int', 'dependencies[]', 'resources:json'),
    'approve': ('message_ref',),
    'claim': ('workspace:json',), 'renew': ('lease_id',),
    'checkpoint': ('lease_id', 'summary', 'decisions[]', 'next_steps[]', 'evidence[]', 'current_commit'),
    'handoff': ('lease_id', 'summary', 'decisions[]', 'next_steps[]', 'evidence[]'),
    'block': ('lease_id', 'reason'), 'unblock': ('lease_id', 'blocker_id', 'reason'),
    'dependencies': ('dependencies[]', 'reason'), 'comment': ('message', 'reply_to_event_id:int'),
    'submit': ('lease_id', 'commit', 'evidence[]'), 'review claim': ('commit',),
    'review approve': ('lease_id', 'commit', 'summary', 'evidence[]'),
    'review changes': ('lease_id', 'commit', 'summary', 'evidence[]'),
    'integrate': ('commit', 'validation_evidence[]', 'authorization_ref'),
    'complete': ('lease_id', 'reviewed_commit', 'resulting_commit', 'evidence[]'),
    'recover': ('action', 'reason', 'inspection_evidence[]', 'target_session_id', 'workspace:json'),
    'cancel': ('reason', 'inspection_evidence[]'),
}
REQUIRED = {
    'project create': ('name',), 'session register': ('provider',),
    'plan propose': ('title', 'scope', 'acceptance_criteria', 'tasks'),
    'plan add-task': ('scope_basis', 'title', 'purpose', 'acceptance_criteria', 'declared_scope'),
    'approve': ('message_ref',), 'claim': ('workspace',), 'renew': ('lease_id',),
    'checkpoint': ('lease_id', 'summary', 'current_commit'), 'handoff': ('lease_id', 'summary'),
    'block': ('reason',), 'unblock': ('blocker_id', 'reason'), 'dependencies': ('dependencies', 'reason'),
    'comment': ('message',), 'submit': ('lease_id', 'commit', 'evidence'), 'review claim': ('commit',),
    'review approve': ('lease_id', 'commit', 'summary', 'evidence'),
    'review changes': ('lease_id', 'commit', 'summary', 'evidence'),
    'integrate': ('commit', 'validation_evidence', 'authorization_ref'),
    'complete': ('lease_id', 'reviewed_commit', 'resulting_commit', 'evidence'),
    'recover': ('action', 'reason', 'inspection_evidence'), 'cancel': ('reason', 'inspection_evidence'),
}


def parser():
    root = UsageParser(description=__doc__)
    globals_for(root, True)
    commands = root.add_subparsers(dest='command', required=True)
    families = {'project': ('create', 'list', 'show', 'map', 'resolve'),
                'session': ('register', 'show'), 'plan': ('propose', 'list', 'show', 'add-task'),
                'review': ('claim', 'approve', 'changes')}
    leaves = {}
    for name, actions in families.items():
        family = commands.add_parser(name)
        globals_for(family)
        subs = family.add_subparsers(dest='subcommand', required=True)
        for action in actions:
            leaves[name + ' ' + action] = subs.add_parser(action)
    for name in ('context', 'approve', 'ready', 'claim', 'renew', 'checkpoint', 'block', 'unblock',
                 'dependencies', 'handoff', 'comment', 'submit', 'integrate', 'complete', 'status',
                 'events', 'recover', 'cancel', 'run'):
        leaves[name] = commands.add_parser(name)
    for name, leaf in leaves.items():
        globals_for(leaf)
        leaf.set_defaults(operation=name)
        if name in SCHEMAS:
            leaf.add_argument('--file', help='JSON object file, or - for stdin')
            leaf.add_argument('--idempotency-key', default=None)
            leaf.add_argument('--expected-revision', type=int)
            for spec in SCHEMAS[name]:
                field = spec.split(':')[0].removesuffix('[]')
                opts = {'default': None}
                if spec.endswith('[]'):
                    opts['action'] = 'append'
                elif spec.endswith(':int'):
                    opts['type'] = int
                leaf.add_argument('--' + field.replace('_', '-'), **opts)
        if name in ('approve', 'plan show', 'plan add-task'):
            leaf.add_argument('plan_id')
        elif name in SCHEMAS and name not in ('project create', 'project map', 'session register', 'plan propose'):
            leaf.add_argument('task_id')
        if name in ('project map', 'project resolve'):
            leaf.add_argument('--path', help='Local checkout or any directory within it', default='.')
        if name == 'status':
            leaf.add_argument('--task', dest='task_id')
            leaf.add_argument('--stage', help='List project tasks in one stage')
        if name == 'events':
            leaf.add_argument('--after', type=int, default=0)
            leaf.add_argument('--limit', type=int, default=100)
            leaf.add_argument('--task', dest='task_id')
        if name == 'run':
            leaf.add_argument('--task', dest='task_id', required=True)
            leaf.add_argument('--interval', type=float, default=240, help='Renew interval, >0 and <=300 seconds')
            leaf.add_argument('argv', nargs=argparse.REMAINDER)
    return root


def input_body(args):
    body = {}
    if args.file:
        try:
            body = json.loads(sys.stdin.read() if args.file == '-' else Path(args.file).read_text(encoding='utf-8'))
        except (OSError, ValueError):
            raise WorkError('invalid_request', 'Read a valid JSON object from --file.') from None
        if not isinstance(body, dict):
            raise WorkError('invalid_request', '--file must contain a JSON object.')
    allowed = {s.split(':')[0].removesuffix('[]') for s in SCHEMAS[args.operation]}
    allowed.add('expected_revision')
    # Metadata is taken only from the explicitly configured credential/session.
    if args.operation == 'session register':
        allowed.add('machine')
    unknown = set(body) - allowed
    if unknown:
        raise WorkError('invalid_request', 'Unknown JSON input fields.', {'fields': sorted(unknown)})
    for spec in SCHEMAS[args.operation]:
        field = spec.split(':')[0].removesuffix('[]')
        value = getattr(args, field)
        if value is not None:
            if spec.endswith(':json'):
                try:
                    value = json.loads(value)
                except ValueError:
                    raise WorkError('invalid_request', f'--{field.replace("_", "-")} requires JSON.') from None
            body[field] = value
    if args.expected_revision is not None:
        body['expected_revision'] = args.expected_revision
    for field in REQUIRED.get(args.operation, ()):
        if field not in body or body[field] is None or (not body[field] and field != 'dependencies'):
            raise WorkError('invalid_request', f'{args.operation} requires {field} explicitly (flag or --file).')
    if 'expected_revision' in body and (type(body['expected_revision']) is not int or body['expected_revision'] < 1):
        raise WorkError('invalid_request', 'expected_revision must be a positive integer.')
    return body


def project_id(api, args):
    selected = args.project or api.settings.get('project_id')
    if selected:
        return selected
    root = checkout_root('.')
    query = urllib.parse.urlencode({'machine': api.machine, 'path': root})
    return api.call('GET', '/projects/resolve?' + query)['id']


def ensure_revision(api, body, path):
    if 'expected_revision' not in body:
        body['expected_revision'] = api.call('GET', path)['revision']


def stop_child(child):
    if os.name == 'posix':
        # The leader may already have exited while its descendants keep working.
        try:
            os.killpg(child.pid, signal.SIGTERM)
        except ProcessLookupError:
            child.wait()
            return
        try:
            child.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass
        # Always stop remaining group members, including TERM-ignoring grandchildren.
        try:
            os.killpg(child.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        child.wait()
        return
    if child.poll() is not None:
        return
    try:
        child.terminate()
        child.wait(timeout=5)
    except subprocess.TimeoutExpired:
        child.kill()
        child.wait()
    except ProcessLookupError:
        child.wait()


def run_command(api, args):
    if not math.isfinite(args.interval) or not 0 < args.interval <= 300:
        raise WorkError('invalid_request', '--interval must be >0 and <=300 seconds.')
    argv = args.argv[1:] if args.argv[:1] == ['--'] else args.argv
    if not argv:
        raise WorkError('invalid_request', 'run requires -- COMMAND ...')
    pid = project_id(api, args)
    context = api.call('GET', f'/projects/{quote(pid)}/context')
    task = next((t for t in context['tasks'] if t['id'] == args.task_id), None)
    if task is None:
        raise WorkError('not_found', 'Task is not in selected project context.')
    path = f'/tasks/{quote(args.task_id)}'
    lease = task.get('lease')
    if not lease or lease.get('session_id') != api.session_id or task.get('recovery_required'):
        raise WorkError('ownership_conflict', 'run requires this session’s live lease without recovery.')
    lease_id = lease['id']  # Never switch to another lease after a transfer.

    def renew(current):
        return api.call('POST', path + '/renew',
            {'expected_revision': current['revision'], 'lease_id': lease_id}, str(uuid.uuid4()))

    task = renew(task)  # Failure prevents the command from starting.
    child = None
    launching = True
    pending_signal = None
    previous_handlers = {}

    def interrupted(signum, frame):
        nonlocal pending_signal
        if launching:
            # Finish assigning the Popen handle before unwinding cleanup.
            pending_signal = signum
        else:
            raise RunInterrupted(signum)

    try:
        for sig in (signal.SIGTERM, getattr(signal, 'SIGHUP', None), signal.SIGINT):
            if sig is not None:
                previous_handlers[sig] = signal.signal(sig, interrupted)
        # Child stdout goes to stderr in JSON mode, leaving stdout one result.
        child = subprocess.Popen(argv, start_new_session=(os.name == 'posix'),
                                 stdout=sys.stderr if args.json else None)
        launching = False
        if pending_signal is not None:
            raise RunInterrupted(pending_signal)
        while True:
            try:
                code = child.wait(timeout=args.interval)
                return {'exit_code': code, 'task_id': args.task_id}
            except subprocess.TimeoutExpired:
                task = api.call('GET', path)  # Discussion can legitimately advance revision.
                if (not task.get('lease') or task['lease']['id'] != lease_id or
                        task['lease']['session_id'] != api.session_id or task.get('recovery_required')):
                    raise WorkError('ownership_conflict', 'Lease changed or needs recovery; child terminated.')
                task = renew(task)
    except BaseException:
        # A second termination signal must not interrupt group cleanup.
        for sig in (*previous_handlers, signal.SIGINT):
            if sig not in previous_handlers:
                previous_handlers[sig] = signal.getsignal(sig)
            signal.signal(sig, signal.SIG_IGN)
        if child is not None:
            stop_child(child)
        raise
    finally:
        for sig, handler in previous_handlers.items():
            signal.signal(sig, handler)


def execute(args):
    body = input_body(args) if args.operation in SCHEMAS else None
    api = API(args.config)
    op = args.operation
    if op == 'session register':
        if 'expected_revision' in body:
            raise WorkError('invalid_request', 'Registration does not accept expected_revision.')
        if 'machine' in body and body['machine'] != api.machine:
            raise WorkError('identity_mismatch', 'Registration machine must match config.')
        body['machine'] = api.machine
        body.setdefault('native_chat_id', None)
        result = api.call('POST', '/sessions', body, args.idempotency_key or str(uuid.uuid4()))
        if result.get('id') != api.session_id or result.get('machine') != api.machine:
            raise WorkError('identity_mismatch', 'Registered identity differs from config; correct config before proceeding.')
        return result
    me = api.identity()
    if op == 'session show':
        return me
    if op == 'run':
        return run_command(api, args)
    if op == 'project list':
        return api.call('GET', '/projects')
    if op == 'project resolve':
        query = urllib.parse.urlencode({'machine': api.machine, 'path': checkout_root(args.path)})
        return api.call('GET', '/projects/resolve?' + query)
    if op == 'project create':
        path = '/projects'
    elif op == 'status' and args.task_id:
        path = '/tasks/' + quote(args.task_id)
    elif op in ('plan show', 'approve', 'plan add-task'):
        base = '/plans/' + quote(args.plan_id)
        path = base + {'plan show': '', 'approve': '/approve', 'plan add-task': '/tasks'}[op]
        if body is not None:
            ensure_revision(api, body, base)
    elif hasattr(args, 'task_id') and args.task_id and op not in ('events', 'status'):
        base = '/tasks/' + quote(args.task_id)
        suffix = 'review/decide' if op in ('review approve', 'review changes') else op.replace(' ', '/')
        path = base + '/' + suffix
        if op in ('review approve', 'review changes'):
            body['decision'] = 'approved' if op == 'review approve' else 'changes_requested'
        ensure_revision(api, body, base)
    else:
        base = '/projects/' + quote(project_id(api, args))
        if op == 'project map':
            body['checkout_path'] = checkout_root(body.get('checkout_path', args.path))
            body['machine'] = api.machine
            ensure_revision(api, body, base)
            path = base + '/mappings'
        elif op == 'status' and args.stage:
            path = base + '/tasks?' + urllib.parse.urlencode({'stage': args.stage})
        elif op == 'events':
            query = {'after': args.after, 'limit': args.limit}
            if args.task_id:
                query['task_id'] = args.task_id
            path = base + '/events?' + urllib.parse.urlencode(query)
        else:
            path = base + {'project show': '', 'context': '/context', 'status': '/status',
                'ready': '/ready', 'plan list': '/plans', 'plan propose': '/plans'}[op]
    if body is None:
        return api.call('GET', path)
    # Creation/registration do not accept revisions; reject rather than send invalid fields.
    if op in ('project create', 'session register', 'plan propose') and 'expected_revision' in body:
        raise WorkError('invalid_request', 'Creation does not accept expected_revision.')
    return api.call('POST', path, body, args.idempotency_key or str(uuid.uuid4()))


def render(value):
    """Compact but complete operational briefing, including evidence and held work."""
    if isinstance(value, dict) and 'tasks' in value and 'project' in value:
        lines = [f"Project {value['project']['id']}: {value['project']['name']}"]
        for plan in value.get('plans', []):
            approval = plan.get('approval') or {}
            lines.append(f"Plan {plan['id']} [{plan['status']}] {plan['title']} approval={approval.get('message_ref', '-')}")
        for task in value['tasks']:
            lines.extend(task_lines(task))
        for field in ('ready_task_ids', 'owned_task_ids', 'review_task_ids', 'recovery_task_ids', 'latest_event_id', 'integration'):
            if field in value:
                lines.append(f'{field}: {json.dumps(value[field], ensure_ascii=False)}')
        return '\n'.join(lines)
    if isinstance(value, dict) and 'stage' in value and 'owner_session_id' in value:
        return '\n'.join(task_lines(value))
    if isinstance(value, dict) and 'items' in value:
        parts = [render(item) for item in value['items']]
        if value.get('next_after') is not None:
            parts.append(f"next_after: {value['next_after']}")
        return '\n'.join(parts) or '(none)'
    return json.dumps(value, ensure_ascii=False, indent=2)


def task_lines(task):
    lease = task.get('lease') or {}
    lines = [f"{task['id']} [{task['stage']}] r{task['revision']} {task['title']} owner={task.get('owner_session_id') or '-'}",
             f"  lease={lease.get('session_id', '-')} until={lease.get('expires_at', '-')} recovery={task.get('recovery_required', False)}"]
    for field in ('blockers', 'dependencies', 'review', 'submission', 'completion', 'handoff'):
        if task.get(field):
            lines.append(f'  {field}: {json.dumps(task[field], ensure_ascii=False)}')
    return lines


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    # Detect --json before parse so usage/config/transport errors share the wire envelope.
    json_mode = '--json' in argv[:argv.index('--')] if '--' in argv else '--json' in argv
    try:
        args = parser().parse_args(argv)
        value = execute(args)
        print(json.dumps(value, ensure_ascii=False) if args.json else render(value))
        if args.operation == 'run':
            code = value['exit_code']
            return 128 - code if code < 0 else code
        return 0
    except WorkError as error:
        if json_mode:
            print(json.dumps(error.envelope, ensure_ascii=False))
        else:
            item = error.envelope['error']
            print(f"Error [{item['code']}]: {item['message']}", file=sys.stderr)
            if item['details']:
                print(json.dumps(item['details'], ensure_ascii=False), file=sys.stderr)
        return getattr(error, 'exit_code', 1)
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
