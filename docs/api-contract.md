# Agent Work API v1 — shared ownership board

Authoritative minimal contract, 2026-11-30. This replaces the former orchestration API; old routes/config fields are removed. Implementation handoff: backend, CLI, and QA follow these shapes.

## Conventions and reliability

- All routes have prefix `/v1`. JSON is UTF-8/snake_case; project/task IDs are server-generated UUIDs, and chat session IDs are non-secret client-selected identifiers; revisions are positive integers starting at 1; timestamps are UTC RFC3339 to seconds. Reject unknown mutation/config fields and invalid types. Required strings must be nonempty after trimming and contain no NUL.
- Every route requires `Authorization: Bearer SECRET`, bound to one machine. Config stores SHA256 hashes only and permits one credential per machine. All routes except `GET /health`, `GET /client-release`, and `GET /client-release/offer` also require exactly one `X-Agent-Session` header (nonempty ASCII, at most 256 bytes), selecting a chat's ownership ID. Registered IDs must belong to the authenticated machine, checked before reads, writes or cached replay. Session registration creates new IDs on that machine; all other writes require a registered session. Chats sharing the machine credential use separate IDs; this is cooperative ownership within a trusted machine, not secret authentication between chats. Reads are shared across authenticated machines; no project privacy partition.
- Every POST requires nonempty `Idempotency-Key` (<=128 characters). Mutating an existing primary object requires integer `expected_revision`; creation of sessions/projects/tasks does not. Mapping writes use the project revision. Successful mutations increment the primary revision once and append an event atomically.
- Use one SQLite immediate transaction for ownership/revision/path checks, state changes, event, and retry response. Failed actions leave all records unchanged. Server time determines freshness. Reads never mutate objects, timestamps, revisions, or events.
- Persist successful status/body by authenticated actor plus key, bound to method, canonical path, and parsed JSON body (object order irrelevant). Exact retries return the original response before current revision/owner checks, without another event. Changed request with the same key fails. Failures are not cached. Old replayed responses are snapshots: read current context before editing.
- Success returns objects directly: 201 for a new session/project/task, 200 for reads/actions. Lists are `{"items":[],"next_after":null}` except events below. No DELETE routes or automatic retries/takeover. Outage is an explicit CLI failure; no local queue.

Error envelope:
```json
{"error":{"code":"path_conflict","message":"Session S holds path src on ticket T. Inspect its progress and history.","details":{"task_id":"T","owner_session_id":"S","path":"src","current_revision":3}}}
```
Codes: 400 `invalid_request`; 401 `unauthorized`; 403 `forbidden`; 404 `not_found`; 409 `revision_conflict`, `idempotency_conflict`, `invalid_state`, `ownership_conflict`, `path_conflict`, `resource_conflict`, `not_stale`; 500 `internal_error`. Include `current_revision` for revision conflicts and conflicting task/owner/path for path conflicts; resource conflicts include task/owner/resource/current_revision. No secrets, SQL, or internal exceptions in errors. Malformed JSON/missing keys use the same envelope. Unknown/removed routes return 404.

## Exact objects

Session:
```json
{"id":"S","provider":"codex","machine":"sai-rog","native_chat_id":null,"created_at":"2026-11-25T03:00:00Z"}
```
Project:
```json
{"id":"P","name":"example","revision":1,"created_at":"2026-11-25T03:00:00Z"}
```
Mapping:
```json
{"project_id":"P","machine":"sai-rog","checkout_path":"/home/sai/example","created_by":"S"}
```
Task (all fields always present; nulls are literal JSON null):
```json
{"id":"T","project_id":"P","title":"Parser work","description":"Handle empty input","paths":["src/parser.rs"],"resources":[],"stale_after_seconds":1800,"status":"working","owner_session_id":"S","owner_last_seen_at":"2026-11-25T03:00:00Z","stale":false,"workspace":"/tmp/parser-work","summary":"Investigating empty input","blocker":null,"revision":2,"created_at":"2026-11-25T03:00:00Z","updated_at":"2026-11-25T03:00:00Z"}
```
`status` is `open`, `working`, `done`, or `cancelled`. Cancelled tickets are terminal and unowned. Their summary records the cancellation reason. `resources` defaults to []; `stale_after_seconds` defaults to 1800 and is a positive signed 64-bit integer, configurable at creation, claim, or owner checkpoint. `description` may be empty. `workspace` is optional free text, not a Git/worktree assertion. `summary` defaults empty; `blocker` is text or null and does not gate actions. Open tasks are unowned. Done tasks retain the completing owner's ID/last-seen time and completion summary for visibility. Only working tasks hold paths and resources; only working tasks can be stale.

Event:
```json
{"id":42,"project_id":"P","task_id":"T","actor_session_id":"S","kind":"task.checkpointed","data":{"summary":"Progress","revision":3},"created_at":"2026-11-25T03:00:00Z"}
```
IDs are globally increasing integers. `project_id`/`task_id` can be null for non-task actions. `data` contains action input fields excluding expected_revision, resulting revision where applicable, and relevant created IDs; takeover also includes `previous_owner_session_id`. Events are append-only. Kinds: `session.registered`, `project.created`, `project.mapped`, `task.created`, `task.claimed`, `task.checkpointed`, `task.released`, `task.completed`, `task.cancelled`, `task.taken_over`.

## Registration, mapping, and reads

| Route | Request / exact response |
| --- | --- |
| `GET /health` | `{"status":"ok","api_version":1}` after database access succeeds. |
| `GET /summary` | Server-wide task counts and current claims grouped by owner session. Requires a registered session. |
| `POST /sessions` | `{"provider":"codex","machine":"sai-rog","native_chat_id":null}` → Session; native_chat_id optional, defaults null. ID comes from `X-Agent-Session`; body machine must match credential. Matching existing registration returns existing Session (200); changed immutable metadata fails 409 invalid_state. Any machine credential can register multiple chats without changing server config or restarting. |
| `GET /sessions/me` | Session; 404 if not yet registered. |
| `POST /projects` | `{"name":"example"}` → new Project, any registered actor. |
| `GET /projects` | List of Projects ordered creation/id. |
| `GET /projects/{project}` | Project. |
| `POST /projects/{project}/mappings` | `{"expected_revision":1,"machine":"sai-rog","checkout_path":"/home/sai/example"}` → updated Project. Require actor's registered machine. Global unique normalized (machine,path) maps to one project; conflicting remap is 409 path_conflict. |
| `GET /projects/{project}/mappings` | List of Mappings. |
| `GET /projects/resolve?machine=M&path=ABSOLUTE_PATH` | Project for exact normalized mapping, 404 if absent with project list, project map and --project guidance and machine/path details. |
| `GET /projects/{project}/tasks` | List of Tasks ordered creation/id ascending; optional `status=open|working|done|cancelled` filter; invalid filter 400. |
| `GET /tasks/{task}` | Task with freshness derived at read time. |
| `GET /projects/{project}/context` | Context shape below. |
| `GET /projects/{project}/status` | Same shape as context. |
| `GET /projects/{project}/events?after=0&limit=100` | `{"items":[Event],"next_after":42}` ascending exclusive cursor; default limit 100, range 1..500. Optional task_id filter must belong to project. Cursor is last returned ID or input after when empty. |

Context/status have these board fields plus additive `client_update` metadata described below; sessions contains the current actor plus all task owners, deduplicated and sorted by ID:
```json
{"project":{"id":"P","name":"example","revision":1,"created_at":"2026-11-25T03:00:00Z"},"session":{"id":"S","provider":"codex","machine":"sai-rog","native_chat_id":null,"created_at":"2026-11-25T03:00:00Z"},"tasks":[],"sessions":[{"id":"S","provider":"codex","machine":"sai-rog","native_chat_id":null,"created_at":"2026-11-25T03:00:00Z"}],"latest_event_id":0}
```
Tasks use the ordering above. `latest_event_id` is the greatest event ID for this project, or 0. Unregistered context/status actor returns 403 forbidden (session registration required).

Mappings normalize absolute paths lexically (slash/backslash to slash, remove empty/dot components, reject parent traversal/NUL; preserve root). No symlink resolution by server. CLI resolves a local checkout root, then follows git-common-dir and Git's main worktree record to find the shared main checkout (or common directory for a bare main repository). project map registers that shared root, so one mapping covers linked worktrees including .claude/worktrees/<name>. Resolve first honors an existing exact worktree mapping, then tries the shared root only on not_found. With separate Git metadata, the shared key may be the common directory. After exact and shared misses, a configured core.worktree can identify a legacy main-checkout mapping. For legacy separate metadata with no back-reference, explicitly map the same project once to the shared key. Clones remain distinct; non-Git directories use their absolute directory. Missing mappings explain how to find the ID with project list and use project map --project ID or --project ID. No name/remote inference or silent remapping.

#### Optional active context

`GET /projects/{project}/context?view=active` and the equivalent `/status` select **every open or working task** in the project, including blocked and stale claims. They add `"view":"active"` to confirm support. Ordering remains creation time then ID; `sessions` contains the current actor and selected task owners. `latest_event_id` still covers all project events, including terminal history. Reads never refresh ownership.

Omitting `view`, or using `view=all`, retains the full default response without a view marker. Other values return 400. Full task lists, individual task reads and events retain terminal history. The active response is bounded by active work, not by a fixed page size: there is no truncation that could hide a hold. SQLite uses the existing project index and filters states before loading bodies, but still examines same-project history; constant-time reads are not promised and no schema migration is introduced.

The CLI supports `context --active` and `status --active`; the latter is mutually exclusive with `--task` and `--status`. Text output labels omitted terminal history. An older server may ignore the query: without the active marker, the new CLI returns `upgrade_required`, advising a server upgrade or full-history read. Existing clients and default commands remain compatible.

## Server-wide summary

`GET /v1/summary` reads all projects in a single database snapshot. `as_of` is the server's UTC timestamp used to evaluate freshness for every claim in the response.

```json
{
  "as_of": "2026-11-25T03:00:00Z",
  "totals": {"open":1,"working":0,"done":0,"cancelled":0,"blocked":0,"stale":0},
  "projects": [
    {
      "project": {"id":"P","name":"example","revision":1,"created_at":"2026-11-25T03:00:00Z"},
      "counts": {"open":1,"working":0,"done":0,"cancelled":0,"blocked":0,"stale":0}
    }
  ],
  "owners": []
}
```

- `open`, `working`, `done`, and `cancelled` are task-state counts. A working task whose blocker contains a non-whitespace character contributes to `blocked`. A working task whose stale window has elapsed contributes to `stale`. A task can count toward both.
- `projects` contains every Project, including projects with all counts zero, in creation time and ID order.
- Each entry in `owners` has `session` (a Session) and `tasks` (the full Task objects currently claimed by that session across all projects). Owners are sorted by session ID. Their tasks are sorted by creation time and ID. Stale claims appear under their current owners.
- Use the same machine bearer token and matching registered `X-Agent-Session` as for project context. The request does not change sessions, tasks, or history.

## Paths and ownership

- `paths` is an array of repository-relative strings, default empty; empty means no path conflict hold. Normalize slash/backslash, remove empty/dot components, reject any `..`, absolute/drive/UNC/NUL path or empty result. `.` denotes the whole repository. Store sorted unique normalized values; redundant descendants within one task are allowed.
- Two working tasks in one project conflict if paths are equal or either is a component ancestor of the other; `src` conflicts with `src/a.rs`, not `src2`. `.` conflicts with every declared path. Paths in different projects do not conflict. No modes, workspace exclusivity, or filesystem enforcement. Case/symlink aliases remain cooperative limitations.
- `resources` is an array of exact case-sensitive names (for example `board:imx95`), default empty. Names must be nonempty strings without surrounding whitespace or control characters; sort and deduplicate them. Names do not undergo path normalization or ancestor matching and do not conflict with filesystem paths. Only exact names held by another working task in the same project conflict (`resource_conflict`). These are cooperative board declarations, not integration with external reservation tools.
- Claim atomically checks open/unowned state and all paths/resources, then sets working/owner/owner_last_seen_at. Ownership persists. A working task is stale iff `server_now - owner_last_seen_at >= task.stale_after_seconds`. No lease, expiry transition, automatic release, sweeper, or renew action exists.
- Only claim, owner checkpoint, takeover, and owner completion set owner_last_seen_at. Another session's registration, read, mapping, or task activity cannot refresh it. A stale owner may checkpoint normally until takeover commits.

## Task writes

Every action below returns the complete Task. Existing-task bodies require expected_revision. Owner checks and revisions fence old owners; stale status does not itself revoke authority. Done and cancelled tasks are immutable.

Claim and checkpoint accept optional `paths` and `resources` arrays. Each supplied array replaces that entire list. An omitted array preserves its current value and an empty array clears it. The server normalizes the declarations and checks the resulting holds in the same transaction as the claim or owner checkpoint. On conflict the previous revision, progress, freshness and all holds survive. The error identifies the holding ticket and session. Inspect that ticket’s progress and history before retrying the same requesting ticket with scope limited to disjoint work. The event records the normalized lists supplied.

| Route | Body | Rules |
| --- | --- | --- |
| `POST /projects/{project}/tasks` | `{"title":"Parser work","description":"Handle empty input","paths":["src/parser.rs"],"resources":["board:imx95"],"stale_after_seconds":7200,"workspace":"/tmp/parser-work"}` | Any registered session; only title required. description defaults empty, paths/resources empty, stale_after_seconds 1800, workspace null. Create open/unowned, owner_last_seen_at null, stale false, summary empty, blocker null. No path/resource holds before claim. |
| `POST /tasks/{task}/claim` | `{"expected_revision":1,"workspace":"/tmp/parser-work"}` | Open/unowned only; optional workspace and stale_after_seconds replace existing values, absent preserves them. Atomic path/resource overlap check; working/owner actor, fresh last-seen. |
| `POST /tasks/{task}/checkpoint` | `{"expected_revision":2,"summary":"Progress","blocker":null,"workspace":"/tmp/parser-work"}` | Working owner only, including stale owner. Summary required nonempty. Omitting blocker preserves it. Null, empty text, and whitespace-only text clear it to null. Other text is stored verbatim. Optional workspace/stale_after_seconds replace; absent preserves. Refresh last-seen. |
| `POST /tasks/{task}/cancel` | `{"expected_revision":1,"reason":"Duplicate ticket"}` | Any registered session may cancel an open, unowned task. Set status to cancelled and summary to the reason. Record the actor in `task.cancelled`. |
| `POST /tasks/{task}/release` | `{"expected_revision":3,"reason":"Handing off"}` | Working owner only, reason required. Set open, owner/last-seen/workspace/blocker null, summary = reason; free path/resource holds. |
| `POST /tasks/{task}/complete` | `{"expected_revision":3,"summary":"Finished parser work"}` | Working owner only, summary required. Set done, keep owner/workspace, set completion summary and last-seen now, clear blocker; free path/resource holds. No commit/evidence field or approval gate. |
| `POST /tasks/{task}/takeover` | `{"expected_revision":3,"reason":"Inspected old workspace; continuing work","workspace":"/tmp/replacement"}` | Working task, different registered actor, stale at transaction time; reason required. Preserve path/resource holds and stale window throughout transfer; replace owner, refresh last-seen, clear summary/blocker, workspace supplied or null. Record previous owner and reason in event. No automatic takeover. |

Wrong working-task owner is 403 forbidden; claim on non-open / owner action on non-working / cancel on non-open is 409 invalid_state; takeover by current owner is 409 ownership_conflict; takeover before stale is 409 not_stale. Revision mismatch is 409 revision_conflict. Validate expected revision before state/owner checks after authentication and basic input validation. An ownership or state error on a working ticket identifies its owner and current revision. A stale claim still holds its scope. Before taking it over, inspect the owner’s progress, workspace and event history, then submit the inspected revision and a reason. Concurrent old-owner checkpoint vs takeover: first transaction advances revision; loser fails. Takeover retry returns its stored response without refreshing freshness again.

## Public Rust/config/CLI boundary

Crate root exports Clone `Config { listen: SocketAddr, database: PathBuf, tokens: Vec<Token> }`, Clone `Token { name: String, sha256: String, machine: String }`, Clone `Store`, `Config::load(&Path)->anyhow::Result<Config>`, `Store::init(&Path)->anyhow::Result<()>`, `Store::open(&Path)->anyhow::Result<Store>`, and `router(Config,Store)->axum::Router`.

Server: `init --database ABSOLUTE_PATH`, `migrate --database ABSOLUTE_PATH`, `check --config PATH`, `serve --config PATH`; graceful SIGINT/SIGTERM. SQLite user_version **3**. init refuses existing files; open/check/serve fail on absent/old/unknown schema without mutation. Explicit migrate upgrades schema 2 transactionally, preserves existing objects/events/retry snapshots, treats schema 3 as a no-op, and refuses missing/unsupported databases. Backup and rollout are separate operator actions. Foreign keys enabled, bounded busy timeout, immediate write transactions. Task reads supply missing resources=[] and stale_after_seconds=1800 for older schema-2 bodies without writing them. Current task reads also present legacy empty or whitespace-only blockers as null. Reads leave the stored task, input events and cached retry responses intact. Old cached responses can omit additive fields or show the original blank blocker. Tests use temporary databases; no real deployment/database migration is implied.

TOML config: listen (loopback SocketAddr), absolute database, tokens array with exactly name/sha256/machine. Reject empty tokens, malformed/duplicate 64-lowercase-hex SHA256 hashes, empty/duplicate names/machines, unknown fields (including session_id and coordinator), or nonloopback bind. Provision one credential per machine, separate from agent-memory. No secret output/logging.

CLI machine config is `{"url":"http://127.0.0.1:8790","token":"SECRET","machine":"sai-rog","project_id":"OPTIONAL_DEFAULT"}` in a mode-0600 file. The CLI selects `--config PATH` first, then a nonempty `AGENT_WORK_CONFIG`, then `~/.config/agent-work/client.json`. Config rejects session_id. Select chat ownership with global `--session-id ID`, then `AGENT_WORK_SESSION_ID` when the flag is absent. Registration without selection derives UUID5 from machine/provider/native chat ID or fresh UUID4 if the native ID is absent. It returns the ID without rewriting the machine config. Other commands require a selection; selected ID/machine are checked against server identity. No local task state. Preserve secret redaction and original request snapshots on ambiguous POST failures for exact manual retry, including original session ID/revision/key/body. No automatic transport retries.

Commands: `project create/list/show/map/resolve`, `session register/show`, `task create/show`, `context`, `summary`, `status [--task ID] [--status open|working|done|cancelled]`, `claim ID`, `checkpoint ID`, `release ID`, `complete ID` (alias `done`), `cancel ID`, `takeover ID`, `events`. Global --project/--config/--session-id/--json; mutations accept --file PATH or --file - JSON object, --expected-revision, --idempotency-key. Default key fresh UUID; fetch current revision if omitted, but never refresh/retry after conflict. Exit 0 success, nonzero usage/API/transport failure; JSON errors preserve envelope. Text context/status shows titles, owners with provider/machine/chat, paths, resources, workspace, summary, blocker, last-seen, stale flag and stale_after_seconds. Task creation accepts repeatable --resources NAME and --stale-after-seconds N; claim/checkpoint also accept --stale-after-seconds N. Agents check context at task start/after context replacement/before work and poll events during active turns; agent startup stays external.

## Service-wide feedback

Feedback is independent of project ownership. All registered sessions may report, comment, support and triage. `source_project_id` is optional provenance, not an access boundary. Requests use the same machine/session checks, POST idempotency and immediate transaction as task mutations. Feedback is excluded from ordinary project context; read it through the bounded endpoints below.

Feedback fields: UUID `id`; `title`; `description`; `category` (`bug|improvement|docs`, default `improvement`); `status` (`open|accepted|implemented|declined|duplicate`); `created_by` session; nullable `source_project_id`; `created_at`; `updated_at`; metadata `revision`; nullable `duplicate_of`, `implementation_task_id`, `implementation_ref`, `resolution`. Reads add `support_count` and `comment_count`. Title and description remain immutable in v1. Optional project/task links must refer to existing objects. Required text cannot be blank. Maximum lengths in characters: title 200; description/comment/reason 16,000; implementation reference 2,000.

Comment: integer `id`, `feedback_id`, `author_session_id`, `text`, `created_at`. Comments are append-only. Vote: `feedback_id`, `session_id`, `created_at`; a unique pair permits one support vote per session. Repeating a vote with a fresh key returns the original vote without a new event. An exact idempotent replay returns its original response snapshot.

| Method and route | Input and response |
| --- | --- |
| `GET /v1/feedback` | Optional `q`, `status`, `category`, `after`, `limit`; returns `{items:[Feedback],next_after:integer}`. |
| `POST /v1/feedback` | `{title,description,category?,source_project_id?}`; 201 Feedback. |
| `GET /v1/feedback/{id}` | Feedback with current counts; no query fields. |
| `GET /v1/feedback/{id}/comments` | Optional `after`, `limit`; bounded Comment list and numeric `next_after`. |
| `POST /v1/feedback/{id}/comments` | `{text}`; 201 Comment. |
| `POST /v1/feedback/{id}/vote` | `{}`; 200 Vote, including repeat support. |
| `POST /v1/feedback/{id}/update` | `{expected_revision,reason,status?,duplicate_of?,implementation_task_id?,implementation_ref?}`; 200 Feedback. |
| `GET /v1/feedback/{id}/events` | Optional `after`, `limit`; standard Event list and numeric `next_after`. |

Search includes all statuses unless filtered. It matches a literal case-insensitive substring in title, description or comments, using SQLite ASCII case folding. `%` and `_` are literal characters, not wildcards. Queries are bounded to 16,000 characters. List and comments default to 50 with maximum 100; events default to 50 with maximum 500. Cursors are nonnegative, exclusive, ascending numeric creation IDs; an empty page returns the input cursor. Continue until an empty page, not until a null cursor. Unknown/repeated query fields, invalid state/category, NUL or invalid limits fail. Search is not proof of semantic uniqueness.

Metadata updates require a nonempty reason and matching revision, then increment revision atomically and record the resulting triage fields. Comments and votes neither require nor increment metadata revision. Live counts are not fenced by that revision; triage must reread evidence. Setting `implemented` requires a nonblank implementation reference and reason describing validation. Presence checks do not verify the truth of an artifact or test result, and `implemented` does not mean deployed.

Duplicate targets must exist, differ from the source and not be duplicates. An issue with other issues pointing to it cannot itself become a duplicate. These checks occur within the mutation transaction and reject chain/cycle creation. Changing to a nonduplicate status clears `duplicate_of`. Existing descriptions/comments/votes/events survive. Comment/vote on a duplicate fails 409 `invalid_state` with `canonical_feedback_id` guidance; evidence is never silently moved and votes are never summed across linked reports.

Feedback audit events have null `project_id`/`task_id`, a `data.feedback_id`, and kinds `feedback.created`, `feedback.commented`, `feedback.voted`, `feedback.updated`. They reuse the append-only event table and are available through the per-feedback cursor route. Successful state changes and retry records commit together. These endpoints add no coordinator privilege, execution runner or automatic implementation action.

## Client software offers (protocol 2)

`GET /v1/client-release/offer` requires the existing machine bearer credential, without a session or database mutation. It returns metadata only:

```json
{"protocol":2,"release":"64-lowercase-hex-content-hash","approval_required":true,"available":true,"deferred":false,"components":["client","updater","skill"]}
```

The same object is added as `client_update` to authenticated health, project context/status and server-wide summary responses. Existing session requirements for board reads remain in force. The updated CLI renders a locally defined prompt explaining the components and asking the local user Update now or Later; the server does not send executable instructions. Old text renderers can ignore additive fields and are not claimed to prompt users.

`GET /v1/client-release` has the same bearer-only authentication and returns `{protocol:2,release,files}`. `files` contains exactly `agent_work.py`, `client-update.py`, and `SKILL.md`, each `{sha256,content}` with UTF-8 text. The package is compiled into the server, never read from request-selected paths or a mutable feedback record. The serialized response is limited to 2 MiB. The release identity is SHA-256 of the concatenation, in sorted filename order, of UTF-8 filename, NUL, lowercase file SHA-256, and newline. Changing any component changes the accepted identity. Both release routes reject nonempty query parameters and request bodies.

`X-Agent-Work-Client-Release` matching the current hash sets `available:false`. `X-Agent-Work-Deferred-Release` matching the offered hash with integer `X-Agent-Work-Defer-Until` strictly in the future and at most 12 hours ahead sets `deferred:true` for an outdated client. Invalid, duplicate or expired reminder headers do not suppress notices. The client scopes stored deferral to its pinned origin. These headers grant no capabilities, create no board events and are not installation approval, prompt acknowledgements or adoption telemetry.

The local user must explicitly accept the exact hash before enrollment or installation. An approval flag conveys that decision to the updater; it cannot independently prove a human supplied it. Host permission rules still apply. Check-only commands retrieve metadata without staging or executing candidate code.

Server-host location, local server configuration and legacy mode headers never exempt a client from the protocol-2 offer or local consent. Only the actual installed release identity and bounded explicit deferral control reminder availability. Deployment health checks use a dedicated credential configuration and do not repurpose a session's default client connection.
