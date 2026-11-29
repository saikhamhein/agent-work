# Agent Work: shared ownership visibility

Current scope, 2026-11-25. This replaces the original orchestration brief. Old requirements and implementation remain in Git history only.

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
- Fresh minimal schema uses SQLite user_version 2. Explicit initialization; opening absent/old/unknown databases fails without mutation. New task fields are additive JSON data; older schema-2 tickets read as resources=[] and stale_after_seconds=1800 without rewriting stored data. No database migration is needed.

The service coordinates declared work cooperatively. It cannot prevent direct filesystem/Git edits or prove that reported progress is true. Project identity comes from explicit mappings, not directory names or Git remote inference.

## Acceptance

- Simultaneous claims produce one owner; overlapping paths fail atomically, disjoint paths proceed concurrently.
- Owner-only writes, revision conflicts, idempotent retries, and separate chat ownership identities are enforced. Machine credentials cannot select sessions registered to another machine; the machine is the authentication trust boundary.
- Reads do not refresh ownership. Stale work remains held; takeover requires another actor, stale state, reason, and expected revision.
- A stale original owner may checkpoint normally before takeover; superseded owners cannot update afterward.
- Restart preserves tickets, owners, progress/blockers, history, and retry responses; outages fail explicitly.
- Separate clones/worktrees map to the same project; context answers who owns what, progress/blockers, and freshness.

No plans/approvals, coordinator roles, priorities, dependencies, reviews, integration slots, evidence gates, leases/renewal, command wrapper, model runner, dashboard, or compatibility stubs remain in the current product. Git and agent startup stay with existing tools. Deployment and a real active-session pilot require their own verified operational evidence.
