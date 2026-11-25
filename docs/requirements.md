# Agent Work: centralized coordination for coding agents

## Summary

Build **agent-work**, a small service that lets Codex, Claude, and DeepSeek share an approved work queue, claim tasks, coordinate changes, and hand work through review and integration.

Follow agent-memory’s architecture: **one central HTTP service owns SQLite; every machine uses a lightweight CLI**. Use a separate repository, service, credentials, and database. Agent-memory continues holding preferences and lessons; agent-work holds current operational state.

The first version uses chat and CLI only. It coordinates existing sessions without launching models or waking idle chats.

## Workflow

1. **Approve work.** An agent records a proposed plan containing its scope, tasks, and acceptance criteria. The designated coordinator records the user’s approval with a reference to the approving message.
2. **Claim work.** Agents select approved, unblocked tasks. The server atomically grants ownership and reserves required resources; competing claims receive a conflict.
3. **Implement separately.** Each implementation task uses its own worktree or clone. The task records its workspace, branch, base commit, and current commit.
4. **Checkpoint and hand off.** Agents record concise progress, decisions, blockers, and next steps. Another session can retrieve this context after interruption or context replacement.
5. **Review independently.** A different session claims review of a specific commit. Requested changes return the task to implementation; approval applies only to the reviewed commit.
6. **Integrate serially.** The designated coordinator acquires the project’s integration slot, checks the reviewed commit and required validation, then merges under the project’s existing authorization rules.
7. **Record completion.** The coordinator records the resulting commit and acceptance evidence. Only then does the task become done and unblock dependents.

The coordinator may subdivide approved scope. Additional scope remains proposed until approved.

## Implementation

**Service and storage**

- Use Rust, Axum, and SQLite, following the existing project’s implementation patterns. Provide a Python standard-library CLI.
- Deploy beside the authoritative agent-memory host as a separate systemd service, bound to loopback and exposed privately through Tailscale.
- Store projects, approved plans, tasks, dependencies, sessions, ownership leases, resource reservations, review results, and an append-only event history.
- Assign stable project IDs. Explicitly map local checkouts and worktrees to those IDs so different machine paths address the same project.
- Give every session a unique identity containing provider, machine, and an optional native chat identifier. Provider names alone never identify an owner.

**Task and ownership rules**

- Use the lifecycle `proposed → ready → working → review → ready_to_merge → integrating → done`, with cancellation supported.
- Represent blockers and recovery requirements separately, preserving the task’s delivery stage.
- Record task purpose, acceptance criteria, approved-plan reference, priority, dependencies, declared scope, owner, handoff, and evidence.
- Reject dependency cycles. List executable tasks by priority, then creation order, excluding unmet dependencies and conflicting reservations.
- Acquire task ownership and required reservations in one transaction. Support repository-relative file/directory reservations and named resources such as a hardware board or deployment target.
- Use 30-minute ownership leases. Agents renew at checkpoints and before editing; a small command wrapper renews during long builds or tests.
- On expiry, mark recovery required and retain the conflict hold. The coordinator inspects the workspace and handoff before resuming, transferring, or abandoning the work.
- Reject updates from superseded owners. Use task revisions and idempotency keys to prevent lost updates and duplicate actions after retries.

**Agent interface**

Provide one versioned HTTP API and matching CLI commands for:

| Capability | CLI surface |
|---|---|
| Join a project and register a session | `project`, `session` |
| Get a compact startup/resume briefing | `context` |
| Propose and approve bounded work | `plan`, `approve` |
| Find and own executable work | `ready`, `claim`, `renew` |
| Record progress and dependencies | `checkpoint`, `block`, `handoff` |
| Submit and review a commit | `submit`, `review` |
| Coordinate integration and completion | `integrate`, `complete` |
| Inspect activity and recover interrupted work | `status`, `events`, `recover` |

- Support readable text and `--json`; accept longer content through files or stdin.
- Return structured conflict errors identifying the conflicting task, owner, and resource.
- Separate worker credentials from coordinator capabilities. Workers cannot approve scope, override ownership, or declare integration complete.
- Supply one shared workflow instruction document for all three agent tools. Require checking context at task start, after context replacement, and before resuming edits.
- Keep task discussions and addressed questions in the task’s event stream. Agents read updates during active turns.

The service enforces its records and permissions. File reservations remain cooperative: direct filesystem edits or Git operations outside the workflow cannot be prevented by the central service.

## Verification and first deployment

Test against temporary databases:

- Simultaneous claims produce exactly one owner; overlapping reservations fail atomically.
- Disjoint work proceeds concurrently; dependencies and approval boundaries are enforced.
- Expired or transferred owners cannot update tasks; interrupted work remains held for recovery.
- Retried requests do not create duplicate tasks or transitions.
- Review approval becomes invalid when the submitted commit changes.
- Only the designated coordinator can integrate; only one integration occurs per project at a time.
- Service restarts preserve ownership, checkpoints, and history.
- Service outages produce explicit failures without creating a local competing queue.
- Separate clones and worktrees resolve to the same registered project.

Pilot on one project using active Codex, Claude, and DeepSeek sessions: approve a small plan, claim concurrent tasks, deliberately attempt a conflicting claim, interrupt one session, recover it, review the changes, and integrate serially.

Acceptance requires a clear CLI answer to: **what is approved, who owns each task, what is blocked, what needs review, and what evidence supports completion?**

## Defaults and boundaries

- One designated coordinator session per project.
- Independent review means a different session; another provider is optional.
- Git commands remain with the agents and their existing tools. The service records evidence; it does not independently prove reported test results.
- No dashboard, MCP adapter, model runner, autonomous dispatcher, or Jira integration in the first version.
- Existing work is registered explicitly during the pilot; historical chats are not bulk-imported.
