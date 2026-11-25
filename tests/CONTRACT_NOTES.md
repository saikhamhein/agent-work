# Independent QA contract notes

Baseline: bootstrap commit `85bbaf6ace783d2b81425111ee6b6b268887939c`,
`docs/requirements.md` and `docs/api-contract.md`, read in full on 2026-11-25.
QA owns only `tests/`; the coordinator owns integration and the docs journal.

## Scope and assumptions to preserve during implementation

- Scope inclusion is a coordinator attestation, not a semantic comparison of prose.
  Tests enforce proposed/approved boundaries, designated coordinator authority,
  required approval reference and subdivision authority. They do not claim to prove
  that a scope description is truthful or that a reference is a real user message.
- The contract specifies the error code vocabulary but not every mapping when
  several preconditions fail. Most security-sensitive tests assert rejection and
  unchanged state; individual exact code checks use the most specific stated code.
  Commit mismatches currently expect `409 invalid_state`; cross-project dependency
  references expect `400 invalid_request`. Resolve any alternative mapping against
  the contract before weakening an invariant.
- Integration conflict details must identify the occupying task and session. The
  contract does not explicitly name the session detail key for this error. The test
  accepts `session_id` or `owner_session_id`, and requires the correct actor value.
- Path resource validation probes drive-relative paths (`C:relative`) as drive
  paths. Named resource namespace prefixes are opaque: `hardware:x` and
  `deployment:x` differ; the same exact name conflicts across projects.
- Time tests modify **only temporary databases**, as the contract permits. The
  fixture recognizes normalized lease `expires_at` rows and JSON lease objects,
  leaving event/idempotency tables and stored responses untouched. This adapter
  must be checked against the implemented schema; a schema it cannot locate fails
  explicitly. Past timestamps exercise expiry/recovery, not precise equality of
  `now == expires_at`. A separate test checks the 1800-second lease duration with
  one second tolerance for RFC3339 precision truncation.
- CLI executable location was unspecified in the API contract. The black-box
  subprocess suite defaults to `client/agent_work.py`, the CLI implementer's current
  path, and supports `AGENT_WORK_CLI` for an isolated checkout. It starts only local
  fake HTTP servers and child marker processes, never a production service.

## Coverage

Thirty Rust acceptance tests use the public `Config`, `Token`, `Store` and `router`
entrypoints with `tower::ServiceExt` and fresh SQLite databases. They cover:

- Authentication, immutable credential-bound session identity, unknown/server-owned
  mutation fields, malformed JSON, idempotency keys and required revisions.
- Explicit approval, coordinator-only subdivision, atomic plan rejection, dependency
  cycles, cross-project dependencies and unblocking only after completion.
- Eight barrier-synchronized claims of one task; exactly one winning owner and claim
  event. Reservation overlap rollback, disjoint concurrent claims, component/path
  normalization and traversal rejection, whole-repository holds, file-as-ancestor
  conflicts, project-scoped paths and globally scoped named resources.
- Exclusive workspaces, ownership/lease spoofing, priority/creation ready order,
  blockers and reservation-filtered executable work.
- Actor/path/body-bound idempotency, parsed JSON key ordering, restart replay,
  failed-request retry safety, revision rejection and replay of an expired claim.
- Expiry holds, one-time expiry reconciliation, durable handoff, transfer fencing,
  inspected abandonment, integration recovery and stale integration lease rejection.
- Independent review between sessions sharing a provider, commit matching, rework
  invalidating old approval, requested changes releasing holds without completion,
  explicit evidence gates, designated coordinator completion and one project slot.
- Store initialization refusal, restart preservation of checkpoints/ownership/history,
  append-only ordered event cursors and explicit clone/worktree project mappings.

Six Python subprocess tests cover unavailable service/no local queue, ambiguous
mutation transport failure, exact conflict envelope/no revision retry, identity
mismatch preventing writes, failure before child start, and child termination on
later lease renewal failure.

Not claimed: live Tailscale/systemd deployment, multi-provider pilot, actual Git
integration, semantic evidence truth, filesystem enforcement, performance/load
limits, all CLI command combinations, or exact expiry-boundary clock injection.

## Verification at initial QA handoff

- `cargo fmt --check`: passed after formatting only owned test files.
- All three Rust integration test binaries compile against bootstrap public
  entrypoints. There are no missing APIs/build failures.
- `cargo test --test api_invariants`: 20 failed, 0 passed; all fail at scaffold
  `Store::init`, which returns `bootstrap only: database initialization is not implemented`.
- `cargo test --test api_boundaries`: 7 failed, 0 passed at the same initialization.
- `cargo test --test protocol_errors`: 3 failed, 0 passed at the same initialization.
- Thus no backend invariant has been verified yet. These are intentional acceptance
  tests awaiting the backend, not observed backend regressions.
- Python command:
  `AGENT_WORK_CLI=/home/sai/Projects/agent-ticket/workspaces/cli/client/agent_work.py python3 -m unittest discover -s tests -p 'test_cli_*.py' -v`:
  **6 passed** against the CLI implementer's then-current uncommitted source snapshot.
  Tested source SHA256:
  `0279b32fb39f0f0c8c177c46ffd20daa3bfa5474e38e590416edb5df51d4f29f`.
  This is not a pass on the integrated coordinator commit.
- `cargo test --no-fail-fast`: exit 101; all 30 integration cases fail at the
  scaffold initialization above. Library/binary/doc test targets contain zero tests.

After integration run `cargo fmt --check`, `cargo test --no-fail-fast`, and
`python3 -m unittest discover -s tests -p 'test_cli_*.py' -v` on the resulting head.
Record backend failures and fixture adaptations separately before changing tests.

## Subsequent real-executable verification

The local simulation harness and its results on integrated base `a31dc7f` are in
[`LIVE_WORKFLOW_REPORT.md`](LIVE_WORKFLOW_REPORT.md). This later result supersedes
the initial scaffold-only limitation for the scenarios it exercises, while the
initial handoff evidence above remains historical.
