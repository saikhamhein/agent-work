# CLI implementation handoff — 2026-11-25

Base: `85bbaf6ace783d2b81425111ee6b6b268887939c`, cloned locally from
`/home/sai/Projects/agent-ticket/agent-work` to
`/home/sai/Projects/agent-ticket/workspaces/cli`, branch `cli`.
Only `client/**` is changed. Shared `docs/journal.md` belongs to the architect;
the coordinator can incorporate this report there.

Implemented executable `client/agent-work` and importable `agent_work.py`, using
only the Python standard library. All required command families route to v1,
with JSON/readable output, JSON files/stdin, explicit identity and project
mappings, revisions and idempotency keys, structured local/API failures, and a
lease-renewing command wrapper. See client/README.md for invocation, recovery,
and output behavior.

Verified on the implementation tree over the base above:

- `python3 -m unittest discover -s client/tests -v`: 24 tests, all passed.
  Local fake HTTP server checks wire shapes for all mutations/required reads,
  auth, identity checks, input handling, stable checkout mapping, conflicts,
  outage behavior, and real child execution/termination on renewal failure.
- `python3 -m py_compile client/agent_work.py`: passed.
- `cargo fmt --check`: passed on bootstrap Rust files.
- `cargo test`: passed, zero Rust tests in bootstrap; this is not backend
  integration verification.
- `git diff --check`: passed (repeated after staging for added files).
- Missing-config executable smoke check returned exit 1 with JSON
  `configuration_error` and no traceback.

No contract changes or known wire gaps. No real backend integration, deployment,
credential/config changes, or active multi-provider pilot was performed.
The coordinator must run combined backend/client validation after integration.
Transport retries are deliberately manual: use the original key and pinned
revision/body, then inspect current context before editing. Wrapper failures
stop the process group and never release or recover ownership automatically.

## Follow-up review fixes — 2026-11-25

Base for this follow-up is CLI commit
`3b3d4a39aba8f55f7f68ba70c0af5eb03beeeed8`. The coordinator requested these
changes after independent review of integrated commit `a31dc7f`.

- Ambiguous POST transport/invalid-response errors now contain the original
  method, versioned path, serialized JSON body (including fetched revision), and
  idempotency key. Snapshots exclude auth headers, redact the configured token,
  and flag redacted snapshots as unsuitable for direct replay. They are only
  printed diagnostics, never an automatic retry or local queue. README documents
  an exact pinned-revision retry using the existing command.
- `run` handles SIGTERM/SIGHUP, stops its process group, and restores the prior
  handlers. Cleanup also kills remaining descendants when the group leader has
  exited, and ignores repeated termination signals during cleanup. Ctrl-C and
  nonzero child exit behavior remain covered.
- `python3 -m unittest discover -s client/tests -v`: 28 passed. The lost-response
  regression commits revision 8 in a fake service, closes the connection, then
  replays the exposed original revision 7/key with JSON-equivalent body; task
  revision remains 8 and event count remains one. Real subprocess regressions
  send SIGTERM, SIGHUP, and SIGINT only to the wrapper and verify exit codes
  143/129/130, no marker from a TERM-ignoring grandchild, and no running child or
  grandchild after cleanup. Signal handler restoration is also checked.
- Only the relevant Python suite was run for this follow-up; no server changes,
  deployment, or real backend integration were performed.
