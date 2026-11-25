# Agent Work HTTP v1 contract

This is the implementation boundary for backend, Python client, and tests. Bootstrap is not an implementation. All routes below are prefixed `/v1`. JSON uses snake_case, UTF-8, server-generated opaque UUID strings (prefixes in examples are illustrative), integer revisions starting at 1, and RFC3339 UTC timestamps. Commit values are full 40- or 64-character hexadecimal Git object IDs, normalized lowercase. Reject unknown mutation fields and invalid/empty required strings. IDs, revisions, timestamps, owners, stages, and approval/review records are server-owned.

## Authentication, errors, and atomic retries

Every route, including reads, requires `Authorization: Bearer <secret>`. Configuration stores SHA256 hashes only. A credential binds exactly one immutable `session_id`; never take actor identity from a request body/header. Invalid or absent credential: 401. A session registers its metadata once with `POST /sessions`; all other writes require registration. The same credential cannot register or act as another session. Provider alone never determines identity. A coordinator credential is necessary but insufficient for privileged project operations: its session must equal `project.coordinator_session_id`. Project creation designates the creating coordinator session. Worker credentials cannot approve, recover, cancel others' work, subdivide approved plans, integrate, or complete.

All POSTs require `Idempotency-Key` (nonempty, <=128 characters). Every mutation of an existing primary project/plan/task object also requires `expected_revision` in its JSON body. A single SQLite immediate transaction checks authority, revision, invariants, writes all affected rows/events and the response, and commits. Missing key/revision: 400. Revision mismatch: 409 `revision_conflict`. Session registration and creation of a new project or new plan have no expected revision; creating a subdivision task uses the existing plan revision as specified below. Mapping mutation uses project revision. Each successful mutation increments the primary object's revision exactly once; approval also increments each changed task's revision. Events and idempotency records commit atomically with state.

Idempotency scope is authenticated session plus key, across all routes. Compare method, canonical path, and parsed JSON body (object key order immaterial). An exact retry returns its stored HTTP status/body before checking the now-stale revision or lease; it makes no new event. Different request under the same key: 409 `idempotency_conflict`. Store successful responses indefinitely in v1. Failed transactions are not cached. A retried claim response may describe a lease that has since expired; the CLI must read current context before editing. Do not retry a changed body under the same key.

Success: 200 for reads/actions, 201 for creation. Creation returns the object directly, actions return the current mutated object directly. Lists use `{ "items": [...], "next_after": null }`; events use an integer cursor. No DELETE route; cancellation/recovery are recorded actions. `GET /health` returns `{ "status": "ok", "api_version": 1 }` after database access succeeds. Service failure is an explicit nonzero CLI exit; never create a local queue.

All failures, including malformed JSON, use this envelope (extra details may be empty):

```json
{"error":{"code":"resource_conflict","message":"Reservation overlaps active work","details":{"task_id":"task-1","owner_session_id":"session-a","resource":{"kind":"path","value":"src","mode":"directory"},"current_revision":4}}}
```

Use 400 `invalid_request`; 401 `unauthorized`; 403 `forbidden`; 404 `not_found`; 409 codes `revision_conflict`, `idempotency_conflict`, `invalid_state`, `unapproved_scope`, `dependency_unmet`, `dependency_cycle`, `resource_conflict`, `ownership_conflict`, `lease_expired`, `recovery_required`, `review_required`, `integration_busy`; 500 `internal_error`. Do not expose SQL, token values/hashes, or internal paths in errors. Conflicts identify conflicting task, owner and resource when applicable. An integration conflict identifies occupying task/session. Internal failure messages are generic.

## Object shapes

The following shapes specify all public fields. Nullable fields are JSON null; list fields default to empty when omitted in creation input. Mutations return these complete shapes. Readers may ignore future additional response fields.

```json
{"id":"session-a","provider":"codex","machine":"sai-rog","native_chat_id":null,"created_at":"2026-11-25T03:00:00Z"}
```

```json
{"id":"project-1","name":"example","coordinator_session_id":"session-a","revision":1,"created_at":"2026-11-25T03:00:00Z"}
```

```json
{"project_id":"project-1","machine":"sai-rog","checkout_path":"/home/sai/example","created_by":"session-a"}
```

```json
{"id":"plan-1","project_id":"project-1","title":"Bounded change","scope":"Fix parser","acceptance_criteria":["Regression passes"],"status":"proposed","revision":1,"created_by":"session-a","approval":null,"task_ids":["task-1"],"created_at":"2026-11-25T03:00:00Z"}
```

Approved plan `approval` is `{ "session_id": "session-a", "message_ref": "codex-chat:...#message-...", "approved_at": "..." }`; `status` is `proposed` or `approved`. No inference of approval from conversation or token capability.

```json
{"id":"task-1","project_id":"project-1","plan_id":"plan-1","title":"Parser fix","purpose":"Handle empty input","acceptance_criteria":["Empty-input test passes"],"declared_scope":"src/parser.rs and its regression test","priority":10,"dependencies":[],"resources":[{"kind":"path","value":"src/parser.rs","mode":"file"}],"stage":"working","revision":3,"owner_session_id":"session-b","lease":{"id":"lease-1","session_id":"session-b","kind":"implementation","expires_at":"2026-11-25T03:30:00Z"},"recovery_required":false,"blockers":[],"workspace":{"machine":"sai-rog","path":"/tmp/example-parser","branch":"parser-fix","base_commit":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","current_commit":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"},"handoff":null,"submission":null,"review":null,"completion":null,"created_at":"2026-11-25T03:00:00Z"}
```

`stage`: `proposed`, `ready`, `working`, `review`, `ready_to_merge`, `integrating`, `done`, `cancelled`. `lease.kind`: `implementation`, `review`, `integration`. Only one active lease per task. `owner_session_id` records implementation author through review/integration; `lease.session_id` records current authorized role. Keep implementation author history in events after transfer. Independent reviewer must differ from the submitter and current implementation owner.

`blockers`: objects `{ "id": "block-1", "reason": "Waiting for board", "created_by": "session-b", "created_at": "..." }`. Blockers and recovery do not overwrite stage. `handoff`: `{ "summary": "...", "decisions": ["..."], "next_steps": ["..."], "evidence": ["..."], "updated_at": "...", "session_id": "..." }`. `submission`: `{ "commit": "...", "submitted_by": "...", "evidence": ["cargo test passed: log reference"], "submitted_at": "..." }`. `review`: null or `{ "commit": "...", "reviewer_session_id": "...", "decision": "approved", "summary": "...", "evidence": ["..."], "reviewed_at": "..." }`. Change requests are retained in events and use `decision: "changes_requested"`. `completion`: `{ "commit": "...", "evidence": ["..."], "completed_by": "...", "completed_at": "..." }`.

Event shape: `{ "id": 42, "project_id": "...", "task_id": null, "actor_session_id": "...", "kind": "task.claimed", "data": {}, "created_at": "..." }`. `data` contains the submitted non-secret action fields plus resulting revision and relevant IDs. Events are append-only with monotonically increasing integer IDs; task-specific history includes progress, decisions, discussions, addressed questions, reviews, and recovery reasons. No update/delete API for events.

## Project/session registration and reads

| Route | Request / response |
| --- | --- |
| `POST /sessions` | `{ "provider":"codex", "machine":"sai-rog", "native_chat_id":null }` → session. Provider is any nonempty tool name (expected codex/claude/deepseek). ID comes from credential. Matching repeat registration with another key returns existing session (200); metadata mismatch is 409, preserving immutable identity. |
| `GET /sessions/me` | → authenticated session. |
| `POST /projects` | Coordinator capability only. `{ "name":"example" }` → project (201), coordinator = actor. Stable generated ID, no path-derived identity. |
| `GET /projects` | → list of projects. |
| `GET /projects/{project}` | → project. |
| `POST /projects/{project}/mappings` | `{ "expected_revision":1,"machine":"sai-rog","checkout_path":"/home/sai/example" }` → updated project. Any registered session may map its own registered machine only. Store global unique (machine, normalized absolute checkout_path) → project. Mapping another project to same key is 409. No silent remapping. |
| `GET /projects/{project}/mappings` | → list of mapping objects. |
| `GET /projects/resolve?machine=sai-rog&path=%2Fhome%2Fsai%2Fexample` | → project; exact normalized mapping match only, 404 if missing. CLI resolves worktree/clone root locally and registers each explicit root. Never infer identity from repository name or remote URL. |
| `GET /projects/{project}/plans` | → list of plans ordered creation/id. |
| `GET /plans/{plan}` | → plan. |
| `GET /projects/{project}/tasks` | → list of full tasks ordered priority DESC, creation order ASC. Optional `stage` exact filter. |
| `GET /tasks/{task}` | → task including current recovery/lease state. |
| `GET /projects/{project}/ready` | → task list, same order; only ready, approved, unblocked, no recovery, all dependencies done, reservations currently available. Snapshot only; claim rechecks atomically. |
| `GET /projects/{project}/status` | → `{ "project": Project, "plans": [Plan], "tasks": [Task], "integration": null }`; integration is null or `{ "task_id":"...","session_id":"...","lease_id":"...","expires_at":"...","recovery_required":false }`. |
| `GET /projects/{project}/context` | → status fields plus `session` (actor), `ready_task_ids`, `owned_task_ids` (implementation owner OR current lease holder), `review_task_ids` (stage review), `recovery_task_ids`, `latest_event_id`. Compact text is a CLI rendering of this JSON. |
| `GET /projects/{project}/events?after=0&limit=100` | → `{ "items":[Event], "next_after":42 }`; ascending id, exclusive after, default 100, max 500. `next_after` is last returned id or input after when empty. Optional `task_id` filters one task within project. |

No per-project privacy isolation in v1: authenticated registered sessions may read all projects. Write privilege checks remain project-specific. Mapping registration is explicit; Git worktree common-dir discovery is a client convenience, never an authority claim.

## Propose, approve, and subdivide

`POST /projects/{project}/plans` (any registered session) creates a plan and its proposed tasks atomically, returning Plan (201):

```json
{"title":"Parser fix","scope":"Handle empty parser input only","acceptance_criteria":["Regression passes"],"tasks":[{"key":"parser","title":"Parser fix","purpose":"Handle empty input","acceptance_criteria":["Regression passes"],"declared_scope":"src/parser.rs","priority":10,"dependencies":[],"resources":[{"kind":"path","value":"src/parser.rs","mode":"file"}]}]}
```

`tasks` must be nonempty. Each unique task `key` resolves to its generated ID; dependencies in this request are task keys from this plan only. Reject unknown keys/cycles before writing anything. New proposed scope always uses a new plan; v1 plans have no edit endpoint.

`POST /plans/{plan}/approve` coordinator only: `{ "expected_revision":1, "message_ref":"codex-chat:...#message-..." }` → approved Plan; atomically changes its proposed tasks to ready. Require nonempty explicit user approval message reference. Freeze scope and acceptance text. Approval records evidence, does not manufacture or send user approval.

`POST /plans/{plan}/tasks` coordinator only on approved plan: `{ "expected_revision":2, "scope_basis":"Why this is within approved scope", "title":"...", "purpose":"...", "acceptance_criteria":["..."], "declared_scope":"...", "priority":0, "dependencies":["existing-task-id"], "resources":[] }` → new ready Task (201), also increments plan revision. Coordinator attests subdivision only; additional scope requires a new approved plan. Dependencies must belong to the same project, cannot reference self, and must not introduce a cycle. Resource declarations are immutable once created; changed scope/resources requires cancellation and a newly approved/subdivided task.

## Reservations, leases, and task actions

Path resource: `{ "kind":"path", "value":"src/parser.rs", "mode":"file" }` or mode `directory`. Named resource: `{ "kind":"named", "value":"hardware:board-1" }` (no mode). Path resources conflict within a project; named resources conflict globally. All are exclusive. Normalize path separator `\\` to `/`, discard empty/`.` components, reject `..`, absolute/drive/UNC paths, NUL, and empty result. Use `.` with mode directory for whole repository only. Case-sensitive comparison. Directory `src` conflicts with itself, `src/a.rs`, and subdirectories, but not `src2`. Files conflict on equality; also reject file-as-ancestor inconsistent declarations (file `src` vs `src/a.rs`). Reject duplicate/overlapping resources within one task as invalid input. Named values are exact case-sensitive nonempty trimmed names; do not parse into filesystem paths. Paths are lexical declarations: symlinks and case-insensitive filesystem aliases remain a cooperative limitation.

A claim acquires ownership and all reservations in one transaction or none. Reservations persist through working/review/ready_to_merge/integrating and survive lease expiry/restart. Release on successful done/cancelled, change request returning to ready, or explicit recovery abandonment. A task cannot claim disjoint subsets of its declared resources.

Leases last exactly 1800 seconds from server transaction time; valid iff `now < expires_at`. Before every read of tasks/context/ready/status and every mutation, reconcile expired leases transactionally: set recovery_required, preserve stage/owner/lease identity, retain reservations and integration slot, append one expiry event, increment task revision once. A background sweeper may also perform this reconciliation. Expiry never silently frees a task. Mutations from stale owners fail even if a client missed the expiry event. Renew only live leases; do not revive expired leases implicitly. After transfer, previous lease ID and session cannot update. Blockers prevent claim, submit, review decision, integration, completion, but allow progress/renew/recovery.

Each request below has `expected_revision`; examples omit fields only where explicitly optional. Owner writes require a live matching lease and matching `lease_id`; a worker cannot bypass these by changing task IDs. Checkpoints, handoffs and comments preserve stage. All errors roll back resources/events/response together.

| Route | Body beyond expected_revision | Preconditions and result |
| --- | --- | --- |
| `POST /tasks/{task}/claim` | `{ "workspace":{"machine":"sai-rog","path":"/tmp/parser","branch":"parser-fix","base_commit":"<full oid>","current_commit":"<full oid>"} }` | Ready, approved, unblocked, dependencies done, no recovery; atomic reservations. Require own registered machine, absolute workspace path, nonempty branch/base/current. Workspace cannot equal another active task's (machine,path), including held recovery work. Set working, owner actor, fresh implementation lease. → Task. |
| `POST /tasks/{task}/renew` | `{ "lease_id":"..." }` | Current lease holder only, live and no recovery. Extend to now+1800s; applies to implementation/review/integration lease. → Task. |
| `POST /tasks/{task}/checkpoint` | `{ "lease_id":"...", "summary":"...", "decisions":["..."], "next_steps":["..."], "evidence":["..."], "current_commit":"<full oid>" }` | Live lease holder; update handoff (same shape as handoff) and workspace current commit, renew lease. During review/integration current_commit must equal submitted commit. → Task. |
| `POST /tasks/{task}/handoff` | `{ "lease_id":"...", "summary":"...", "decisions":[], "next_steps":["..."], "evidence":[] }` | Live lease holder; record durable handoff and renew. Does not release ownership. Transfer requires coordinator recovery. → Task. |
| `POST /tasks/{task}/block` | `{ "lease_id":"...", "reason":"..." }` | Live lease holder, or project coordinator (lease_id may be omitted for coordinator). Add blocker, stage unchanged. → Task. |
| `POST /tasks/{task}/unblock` | `{ "lease_id":"...", "blocker_id":"...", "reason":"..." }` | Live lease holder or coordinator; remove known blocker with event; other blockers remain. → Task. |
| `POST /tasks/{task}/dependencies` | `{ "dependencies":["task-2"], "reason":"..." }` | Coordinator only, stage proposed or ready, unowned/no holds. Replace dependency list atomically; same project, no self/cycles. → Task. |
| `POST /tasks/{task}/comment` | `{ "message":"...", "reply_to_event_id":null }` | Any registered session; appends discussion/question/answer. If reply provided, must reference event in this task. Revision increments, stage unchanged; no ownership or renewal granted. → Task. |
| `POST /tasks/{task}/submit` | `{ "lease_id":"...", "commit":"<full oid>", "evidence":["validation log reference"] }` | Live implementation owner, working, no blockers/recovery, dependencies done. Commit must equal recorded workspace current_commit (checkpoint first if changed). Nonempty evidence. Set submission, stage review; end implementation lease but retain author/holds. Clear old review. → Task. |
| `POST /tasks/{task}/review/claim` | `{ "commit":"<full oid>" }` | Review stage, no blockers/recovery/lease; actor differs from submitter and implementation owner; commit matches submission. Fresh review lease, reservations stay held. → Task. |
| `POST /tasks/{task}/review/decide` | `{ "lease_id":"...", "commit":"<full oid>", "decision":"approved", "summary":"...", "evidence":["review log"] }` | Live reviewer, matching submitted commit, unblocked/no recovery. Nonempty summary/evidence. approved → ready_to_merge, retain holds/author, end review lease. changes_requested → ready, release reservations and owner/lease, preserve review/submission in record/history; next claim reimplements and next submit clears approval. → Task. |
| `POST /tasks/{task}/integrate` | `{ "commit":"<full oid>", "validation_evidence":["required checks passed at commit"], "authorization_ref":"user/project authorization reference" }` | Designated coordinator only; ready_to_merge, dependencies done, no blockers/recovery; review approved for exact submission/current commit by independent session; nonempty evidence/authorization. Atomically acquire empty project integration slot; fresh integration lease actor; stage integrating. No Git performed. → Task. |
| `POST /tasks/{task}/complete` | `{ "lease_id":"...", "reviewed_commit":"<full oid>", "resulting_commit":"<full oid>", "evidence":["merge/test/acceptance evidence"] }` | Designated coordinator holding live integration lease and matching slot; review still exact submission; reviewed_commit matches submission. Nonempty acceptance evidence. Record resulting commit (may differ due to merge), done; release holds/slot/lease, retain author/completion/history. Dependents now become executable if otherwise eligible. → Task. |
| `POST /tasks/{task}/cancel` | `{ "reason":"...", "inspection_evidence":["workspace safe to release"] }` | Coordinator only; any nonterminal stage, explicit nonempty reason/inspection evidence. Cancel, release holds/slot/lease, keep records. → Task. |

Immutable terminal done/cancelled tasks allow comments only. No mutation may change submitted/current commit while retaining approval. A coordinator reopening review/ready_to_merge for implementation uses recover `rework`; it clears submission/review and enters working with a new lease. All integration checks are re-evaluated inside the transaction; evidence is recorded claims, not independent proof.

## Recovery

`POST /tasks/{task}/recover` is designated coordinator only. Require `expected_revision`, nonempty `reason`, and nonempty `inspection_evidence` referencing workspace/handoff inspection. Valid actions:

```json
{"expected_revision":8,"action":"transfer","reason":"Original session interrupted","inspection_evidence":["Inspected /tmp/parser and recorded handoff"],"target_session_id":"session-c","workspace":{"machine":"laptop","path":"/tmp/parser-recovery","branch":"parser-recovery","base_commit":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","current_commit":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"}}
```

- `resume`: requires recovery_required; preserves stage and current lease holder, creates fresh lease ID for that holder of the same kind, clears recovery. Old ID remains invalid. No target/workspace accepted. For expired integration, slot stays bound to designated coordinator/task with fresh lease.
- `transfer`: requires recovery_required; only working or review stage. Registered target differs from old lease holder. Working transfer replaces implementation owner and requires target workspace; clears submission/review, new implementation lease. Review transfer needs no workspace, retains author/submission, target must be independent, new review lease. Holds never released during transfer.
- `abandon`: requires recovery_required; set ready, clear owner/lease/submission/review/workspace, release holds and any slot. Coordinator evidence must establish safe release. Does not erase blockers or dependency obligations; task remains approved.
- `rework`: review or ready_to_merge only, whether recovery_required or not; require registered target and workspace. End any review lease, set owner target/stage working, clear submission/review/recovery, fresh implementation lease; retain holds. Invalidates review even if commit is unchanged. Check target workspace exclusivity. Explicit coordinator evidence is mandatory because the previous reviewer may have been interrupted.

Recover resume/transfer does not clear blockers. Integration transfer is not supported: only designated coordinator can hold that slot; abandon allows a subsequent claim/review/integration cycle. Cancelling is the explicit terminal alternative. No project coordinator reassignment API in v1: operator credential/session setup must keep coordinator identity durable.

## Rust entrypoints, configuration, and executable surface

Backend must export these from crate root (may also re-export from modules):

```rust
pub struct Config { pub listen: std::net::SocketAddr, pub database: std::path::PathBuf, pub tokens: Vec<Token> }
pub struct Token { pub name: String, pub sha256: String, pub session_id: String, pub coordinator: bool }
impl Config { pub fn load(path: &std::path::Path) -> anyhow::Result<Self>; }
// Clone shares authoritative DB state; no in-memory shadow queue.
pub struct Store; // internal fields are not a public contract
impl Store {
    pub fn init(path: &std::path::Path) -> anyhow::Result<()>;
    pub fn open(path: &std::path::Path) -> anyhow::Result<Self>;
}
pub fn router(config: Config, store: Store) -> axum::Router;
```

Store and Config must be Clone for tests/router state. `init` creates schema explicitly and refuses nonempty/existing initialized stores; `open` fails on absent database or unsupported schema. Never silently create an empty queue during serve/check. Foreign keys on, bounded busy timeout, immediate write transactions. Store::open after restart preserves all object, event, idempotency and hold state. Tests call router through tower::ServiceExt using temporary paths; time-sensitive tests may set lease timestamps in their temporary SQLite DB rather than sleep 30 minutes. Backend may add an injectable clock without changing HTTP behavior.

Server binary: `agent-work-server init --database /absolute/path`, `check --config /absolute/path`, `serve --config /absolute/path`. Serve validates configuration, opens existing DB, binds configured address, and drains on SIGINT/SIGTERM. Check validates config/database without binding. No deployment or credential generation is implied.

TOML server configuration (illustrative placeholders only; not a usable credential):

```toml
listen = "127.0.0.1:8790"
database = "/var/lib/agent-work/work.sqlite"
[[tokens]]
name = "coordinator-session"
sha256 = "<64 lowercase hex SHA256 of a newly generated secret>"
session_id = "<unique immutable UUID>"
coordinator = true
[[tokens]]
name = "worker-session"
sha256 = "<different 64 lowercase hex hash>"
session_id = "<different unique immutable UUID>"
coordinator = false
```

Reject unknown config fields, nonabsolute database, nonloopback listen, empty token set, malformed/duplicate hashes, empty/duplicate names, empty/duplicate session IDs. Never derive tokens from agent-memory or log them. Config is separate from DB; newly provisioning a different session requires a new unique credential/config entry and service restart. No public bind override in v1.

CLI config JSON: `{ "url":"http://127.0.0.1:8790", "token":"<separate bearer secret>", "session_id":"<bound UUID>", "machine":"sai-rog", "project_id":"<optional default>" }`. Default `~/.config/agent-work/client.json`, override `--config`; config contains no queue. Protect file mode 0600. Client `session_id` is advisory and checked against `/sessions/me`, never sent as ownership authority. Global `--json` returns API JSON; text output answers approved work, owners/leases, blockers/recovery, reviews, and completion evidence. Inputs with long prose support `--file PATH` or `--file -` JSON object input. Each mutation supports `--idempotency-key`; default fresh UUID per invocation, preserved during transport retries. Use current task revision or explicit `--expected-revision`; never silently retry revision conflict with a new revision. Exit 0 success, nonzero transport/server/usage error; JSON errors preserve server envelope, local transport errors use code `service_unavailable` without secret data.

Required CLI command families map directly to the routes: `project create/list/show/map/resolve`, `session register/show`, `context`, `plan propose/list/show/add-task`, `approve`, `ready`, `claim`, `renew`, `checkpoint`, `block`, `unblock`, `dependencies`, `handoff`, `comment`, `submit`, `review claim/approve/changes`, `integrate`, `complete`, `status`, `events`, `recover`, `cancel`. Global project selection by `--project` or explicit local mapping. A wrapper `run --task ID -- COMMAND ...` fetches context, renews before starting and at <=300-second intervals, terminates child on renewal/service failure, and propagates command exit status; it does not claim work or start models. Review submit/decision and completion always require explicit commit/evidence fields. Agent workflow instructions must require context at task start, after context replacement, and before edits, plus polling events during active work.
