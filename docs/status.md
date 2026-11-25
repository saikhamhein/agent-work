# Current handoff — 2026-11-25

Agent Work is running on **sai-rog as a systemd user service**, with **sai-Latitude-5550 connected**. Authentication is once per machine; each chat registers/selects its own non-secret ownership ID. Routine installation, configuration, updates and restarts require no sudo. Use the tracked [deployment runbook](deployment.md) and [shared agent instructions](agent-workflow.md).

The user explicitly wiped the old root installation and prelaunch board data. This is a fresh board with new machine credentials. The unused migration script, database-adoption option and migration-only tests have been removed.

## Local feedback fixes — ready for review, not deployed

The working tree based on `40e5fb912d9962ed22714ed9dcf106066fc5d5d3` now resolves linked Git worktrees through the common repository to the main checkout mapping, preserving existing exact worktree mappings. Missing mappings explain `project map --project ID` or `--project ID` in both CLI and API errors.

Tickets accept immutable `resources` arrays and configurable `stale_after_seconds` (positive integer, default 1800). Creation, claim, and owner checkpoint can set the window. Claims atomically check both paths and exact project-scoped resource names; stale work retains all holds. Release/completion free them; takeover preserves holds and the stale window. Schema remains version 2: existing task bodies receive defaults on reads without rewriting data or stored retry responses.

Validation on this uncommitted source, 2026-11-25: `cargo test --locked` (33 tests), Python client suite (29), real temporary-server/CLI suite (5), `cargo fmt --check`, and `cargo clippy --all-targets --locked -- -D warnings` passed. The real CLI test resolves from `.claude/worktrees/watching/nested` without `--project`, rejects a competing board claim, and verifies a two-hour watcher remains fresh after one quiet hour across server restart. Tests use temporary credentials/databases; no actual board hardware is touched. Relative documentation links and whitespace checks passed. Local HEAD matches fetched origin/main at the base revision above.

The installed service, both machines' installed clients, and installed skills still use the prior release. A future authorized update must install server, CLI, and shared skill together. Until then, continue passing `--project ID` in worktree briefs. See the [decision record](../journal/2026-11-25-1807-codex-board-feedback.md).

## Installed and verified

- ROG service is enabled and active under the user account. Binary, configs, database and unit are under the user's home directory.
- Private API: https://sai-rog.tail8d2936.ts.net:8791, forwarding to loopback 127.0.0.1:8790. Authenticated HTTPS, unauthenticated 401 and restart checks passed. Existing agent-memory user service and HTTPS 8787 mapping remain unchanged.
- Both machines have the same installed CLI/shared skill and distinct machine credentials in mode-0600 client.json files. Old per-chat client configs are removed. Office login-shell CLI discovery passed; its existing checkout edits were preserved.
- Office context sees ROG's working ticket. Office create/claim/checkpoint/complete passed, ending at revision 4; ROG reread the completed ticket. Both machine credentials were denied when selecting the other machine's chat ID.
- A second actual ROG chat registered using the existing machine credential, without changing either config or restarting the server. Registrations leave the shared client config unchanged.

Initial user deployment source: `895a090c490653d64713dc958128c4c5119a7c5c`. Subsequent source changes remove migration-only installer code and update operational records; server/CLI/skill code is unchanged. Exact installed metadata is in `~/.local/share/agent-work/deployment.json`.

Release binary SHA256:

```text
7da7acd3494206b87fe4fa911544a76d51a108f2efe96ea17cc1ffde6a8713b3
```

## Validation and handoff

Machine-auth release checks already observed: Rust 30, Python CLI 27, client installer 7 and real release-server CLI 4 tests passed; formatting, Clippy and release build passed. Following migration removal, 16 focused installer tests passed. Host-operation tests use temporary state/mocks; the deployment evidence above comes from the actual hosts. Auth review found no actionable issues. Actual Claude/DeepSeek usage and a deployed restore drill remain unverified.

Fresh project ID: `e9be622d-8980-4d15-9429-2249212309ee`, mapped to `/home/sai/Projects/agent-ticket/agent-work` on ROG and `/home/sai/probe/agent-work` on the laptop. Root chat ownership: `7131d35f-248e-5e63-9dcc-e896014e1afa`; office chat ownership: `47051e1a-6999-5701-a859-fcd56aa70e58`. New chats follow the shared skill to register their own IDs; they reuse their machine's config.

Deployment ticket: `2949e765-2cc9-41dc-88d4-6a65d8d5b9cf`. Office verification ticket: `d008f65d-e695-4249-a047-92a24030d784` (done). See the [deployment journal](../journal/2026-11-25-user-deployment.md) for operational evidence and the [private repository](https://github.com/saikhamhein/agent-work).
