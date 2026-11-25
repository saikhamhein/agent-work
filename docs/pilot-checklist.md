# Manual pilot: one project, three active providers

Status: not run. Automated local API tests and fake-service CLI tests do not satisfy this active-session pilot or prove production deployment.

Record date, host, reviewed server/client SHAs, service URL, project ID, event cursor, and evidence paths. Do not record tokens, hashes, or complete credential files.

## Participants and preparation

| Role | Active session | Credential/workspace |
| --- | --- | --- |
| Coordinator | Codex chat ID: pending | Coordinator-capable unique session; its own checkout |
| Worker/reviewer B | Claude chat ID: pending | Worker-only unique session; isolated clone/worktree B |
| Worker/reviewer C | DeepSeek chat ID: pending | Worker-only unique session; isolated clone/worktree C |

- [ ] Each chat exists and is active; no model launching or idle-chat wakeup is used.
- [ ] Host/deployment approval is recorded before installing or changing private exposure.
- [ ] All participants use [shared workflow](agent-workflow.md); credential-bound sessions register correctly.
- [ ] Every clone/worktree root maps explicitly to the same stable project ID, including roots on different machines.
- [ ] Service/client status is read from each participant; missing/invalid credentials fail.

## Approve and claim

| Check | Expected result | Evidence |
| --- | --- | --- |
| Propose small plan: disjoint tasks A/B, overlapping task C, dependent task D | Proposed tasks cannot be claimed | Plan/task IDs and conflict |
| Worker attempts approval | 403; state unchanged | Error + revision/events |
| Coordinator records actual approving user message | Tasks ready; bounded scope frozen | Approval reference/event |
| Add dependency cycle/unapproved scope | Rejected atomically | Error + unchanged records |
| Claude claims A; DeepSeek claims B in separate workspaces | Both own disjoint work with live 30-minute leases | Context + workspaces/leases |
| Competing session claims A and overlapping C | Conflict names task, owner, resource; no partial reservation | Error + context |
| Retry exact claim with same idempotency key/body/revision | Same successful response, no duplicate transition/event | Responses/event count |
| Reuse key with changed fields; stale revision update | Conflicts; state unchanged | Error + revision |

## Progress, interruption, and restart

- [ ] Workers checkpoint commits, decisions, next steps, evidence; questions and answers appear in task events.
- [ ] A build/test runs under `run`; renewals occur and the child exits normally.
- [ ] Interrupt one active session after a durable handoff. Wait for genuine lease expiry in the pilot; do not edit production DB timestamps.
- [ ] Context marks recovery required without changing delivery stage; an overlapping claim still fails.
- [ ] Old lease holder cannot renew, checkpoint, submit, or decide after expiry.
- [ ] Coordinator inspects actual workspace/handoff, records evidence, and transfers/resumes with a fresh lease ID.
- [ ] Superseded lease/session updates fail; the new holder can continue within approved scope.
- [ ] Restart only agent-work; context, checkpoints, holds, history, and retry records persist.
- [ ] Stop/unreach service during `run`; command terminates, CLI fails explicitly, and no local competing queue appears.
- [ ] Restore service; fetch context/events before resuming; recover any expired ownership.

## Review, integrate, complete

| Check | Expected result | Evidence |
| --- | --- | --- |
| Submit checkpointed full commit with validation evidence | Stage review, reservations retained | Submission/event |
| Implementation owner attempts review | Rejected | Error |
| Different session reviews actual diff/commit and requests changes | Task ready; next claim/submit required | Review/evidence |
| Independent approval of new submission | Approval binds exact commit | Review/event |
| Coordinator requests rework/new submission | Previous approval invalidated | Revision/review history |
| Worker attempts integration/completion | 403 | Errors |
| Coordinator attempts integration with mismatched commit/missing checks | Rejected | Errors |
| Coordinator integrates first approved task; attempts second before completion | Second receives integration_busy | Slot/conflict |
| Perform separately authorized Git integration, then record resulting commit/evidence | Done, slot/holds released | Git result + completion/event |
| Observe dependent task D | Ready only after all dependencies done | Ready/context |

## Exit evidence

- [ ] All participants can answer: what is approved, each owner, blockers/recovery, review candidates/commit, and completion evidence.
- [ ] Every task is done/cancelled or explicitly handed off with a valid lease/recovery record; no workspace or resource is silently abandoned.
- [ ] Backup/restore drill on a temporary copy preserves expected objects/history; production restoration is not implied.
- [ ] Record failed steps, unresolved risks, and exact evidence; never replace a failed live step with an automated-test claim.
- [ ] Update coordinator state with actual participants, SHAs, outcome, remaining work, and deployment/pilot approval references.
