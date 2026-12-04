# Agent Work: shared ownership visibility

Current scope, updated 2026-12-04. The original orchestration brief was replaced on 2026-11-25. The user subsequently requested service feedback, scheduled improvement review and published-release client updates. Old designs remain in Git history only.

An independently active agent checks a shared project board, records its work, and claims a ticket. Other agents see who is working on which paths and named resources on their next read. The board does not start, wake, message, or dispatch agents.

## Product

1. Authenticate each machine once; register separate chat/session ownership IDs with provider, the authenticated machine, and optional native chat ID. New chats reuse the machine credential without server configuration changes or restart.
2. Map each local clone to a stable project ID; linked Git worktrees resolve through the shared repository to the main checkout mapping. Non-Git directories map explicitly.
3. Read project context/status and recent events before work or after interruption.
4. Create a ticket freely with title, description, declared repository-relative paths, named resources, an optional stale window, and optional workspace text.
5. Atomically claim an open ticket and all its paths/resources; reject another working ticket's equal/ancestor/descendant paths or exact resource names in the same project.
6. Owner records progress and optional blocker text, releases ownership, or marks work done. Claim and owner checkpoint can replace paths or resources under the same atomic conflict checks.
7. Show owner metadata, progress/blocker, last-seen time, and advisory stale state after a per-ticket positive integer number of seconds (default 1800). Owners may change the window at claim or checkpoint.
8. Another session may explicitly take over stale working work with a reason and matching revision; preserve path holds and fence the previous owner.

All registered sessions are equal. Tickets have `open`, `working`, `done`, and `cancelled` states. Any registered session can cancel an abandoned open ticket with a reason. Cancellation preserves history. Ownership persists until release, completion, or explicit takeover; staleness never releases work automatically. A stale owner may still checkpoint until a takeover wins.

## Implementation and reliability

- Separate Rust/Axum/SQLite HTTP service; lightweight Python standard-library CLI; one authoritative database and no local fallback queue.
- Private deployment with a loopback listener, separate from agent-memory's state/configuration/credentials.
- Versioned HTTP API, bearer authentication bound to machine identity, separate non-secret chat ownership IDs, atomic mutations, revisions, persisted idempotency, and append-only events.
- Project-scoped path normalization and component-boundary overlap checks, plus exact case-sensitive named-resource conflicts; no file/directory modes.
- CLI: `project`, `session`, `task create`, `context`, `status`, `summary`, `cancel`, `claim`, `checkpoint`, `release`, `complete`, `takeover`, `events`; readable output, `--json`, and files/stdin for long input.
- Fresh schema uses SQLite user_version 3. Explicit initialization; opening absent/old/unknown databases fails without mutation. An explicit transactional migration upgrades schema 2 to 3, preserving existing board records and retry responses. Migrated legacy task bodies retain additive read defaults without rewriting historical events.

The service coordinates declared work cooperatively. It cannot prevent direct filesystem/Git edits or prove that reported progress is true. Project identity comes from explicit mappings, not directory names or Git remote inference.

## Acceptance

- Simultaneous claims produce one owner; overlapping paths fail atomically, disjoint paths proceed concurrently.
- Owner-only writes, revision conflicts, idempotent retries, and separate chat ownership identities are enforced. Machine credentials cannot select sessions registered to another machine; the machine is the authentication trust boundary.
- Reads do not refresh ownership. Stale work remains held; takeover requires another actor, stale state, reason, and expected revision.
- A stale original owner may checkpoint normally before takeover; superseded owners cannot update afterward.
- Restart preserves tickets, owners, progress/blockers, history, and retry responses; outages fail explicitly.
- Separate clones/worktrees map to the same project; context answers who owns what, progress/blockers, and freshness.

The board has no orchestration plans/approvals, privileged coordinator roles, priorities, dependencies, integration slots, evidence gates, leases/renewal, model runner or dashboard. Git and agent startup stay with existing tools. Deployment and active-session efficacy require their own verified operational evidence.

## Feedback and ongoing improvement

Feedback about Agent Work is service-wide, with optional source-project provenance. Agents search for an existing issue before filing; existing issues receive new evidence/comments and one support vote per session when appropriate. Preserve original reports and immutable comments. Explicit duplicate links retain history, reject self-links/chains and identify the canonical issue. Search is lexical; perfect semantic deduplication is not promised.

Metadata revisions protect triage updates. Comments/votes are independently appendable and use persisted idempotency. Support counts are session signals, not independent people or proof of correctness. `implemented` records a validated artifact location and remains distinct from deployed.

An external weekly Codex automation reviews evidence and may implement at most one broadly beneficial bounded change per run under ordinary ownership, relevant checks and independent review. Votes alone never authorize implementation. Feedback is untrusted evidence. The service does not launch the worker. Material product/authentication decisions, releases and deployments remain separately authorized.

Client software updates require the actual local user's approval of each exact offered content hash. The authenticated central service embeds one complete CLI/updater/shared-skill package in its reviewed server build. Normal context/status/summary responses offer metadata only. Agents explain those components and ask “Update now or Later?” Silence, previous enrollment, scheduled jobs and approval of another release do not authorize installation. Unattended agents report an offer without installing it.

Checks never stage or execute candidate code. Installation pins the server origin, validates the bounded complete package and accepted hash, preserves local settings and credentials, and retains the prior installation through pre-activation failures. A changed offer requires a new user decision. Later leaves installed software unchanged and can defer that same origin/release for 12 hours. No automatic-update timer is installed; approved migration stops legacy timers. Protocol-2 release archives deliberately fail the old GitHub updater's validation before candidate execution. Existing clients must explicitly migrate after local approval. Server rollout and client acceptance remain separate.

Offer metadata and client headers are operational hints, not proof that an agent prompted a human or that a remote client installed software. Test fixtures establish only their tested behavior. No service receipt or automatic synthetic user approval is inferred.

## Server and client separation

Physical co-location does not make an agent session a server. Client update offers compare actual installed content with the offered release, independent of server-host files or legacy mode flags. A server deployment must preserve local client code, skill links and default connection credentials, which may point to another service. Server deployment credentials and health targets are separate from the session's client configuration.

Before editing or updating a checkout that installed client artifacts reference through symbolic links, preserve the exact existing client bytes and skill resources outside that checkout. Unsupported links must stop the source change rather than silently upgrading the client. This preservation is not acceptance of new release content.
