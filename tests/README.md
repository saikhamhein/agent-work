# Ownership board acceptance tests

These tests follow the current `docs/api-contract.md`, including additive named resources and per-ticket stale windows.

```sh
cargo test --test ownership_board
PYTHONWARNINGS=error::ResourceWarning python3 -m unittest discover -s tests -p 'test_board_cli.py' -v
```

Rust tests use public Config/Token/Store/router entrypoints and temporary SQLite
databases. They check identities/mappings, free creation, ticket states, atomic
claims/path conflicts, owner actions, advisory freshness, explicit takeover and
checkpoint/takeover races, retries/revisions/events/restarts, safe old-schema
refusal, and removal of obsolete routes/config/input fields.

The Python fixture builds and runs the real local server and CLI. It uses a fresh
loopback port, temporary credentials/config/database, and multiple simulated chat identities sharing one machine credential. It checks shared visibility, overlap rejection, progress, release,
completion, restart, takeover fencing, explicit outage failure/no local queue,
worktree context without --project, resource conflicts, and quiet watcher windows,
and removed CLI commands. A separate check registers new chats against an unchanged machine config and running server. It does not launch agents or prove a deployed pilot.
Optional AGENT_WORK_SERVER/AGENT_WORK_CLI select explicit executable paths.

`python3 -m unittest discover -s tests -p 'test_install.py' -v` checks reusable
deployment specifications, unique private credentials and file modes, custom
endpoint/backend ports, overwrite refusal, and non-mutating preflight/conflict
handling, fresh user installation, and updates that preserve machine credentials
and the database. Host commands are mocked; they never install a
service or require root. Actual user-service installation still needs an operational
check on the target host.

`python3 -m unittest discover -s tests -p 'test_install_client.py' -v` checks
client installation in temporary user directories: the real installed CLI and
skill work after checkout removal, preflight writes nothing, repeat installs
preserve private configs, and conflicting files/dangling links fail before any
installation starts. No actual user directories or services are changed.

Freshness tests change only `owner_last_seen_at` in temporary `tasks.body` JSON;
this small schema adapter must be updated if internal storage changes. They never
rewrite events, revisions, or idempotency responses. The live fixture stops the
server before adjusting its temporary DB. All processes/state are cleaned up.

`cargo test --test machine_auth` checks multiple chats sharing one machine token,
foreign-machine session selection and replay denial, per-chat owner/retry scope,
and rejection of old per-session credential config.

## Feedback acceptance

`cargo test --test feedback` checks service-wide literal search (including comments
and terminal statuses), bounded cursors, concurrent comment/vote writes, unique
support, replay after restart, metadata CAS, link validation, equal-session triage,
duplicate self/cycle/inbound-chain rejection, preserved histories, and machine
authentication before cached replay.

Build the current server, then run real CLI and migration checks with its explicit
path to make the artifact under test unambiguous:

```sh
cargo build --bin agent-work-server
AGENT_WORK_SERVER="$PWD/target/debug/agent-work-server" PYTHONWARNINGS=error::ResourceWarning python3 -m unittest discover -s tests -p 'test_feedback_cli.py' -v
```

These checks cover search-before-create with file input and explicit distinctness,
comment-only search matches on implemented reports, unmapped service-wide usage,
canonical duplicate guidance, retry persistence, and explicit schema-2-to-3
migration. `fixtures/schema2.sql` is verbatim `src/schema.sql` from commit
`a3d80de050578fa59f2be5646226b0a97bf3796b`; tests populate temporary legacy rows
and compare all old objects, events, and retry snapshots before/after migration.
They also require schema-2 open/check refusal without changed bytes, absent DB
refusal, unsupported-version refusal, and complete rollback on a late DDL collision.
No live database, installed credential, or deployed service is used.

## Active context growth checks

`test_active_context.py` seeds only a temporary database with terminal and unrelated-project history. It verifies stable active output, full-history access, more than 100 active tasks without truncation, and unchanged atomic path/resource conflicts. The Rust regression also covers stale holders, selected sessions, read-only freshness/events and invalid view values. CLI tests cover older servers that ignore the option.

For measurements, run `AGENT_WORK_SERVER=/absolute/optimized-server python3 tests/benchmark_active_context.py` against baseline and candidate binaries. It reports nine warm-read median HTTP times and actual response bytes with two active tasks and 0/2,500 terminal plus 0/2,500 unrelated tasks. These local synthetic numbers are not a production latency guarantee; no timing thresholds are asserted.
