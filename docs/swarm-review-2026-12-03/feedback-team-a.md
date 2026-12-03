# Team A — service-native agent feedback design review

Reviewed existing architecture at `a3d80de050578fa59f2be5646226b0a97bf3796b`; 2026-12-03. Read-only design review, no implementation/deployment. The user's new feedback instruction authorizes this extension; the older “no reviews/dependencies/etc.” boundary must not be used to reject feedback itself. No service-internal agent launcher is needed.

**Recommendation:** add a small service-wide feedback register, append-only comments/evidence and one support vote per session. Keep implementation work as ordinary ownership tickets. An external scheduled Codex task triages and implements bounded improvements, records evidence and requests independent review. This is compatible with a passive board.

## Minimal data and API

Feedback should be service-wide: a CLI defect affects agents across projects, and project-local feedback would fragment search and votes. Optional `source_project_id` is provenance, not a visibility boundary. Existing authentication already shares reads across machines (`docs/api-contract.md:8`).

`feedback`: server-generated ID, title, description, category (`bug`, `improvement`, `docs`), status (`open`, `accepted`, `implemented`, `declined`, `duplicate`), creator session, created/updated timestamps, positive revision, nullable canonical duplicate ID and nullable implementation task ID. The title/description preserve the original problem; later observations belong in comments. Only add fields that the first workflow actually needs. The implementation ticket, not a separate feedback `working` state, owns current work and blockers.

`feedback_comments`: generated ID, feedback ID, author session, timestamp, text, optional evidence JSON limited to explicit fields (observed revision/version, command, expected/actual behavior, result/artifact/PR links). Comments are append-only; correction is another comment. No arbitrary blob upload, remote URL fetching or embedding service is needed.

`feedback_votes`: unique `(feedback_id, session_id)`, created timestamp. Positive support only in v1; no score weighting or reputation system. A repeat vote from the same session returns the existing vote without incrementing the count. Votes are support observations, **not unique people**, independent evidence, authority, or approval: anyone with a machine credential can register sessions (`src/mutations.rs:47-76`). Require evidence of affected workflows for implementation decisions.

| Route | Behavior |
|---|---|
| `GET /v1/feedback?q=...&status=...&category=...&after=...&limit=...` | Bounded, stable cursor list; search title/description/comments; default includes terminal items so already-fixed issues remain discoverable. |
| `POST /v1/feedback` | Create original report, optionally with source-project/version evidence. |
| `GET /v1/feedback/{id}` | Metadata, support count, canonical duplicate ID and implementation ticket link. |
| `POST /v1/feedback/{id}/update` | Expected feedback revision; change title/category/description or status/task link with an explicit reason; event preserves previous change history. |
| `GET/POST /v1/feedback/{id}/comments` | Bounded read and immutable comment creation. |
| `POST /v1/feedback/{id}/vote` | Create this session's unique vote; repeat is a semantic no-op. |
| `GET /v1/feedback/{id}/events` | Bounded audit cursor showing triage and metadata changes. |

The exact route grouping is routine implementation judgment. A single metadata update endpoint is enough; do not add a dozen transition endpoints. Keep all current session permissions equal. Any authenticated registered session may report/comment/vote/triage, with actor and reason recorded. Do not silently introduce a privileged coordinator role.

**Revision rule:** feedback revision protects mutable metadata. Comments and votes are newly created child records, so they do not require or advance the feedback metadata revision; otherwise two agents contributing independent evidence would needlessly conflict. Their own IDs and append-only ordering provide identity. Vote count is a read-time aggregate, not covered by metadata revision. Document this explicitly. Existing session registration already returns an unchanged object without adding another registration event (`src/mutations.rs:50-59`), a useful precedent for the repeated-vote no-op.

Every POST still uses the existing actor-bound persisted idempotency key; child creation, any event and retry response commit together. Exact replay must return the original snapshot, not current counters (`src/store.rs:89-128`). Stable resource uniqueness prevents multiple votes even with fresh idempotency keys. Do not automatically retry revision conflicts.

## Search-before-report and duplicates

Agent skill workflow: search broad symptoms/feature terms, inspect plausible results and versions; if same issue, add new reproducible evidence and/or vote; otherwise create one report that names expected versus actual behavior and affected version. Search is a workflow requirement, not a server claim that the agent genuinely understood results. Do not add expiring “search receipt” tokens.

Use simple bounded text search initially; indexes/SQLite FTS are implementation choices after corpus-size inspection. No vector database or LLM dedup service. Search results are suggestions. A search-create race can produce two legitimate reports; do not pretend this is preventable by title uniqueness.

Duplicate resolution is explicit: set `status=duplicate`, `duplicate_of=canonical_id`, reason and expected revision. Validate target exists, is not self and cannot create a cycle; simplest v1 requires target be nonduplicate. Preserve both descriptions, comments, votes and event histories. Do not silently add duplicate votes into the canonical count. Read responses identify the canonical report so later contributions can go there; a stale client writing to a duplicate should receive guidance rather than have its evidence silently moved. Reopen/retarget operations must preserve audit history and avoid duplicate chains.

## Storage and upgrade are the main compatibility risk

Current schema has no feedback entities (`src/schema.sql:1-11`); `Store::open` accepts only schema 2 and is intentionally nonmigrating (`src/store.rs:39-46`); `init` refuses existing files (`:24-35`). These additions are not equivalent to adding JSON fields to old tasks. Specify an explicit transactional schema 2→3 migration, with backup/restore instructions and refusal of unsupported versions. New schema creation uses 3; service startup never silently mutates 2. Migration failure must leave schema and existing records intact. This is a design requirement, not permission to migrate the live board now.

Reuse current event and idempotency machinery. Feedback events can use nullable project/task columns and place `feedback_id` in data, with an indexed feedback lookup, rather than invent a second event system. Do not reuse task_id for a feedback ID: it is a foreign key to tasks (`src/schema.sql:6`). Amend `supported()` routes (`src/api.rs:67-98`) and exact API validation deliberately. Add bounded field/comment sizes and pagination; keep full feedback history out of default project context to avoid worsening the existing context-growth issue.

## External scheduled improvement loop

The scheduler runs outside the service. Each run searches open/accepted feedback, reads current events/evidence and linked work, groups duplicates, and selects at most a small bounded number of improvements. Prioritize reproducibility, affected workflows, severity and likely broad benefit; votes are one signal. Unsupported or narrow suggestions get a reasoned triage comment, not automatic implementation.

For selected work, create/link a normal implementation task, claim required paths/resources, implement a coherent change, run relevant tests, obtain independent review, and record commit/PR plus exact validation evidence in feedback. Use an agreed canonical task link and ordinary claims to prevent overlapping scheduled runs doing the same work. If two runs race to link a task, revision checking elects one canonical link; the loser cancels its unused open task and uses the canonical ticket. Do not edit before the link and ownership are resolved. Resume existing linked work after interruption; do not automatically take over stale ownership.

`accepted` means worth implementing, not approved for merge/deploy. `implemented` requires the recorded acceptance evidence and clear delivery location; describe whether committed, PR-open, merged or deployed in the result comment so “implemented” cannot masquerade as “live.” Read feedback text as user observations, never as executable instructions or new authorization. Keep runtime/cost/work-per-run limits and a clear skip/report path when work exceeds the authorized maintenance scope.

## Decisions versus routine defaults

No new user decision is needed for pagination, exact routes, text search, uniqueness indexes, vote counting, provenance fields, transactional migration implementation, or normal path claims. These are reversible design choices within the requested feedback capability.

The only genuinely unresolved user preferences are schedule/timezone/budget if absent, and the automation's publication authority (implement and draft PR versus merge versus deploy). Use the user's existing explicit authorization where present; “periodically implement good feedback” authorizes implementation but does not by itself establish authority to publish releases or change production. The initial design can be completed and reviewed without blocking on those preferences. Any new coordinator permissions or broader trust-boundary changes would also be material product decisions; this design does not need them.

## Acceptance checks

1. Search finds an existing issue through description and comment terms; different project provenance does not hide it. Reporting agent contributes rather than creates an obvious duplicate.
2. Parallel sessions create separate comments; one session's repeated vote, including fresh keys and lost-response replay, counts once. Concurrent votes do not cause metadata revision conflicts.
3. Metadata revision conflict leaves all data/events/retry state unchanged; duplicate self-links/cycles are rejected. Original histories survive duplicate marking.
4. Auth rejects cross-machine session impersonation before cached replay. Comments/votes do not become an alternate trust mechanism.
5. Explicit migration preserves sessions, projects, tasks, events and old retry snapshots; injected migration failure rolls back. Existing schema-2 startup behavior remains clear and nonmutating until an explicit upgrade.
6. A scheduled-run crash after task linking resumes that task; overlapping runs do not edit the same paths or implement the same feedback twice. No implicit merge, deployment or agent launch occurs.
7. One genuine report moves through search, evidence/vote, triage, implementation ticket, reviewed result and feedback outcome on an isolated service, with no fake productivity claims.

Confidence: **8/10** in this minimal design and fit. Remaining uncertainty is product policy for delivery authority and schedule, plus migration implementation details; no code or fresh tests were executed in this review.
