# Current handoff — 2026-12-03

## Approved rollout in progress

The user approved publishing, live migration and client enrollment on 2026-12-03. Release candidate v0.2.0 passed fresh validation: 45 Rust tests, 46 CLI tests, 61 Python acceptance tests, formatting and Clippy. The version-only root package change to 0.2.0 was followed by a locked release build; binary SHA256 is `2a692d12c09f19dae8bd7a0eb1d0b7bca8d54c3e373339ee3f827a35a6fd057a`. The new rollback-aware server helper passed nine focused tests and fresh independent review at 9/10, including preserving post-start writes instead of restoring stale ownership. It also passed WAL snapshot and populated schema-3 preservation probes. CI now covers PR and main-branch changes.

The office client's Tailscale identity check was completed and its private repository access verified. The installed server remains schema 2 until the live step completes. Deployment/release/enrollment evidence will replace this in-progress note after execution.

## Research review and feedback implementation

Two AI research teams reviewed source `a3d80de050578fa59f2be5646226b0a97bf3796b`, including a blind second opinion and an explicit comparison. See the [synthesis and full reports](swarm-review-2026-12-03.md). Both favor retaining the passive ownership core, testing artifact-specific handoffs and measuring useful output/cost. Their confidence is not evidence of a productivity multiplier.

The user expanded scope to service-wide searchable feedback, comments, session support votes, explicit duplicate links and weekly implementation review. Backend, CLI and independent QA are implemented locally, including explicit schema 2→3 migration. A fresh code review found and verified the fix for exact creation replay after a lost response; its final confidence is 9/10. See [feedback workflow](feedback.md) and [code review](swarm-review-2026-12-03/feedback-code-review.md).

Validation so far: 18 Rust library tests, 27 Rust integration tests, 37 Python acceptance tests and all 46 CLI tests passed. The CLI suite was rerun by the coordinator after the retry fix; its localhost test server required the supported sandbox escalation. The original baseline was freshly compiled from an archive of exact `a3d80de`; two new assertions failed there before passing on the implementation. These are working-tree checks, not certification of a deployed revision. QA's final observed server SHA256 was `6833ba1089e2dbe441b555f42bf108c96001e4558fbcb890aac03220fd2d4798`.

Codex automation `review-agent-work-feedback` is ACTIVE for Mondays at 09:00 Asia/Singapore, with at most one eligible bounded improvement per run. It checks feature availability first and reports an upgrade prerequisite if the installed service lacks feedback. It does not migrate, merge, publish or deploy automatically.

Published-release client updating is implemented locally and independently reviewed at 9/10 confidence, with no open findings. It updates CLI and shared skill together after bundle/API checks. The author passed 23 updater and 24 installer checks; the independent reviewer passed four focused recovery/config/rollback checks. The review identified and verified fixes for hard-interrupted enrollment recovery and missing-config compatibility bypass. See [updater review](swarm-review-2026-12-03/updater-code-review.md) and [enrollment/release instructions](client-updates.md). Real macOS scheduler execution, private GitHub release fetching and live enrollment remain unverified; generated scheduler files and mocked release flows were checked. Explicit enrollment, a published release and server rollout remain separate. No live database, installed client, service or credential has been changed by this work. Current work is uncommitted local source. An unpublished candidate exists at `/tmp/agent-work-release-candidate-20261203/agent-work-client-v0.2.0.zip`; its payload was compared byte-for-byte with the current CLI/skill and manifest hashes verified. SHA256: `a2dd6c6bab1d40cf82ba96330e35d98d1e852ac47ea3c7de5a6ad6a715e438c8`. The version is a local candidate, not a published tag or release. The following deployment section is a historical record and does not establish the installed revision today.

## Historical deployment handoff — 2026-11-30

Agent Work is running on **sai-rog as a systemd user service**, with the **sai-Latitude-5550 office client updated**. Both machines now use the worktree, stale-window and named-resource fixes. Authentication remains once per machine, with separate chat ownership IDs. Use the [deployment runbook](deployment.md) and [shared agent instructions](agent-workflow.md).

## Agent field study

Three Codex agents used the merge of PR #1 (`f60b74c`) on an isolated service. Firmware, QA and operator documentation finished their tickets, and the operator cancelled one deliberate duplicate. QA reproduced incorrect blocker counts and config selection on that baseline. Candidate `4bc5cc9` passed 101 tests, Rust formatting and Clippy. A bench agent rechecked config selection, blocker counts and history on the original study database after restart. PR review and deployment are pending. See the [field study and verification results](field-study-2026-11-30.md).

## Claude beta feedback

The local checkout based on `7cf2de6` supports correcting scope on claim, handing back selected holds by owner checkpoint, cancelling an abandoned open ticket with a reason, and reading all projects with `agent-work summary`. The CLI accepts quoted JSON arrays of paths and resources. This update also includes the summary API and the `done` alias. These new feedback changes have been tested locally and await deployment.

Verification used temporary databases and configs. All 95 tests passed: 34 Rust, 31 CLI, 7 CLI-to-server, and 23 installer tests. Rust formatting, Clippy, documentation links and whitespace checks passed. The two-session tests cover preserving file holds during a board handoff, rolling back conflicting updates, retrying cancellation, and finding the result in history and summary counts. See the [session findings and scope decisions](../journal/2026-11-30-claude-feedback.md).

## Summary API

The development checkout based on `7cf2de6` adds [`GET /v1/summary`](api-contract.md#server-wide-summary). It returns server-wide and per-project task counts and groups current claims by session. Deployment to sai-rog is pending.

Local verification passed all 34 Rust tests, formatting, Clippy, and an authenticated HTTP smoke test using a temporary server and database.

## Historical deployed artifacts — recorded 2026-11-30

Deployed code revision: `79cd456ab0138c160fb19173233e93a649c88ff1`. ROG has the matching release server, CLI and shared skill; the office laptop has the matching CLI and shared skill. Office installation used a temporary, hash-checked bundle; its existing checkout edits were preserved.

| Installed artifact | SHA256 |
| --- | --- |
| ROG server | `5da0ee25b48305a23d663c8b61d9772b72aad93a94a16db77db91e4c40676f37` |
| CLI on both machines | `06a110b583a13124f5dae27177581cafc23d86724499130fc4745f5b4ba2e61c` |
| Shared skill on both machines | `65e0a2401b75447f35ebc8487834ef83ce3ff18ec4f493a6090f1a865f305738` |

Private API: https://sai-rog.tail8d2936.ts.net:8791, forwarding to loopback 127.0.0.1:8790. ROG's user service is enabled and active. The tracked updater verified authenticated HTTPS, missing-token 401, restart success and preservation of existing Tailscale mappings. agent-memory remains active.

Both machine client configurations and ROG's server configuration are byte-for-byte unchanged. The database passed quick_check. Every prior session, project, mapping, event and retry row remains present; all prior task IDs remain present. One existing task advanced revision through another session's recorded checkpoint during deployment. No database migration was required. A checked pre-update snapshot and old installed artifacts are private under `.deployment/feedback-backup-20261125T102355Z/`; the office's old CLI/skill are under `~/.local/share/agent-work/backups/before-79cd456/`.

## Behavior and live checks

- Linked Git worktrees resolve through the shared repository to the main checkout mapping. Both installed CLIs resolved context and project from temporary linked worktree subdirectories without --project. Existing exact worktree mappings retain precedence. The test worktrees were removed.
- Unmapped checkouts return guidance for project map or --project. Both installed CLIs verified that message.
- Tickets accept stale_after_seconds at creation, claim and owner checkpoint (positive integer, default 1800). Both machines verified 7200-second creation and 10800-second owner checkpoint values against the live server. Reads still do not refresh activity.
- Tickets accept immutable resources arrays. A harmless deployment-check resource claimed on ROG was visible from the office; the office's competing claim returned resource_conflict with the holding ticket and owner. After ROG completed its ticket, the office claimed/checkpointed/completed its ticket. ROG then observed office completion at revision 4. Both test tickets are done, leaving no test resource held. No real hardware was reserved or touched.

Source validation for deployed code: 33 Rust tests, 29 Python CLI tests, 5 real temporary-server/CLI tests, formatting and Clippy passed before deployment. The new real-server worktree/resource/watcher test also passed using the exact release binary built from 79cd456. Live checks above use the installed artifacts on the actual hosts, without editing live freshness timestamps. Actual Claude/DeepSeek usage and a deployed restore drill remain unverified.

Project ID: `e9be622d-8980-4d15-9429-2249212309ee`, mapped to `/home/sai/Projects/agent-ticket/agent-work` on ROG and `/home/sai/probe/agent-work` on the laptop. This deployment's ROG ownership ID is `266f4f44-263c-4aa6-b280-e7c02fe012c6`; its office verification ID is `4255b533-246a-4303-a175-34dc4d6da787`. New chats register their own IDs using the installed shared skill.

Deployment ticket: `bb0816a3-d42e-4fb8-bd17-6f55b311bd63`. ROG verification ticket: `1f9ee777-cbd8-497c-846d-8a411d69748f`; office verification ticket: `628739ca-a7ee-4747-af56-73978d41bcd7` (both done). See the [feedback deployment journal](../journal/2026-11-25-1841-codex-feedback-deployment.md), [design decisions](../journal/2026-11-25-1807-codex-board-feedback.md), and [initial installation record](../journal/2026-11-25-user-deployment.md).
