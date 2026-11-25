# Agent Work CLI

Python 3.9+ and the standard library are sufficient. Run `client/agent-work`
directly, put that directory on PATH, or use `PYTHONPATH=client python3 -m agent_work`.
The importable module exposes `main(argv=None)`, `API`, and `WorkError`.

The client follows `docs/api-contract.md` at bootstrap commit
`85bbaf6ace783d2b81425111ee6b6b268887939c`. It does not modify Git repositories,
launch models, provision credentials, or keep a local queue.

## Configuration and identity

Create a separate `~/.config/agent-work/client.json` with mode 0600. For example,
using placeholders supplied by the service operator:

```json
{
  "url": "http://127.0.0.1:8790",
  "token": "<new agent-work bearer secret>",
  "session_id": "<credential-bound session UUID>",
  "machine": "<registered machine>",
  "project_id": "<optional stable project ID>"
}
```

Use `--config PATH` to select a config. The CLI refuses group/world-readable
configs and never prints the token. It disables HTTP redirects and environment
proxies so credentials are sent only to the configured destination. Choose a
trusted HTTPS/private service address. This configuration is independent of
agent-memory and is never written by the client.

```sh
agent-work session register --provider codex --native-chat-id '<chat-id>'
agent-work session show
agent-work project create --name example
agent-work --project '<project-id>' project map --path /absolute/clone
agent-work project resolve --path /absolute/clone
agent-work context
```

Every normal invocation checks `/sessions/me` against config session_id and
machine. Registration checks the returned identity instead. Identity is always
bound to the credential; the CLI never submits a session_id as actor authority.

`--project ID` overrides the optional default. Without either, the CLI resolves
the current checkout root through the service's explicit `(machine,path)`
mapping. Subdirectories resolve to that checkout's root. A worktree and main
checkout have distinct roots, and each clone/worktree must be mapped explicitly
to the same stable ID. Repository names/remotes are never identity. Missing
mappings and outages fail; no mapping or task queue is invented locally.

## Work and evidence

Run `--help` on any command for its flags. Global `--json`, `--config`, and
`--project` work before or after command names. Families and actions are:

```text
project create/list/show/map/resolve
session register/show
plan propose/list/show/add-task
context, approve, ready, claim, renew, checkpoint, block, unblock, dependencies
handoff, comment, submit, review claim/approve/changes, integrate, complete
status, events, recover, cancel, run
```

Task actions take a positional task ID. `approve`, `plan show`, and
`plan add-task` take a positional plan ID. `status --task ID` reads one task;
`status --stage review` lists a stage. `events --after CURSOR --limit 100
--task ID` polls task discussion/history. `project show`, `status`, `ready`, and
`context` use the selected project. Read `context` at task start, after context
replacement, and before resuming edits. Poll `events` during active work.

Every mutation accepts `--file PATH` for a JSON object or `--file -` for stdin.
Fields match the API body; explicit flags override fields from the file.
Repeat `--evidence`, `--decisions`, `--next-steps`, `--acceptance-criteria`,
`--dependencies`, `--validation-evidence`, or `--inspection-evidence` for lists.
`--workspace`, `--tasks`, and `--resources` take inline JSON; put large objects
in `--file` instead. Unknown input fields are rejected. Mapping and registration
machine metadata come from config.

```sh
agent-work plan propose --file plan.json
agent-work approve '<plan-id>' --message-ref '<actual-user-approval-message>'
agent-work ready
agent-work claim '<task-id>' --file workspace.json
agent-work checkpoint '<task-id>' --file checkpoint.json
agent-work handoff '<task-id>' --file - < handoff.json
agent-work submit '<task-id>' --lease-id '<lease-id>' --commit '<full-oid>' --evidence 'test log reference'
agent-work review claim '<task-id>' --commit '<full-oid>'
agent-work review approve '<task-id>' --file review.json
agent-work integrate '<task-id>' --file integration.json
agent-work complete '<task-id>' --file completion.json
```

`workspace.json` for claim contains a `workspace` object with `machine`,
absolute `path`, `branch`, `base_commit`, and `current_commit`. Checkpoint JSON
includes `lease_id`, `summary`, `current_commit`, and optional decisions,
next_steps, evidence. Submit/decisions/completion require explicit commits and
nonempty evidence; these are never inferred from local Git. Checkpoint the
submitted commit first. Review approval requires an independent session.
Coordinator actions still require service-side capability/project checks;
recording approval or integration does not perform Git operations or prove the
recorded approval/evidence.

By default the client reads the current object's revision immediately before
mutation. Use `--expected-revision N` or the JSON field to pin it. A race fails
with the service's revision_conflict; the CLI never refreshes and retries it.
Ownership lease IDs must be explicit for normal lease-holder actions. `run`
obtains its lease from fresh context and never changes it after transfer.

Every POST includes `Idempotency-Key`. A fresh UUID is used per invocation, or
supply `--idempotency-key KEY` for a deliberate retry. There are no automatic
transport retries. If a mutation's response is lost, its outcome is unknown:
inspect context and retry the exact body/revision/path with the same key.
Ambiguous transport/invalid-response errors expose `error.details.idempotency_key`
and `error.details.request` containing the original method, versioned path, and
full JSON body, including the revision that the client fetched. No Authorization
header or config is included, and the client does not save or queue the request.
The snapshot is also printed in readable error details without `--json`.

For example, a lost `renew` response might report:

```json
{
  "idempotency_key": "original-key",
  "request": {
    "method": "POST",
    "path": "/v1/tasks/task-1/renew",
    "body": {"lease_id": "lease-1", "expected_revision": 7}
  }
}
```

After checking current context, replay that request with:

```sh
agent-work renew task-1 --lease-id lease-1 --expected-revision 7 --idempotency-key original-key
```

Use the values actually reported in your error. Even if current revision is 8,
the retry must send original revision 7. A matching cached response succeeds
without another mutation/event. For longer inputs, reconstruct the original
command's JSON input from the snapshot and use `--file` with the original key.
Keep `expected_revision` unchanged. Omit fields generated by that command
(`machine` for project mapping or `decision` for review), and use the same
config/action so those wire fields are reproduced. Do not simply rerun a
command with the same key and an
automatically fetched revision: that changes the body and can cause
idempotency_conflict. If any configured bearer secret occurs in the snapshot,
it is replaced by `[redacted]` and `request_redacted: true` is added. Such a
snapshot is not an exact replay: reconstruct the original privately before
retrying, and do not submit the redaction placeholder.
An old successful claim replay does not prove a live lease: read current context
before editing. Never change request fields under a reused key.

## Long builds/tests

```sh
agent-work run --task '<task-id>' -- cargo test
agent-work --json run --task '<task-id>' --interval 120 -- python3 -m unittest
```

`run` reads project context, checks the session's lease, and renews before
starting the exact argument vector without a shell. It renews every 240 seconds
by default (`--interval` must be greater than zero and no more than 300).
Each later renewal first reads current revision, retaining the original lease
ID. An initial renewal failure prevents launch. Any later service, revision,
ownership, recovery, or renewal failure terminates the child process group on
POSIX (child on other platforms), waits up to five seconds, then kills and
reaps it if necessary. Remaining POSIX group members are killed even if the
direct child exits first. SIGTERM, SIGHUP, and Ctrl-C also perform cleanup;
termination handlers are restored when `run` exits. SIGTERM/SIGHUP exit with
128+signal (143/129), with an `interrupted` error in JSON mode. A second signal
is ignored during cleanup so it cannot leave the child group running.
Commands must keep their
work inside that process group; deliberately detached processes cannot be
controlled. The wrapper never claims work or releases ownership automatically.
Inspect context and arrange recovery before resuming after a failure.

Normal completion propagates the child's exit code (signals use 128+signal).
JSON mode sends child stdout to stderr, keeping stdout one result object.
Child stderr stays on stderr. Output from user-run commands is their own
responsibility; the CLI cannot redact their contents.

Exit 0 means success. API/transport/local/usage failures exit 1 with a structured
`{"error":{"code":...,"message":...,"details":...}}` on stdout under `--json`.
API conflict details preserve task, owner, and resource information. Text errors
use stderr. Ctrl-C exits 130. Text status/context includes approved plans,
owners/leases, blockers/recovery, review commits, handoff, and completion evidence.

## Verification

```sh
python3 -m unittest discover -s client/tests -v
python3 -m py_compile client/agent_work.py
```

The tests use a local fake HTTP service and temporary configs/repositories to
check wire shapes, revisions, idempotency keys, mappings, identity, conflict and
outage errors, stdin/files, and real subprocess termination on lease failure.
They do not establish backend correctness or perform a deployed pilot.
