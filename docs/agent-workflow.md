# Shared workflow for Codex, Claude, and DeepSeek

Use these instructions unchanged in each tool's project instructions. They coordinate existing active sessions; they do not authorize another model/chat, merge, deployment, or message.

## Start and resume

1. Select the session's private client config; never share credentials between chats.
2. Register the session once with provider, machine, and optional native chat ID.
3. Map each clone/worktree root to the project's stable ID; do not infer project identity from a directory name.
4. Read `context` at task start, after context replacement, and before resuming edits.
5. Read task status, handoff, blockers, recovery, lease, submitted/reviewed commit, and new events.
6. Poll `events --after CURSOR` during active work; retain the returned cursor in the handoff.

If service access fails, stop dependent work. Do not invent a local queue, assume an old claim remains valid, or continue editing from cached context.

## Scope and implementation

1. Propose bounded scope, tasks, acceptance criteria, dependencies, priority, and path/named resources.
2. Wait for the designated coordinator to record the actual user's approval message reference.
3. Select `ready` work; treat the result as a snapshot until `claim` succeeds.
4. Claim using a separate worktree/clone, absolute workspace path, branch, base commit, and current commit.
5. Confirm task owner, lease ID/expiry, reservations, revision, and no blockers/recovery before editing.
6. Renew before edits. Use `run --task TASK -- COMMAND ...` for builds/tests; it renews during execution.
7. Record checkpoints with current commit, concise progress, decisions, next steps, and evidence references.
8. Record blockers immediately and preserve the delivery stage. Additional scope needs approval; only the coordinator may subdivide approved scope.

Claims atomically acquire all declared resources. Conflicts identify the task/session/resource; resolve them through coordination, not an undeclared path or second task.

Reservations are cooperative. Keep work inside the declared scope and isolated workspace; the service cannot stop external filesystem/Git operations.

## Handoff, interruption, recovery

| Condition | Required action |
| --- | --- |
| Context replacement | Fetch context and events before resuming; compare live lease and owner. |
| Planned handoff | Record progress, decisions, next steps, workspace/current commit, and evidence; `handoff` retains ownership. |
| Expiry or unknown mutation outcome | Stop edits, fetch context, inspect events; coordinator recovery is required after expiry. |
| Transfer needed | Coordinator inspects workspace/handoff and records evidence before `recover transfer`; new lease ID supersedes the old one. |
| Long command renewal fails | Wrapper terminates its process group; inspect context before restarting. Keep commands inside that group. |
| Retry after lost response | Reuse the exact body/path/revision and idempotency key. Never reuse a key with changed fields. |

Expired leases retain path/named holds and any integration slot. Recovery, cancellation, or completion releases them only under the documented coordinator rules. An old successful retry response does not establish a current lease.

## Submit and review

1. Checkpoint the exact full commit ID and validation evidence; resolve blockers first.
2. Submit that commit. Stop implementation edits while the task is in review.
3. A different session claims review of the exact submitted commit; provider diversity is optional.
4. Reviewer reads the actual diff and evidence, runs required checks, and records approval or requested changes.
5. Requested changes return the task to ready for a new implementation claim; prior review remains in history.
6. Rework after approval requires coordinator action; changing the submission invalidates approval.

Do not treat an approval label, another session's summary, or a test claim as proof without checking the corresponding diff/output.

## Coordinator integration and completion

1. Confirm approved scope, done dependencies, independent review of the exact current submission, and required validation.
2. Confirm existing project/user authorization for the proposed Git integration; the service does not grant it.
3. Acquire the project's single integration slot with `integrate`, exact commit, authorization reference, and validation evidence.
4. Perform the authorized Git operation using existing tools; renew the integration lease during long checks.
5. Record the reviewed commit, resulting commit, and acceptance evidence with `complete` while the lease is live.
6. Verify `done`, released slot/holds, event history, and newly unblocked dependencies.

An interrupted integration requires workspace/repository inspection before recovery. Never infer success from a stale lease or mark done before the resulting commit/evidence is recorded.
