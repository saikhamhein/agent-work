# Ownership board acceptance tests

These tests follow the current `docs/api-contract.md`, including additive named resources and per-ticket stale windows.

```sh
cargo test --test ownership_board
PYTHONWARNINGS=error::ResourceWarning python3 -m unittest discover -s tests -p 'test_board_cli.py' -v
```

Rust tests use public Config/Token/Store/router entrypoints and temporary SQLite
databases. They check identities/mappings, free creation, three statuses, atomic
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
