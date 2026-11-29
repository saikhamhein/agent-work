# Current handoff — 2026-11-30

Agent Work is running on **sai-rog as a systemd user service**, with the **sai-Latitude-5550 office client updated**. Both machines now use the worktree, stale-window and named-resource fixes. Authentication remains once per machine, with separate chat ownership IDs. Use the [deployment runbook](deployment.md) and [shared agent instructions](agent-workflow.md).

## Agent field study

Three Codex agents used the merge of PR #1 (`f60b74c`) on an isolated service. Firmware, QA and operator documentation finished their tickets, and the operator cancelled one deliberate duplicate. QA reproduced incorrect blocker counts and config selection on that baseline. Candidate `4bc5cc9` passed 101 tests, Rust formatting and Clippy. A bench agent rechecked config selection, blocker counts and history on the original study database after restart. PR review and deployment are pending. See the [field study and verification results](field-study-2026-11-30.md).

## Claude beta feedback

The local checkout based on `7cf2de6` supports correcting scope on claim, handing back selected holds by owner checkpoint, cancelling an abandoned open ticket with a reason, and reading all projects with `agent-work summary`. The CLI accepts quoted JSON arrays of paths and resources. This update also includes the summary API and the `done` alias. These new feedback changes have been tested locally and await deployment.

Verification used temporary databases and configs. All 95 tests passed: 34 Rust, 31 CLI, 7 CLI-to-server, and 23 installer tests. Rust formatting, Clippy, documentation links and whitespace checks passed. The two-session tests cover preserving file holds during a board handoff, rolling back conflicting updates, retrying cancellation, and finding the result in history and summary counts. See the [session findings and scope decisions](../journal/2026-11-30-claude-feedback.md).

## Summary API

The development checkout based on `7cf2de6` adds [`GET /v1/summary`](api-contract.md#server-wide-summary). It returns server-wide and per-project task counts and groups current claims by session. Deployment to sai-rog is pending.

Local verification passed all 34 Rust tests, formatting, Clippy, and an authenticated HTTP smoke test using a temporary server and database.

## Current deployment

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
