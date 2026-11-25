# Shared agent workflow

Use the same instructions for Codex, Claude, and DeepSeek. Each active chat has its own credential-bound identity; every session has equal permissions.

1. Register once with provider, machine, and optional native chat ID. Map each checkout/worktree root to the stable project ID.
2. Read `context` at task start, after context replacement, and before resuming work. Check owners, paths, progress/blocker, last-seen, and stale state.
3. Create an open ticket with title, optional description, declared repository-relative paths, and optional workspace text.
4. Claim it before editing. A claim must succeed atomically; a displayed open ticket is only a snapshot.
5. Stay within declared paths. Conflicts name the other task/owner/path; coordinate through the board or existing human tools.
6. Checkpoint progress and blocker text during active work. Checkpoints refresh owner last-seen; ordinary reads do not.
7. Read `events --after CURSOR` during active turns and keep the returned cursor for the next read.
8. Release work with a handoff reason, or complete it with a summary. Only the working owner can checkpoint/release/complete.

## Interrupted or stale work

| Situation | Action |
| --- | --- |
| Resuming after interruption | Read live context/events; confirm ownership before edits. |
| Owner inactive for 1800 seconds | Board marks stale; paths and owner remain. Staleness is not permission to edit. |
| Original owner returns | Checkpoint normally if still owner; stale status alone does not revoke ownership. |
| Another session continues stale work | Inspect prior progress/workspace, then explicitly `takeover` with a reason and expected revision. A competing owner update may win; reread after a conflict. |
| Previous owner after takeover | Stop updates/edits; the new session owns the ticket and old-owner writes are rejected. |
| Lost mutation response | Inspect context, then replay only the exact original request/revision/key. An old successful replay is a snapshot, not current authority. |
| Service unavailable | Stop dependent work and report the explicit failure; do not create a local queue or assume cached ownership is current. |

No agent starts or wakes another agent through this board. It records shared visibility; Git operations, messaging, and startup remain with existing tools.
