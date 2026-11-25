# Current handoff — 2026-11-25

The product remains a passive ownership board: equal chats, open/working/done tickets, atomic path claims, progress/blockers, advisory freshness, explicit stale takeover and events. It does not start or wake agents. [Requirements](requirements.md) and [API contract](api-contract.md) define the behavior.

## Current change

The user explicitly chose **one credential per machine**, separate non-secret chat ownership IDs, and a **systemd user service like agent-memory**. Old per-chat credentials will be replaced, without a compatibility authentication path. Database schema remains version 2; existing tickets, sessions, mappings and events are retained.

Machine authentication, CLI selection, shared skill and credential provisioning are implemented over base commit `6f4ed1f543c8665c527f7a759917eaacb1bf768c`. The user-service installer and one-time system-service cleanup are implemented and reviewed. This source change has not yet been deployed.

Coordinator observed these checks against the current auth implementation:

| Check | Result |
| --- | --- |
| Rust unit/ownership/machine-auth tests | 30 passed |
| Rust formatting and Clippy, all targets, warnings denied | Passed |
| Python CLI tests | 27 passed |
| Client installer tests | 7 passed |
| User installer/provisioning tests | 17 passed |
| Cleanup/snapshot/helper tests | 12 passed |
| Release build | Passed |
| Real release-server CLI scenarios | 4 passed |

The real-server suite uses temporary state: multiple chats share one credential, retain separate ownership, register without changing the credential file or restarting the server, and exercise claim conflicts, progress, restart and stale takeover. These are local simulations. Independent machine-auth/backend/CLI review found no actionable issues. The cleanup tests verify database/snapshot contents, private file modes, refusal of unknown files/existing destinations, and restart of the old service on copy failure. Installer checks cover database adoption, legacy credential removal after readiness, updates preserving config/database, and unchanged Tailscale mappings. These checks use temporary state and mocked host operations; the actual migration has not run. An independent review found the scripts compatible with ROG's current layout.

New release binary SHA256:

```text
7da7acd3494206b87fe4fa911544a76d51a108f2efe96ea17cc1ffde6a8713b3
```

## What is currently installed

The old **system** service remains active on `sai-rog` at source `ab3a0a5d7e55ac86f6205182fc11c7eeb83fbbfa`, with binary SHA256 `c4cf2d6d78a452e4897da6c437f126d128c0e6cc6f7ea26afa21bc53e7d9735a`. It still uses the superseded per-chat authentication. Do not confuse the new source with the installed service.

Its private endpoint is `https://sai-rog.tail8d2936.ts.net:8791`, forwarding to `127.0.0.1:8790`. The earlier deployment verified authenticated health, 401 without a token, restart, shared ownership across two actual Codex chats and unchanged agent-memory user service/HTTPS 8787 mapping. The office laptop later connected successfully with the old client; its completed setup ticket is recorded in board history.

The first cleanup attempt refused a timestamped server-config backup before stopping the service. That known backup format is now accepted with the same owner/type checks; the old system service is still active. The user will run the corrected one-time sudo cleanup; subsequent installation and operation use ordinary-user commands. Follow the tracked [deployment runbook](deployment.md). Cleanup copies and verifies the existing database before removing the earlier system installation, and leaves Tailscale unchanged. User installation then creates fresh machine credentials. Office client updates use `ssh sai-latitude-5550` and must preserve the uncommitted documents/journal in `/home/sai/probe/agent-work`.

Stable project ID: `08278f8d-469e-4085-872d-94d3f7880e15`. Current root ownership ID: `0712096e-8a05-4834-a690-85ae82a27fad`. Machine-auth work ticket: `19d223e7-6e1b-42a6-a3f5-da3923f8cd52`.

## Agent setup and limits

The shared instruction-only skill is tracked in `skill/agent-work/SKILL.md`. One machine config serves Claude Code, Codex and DeepSeek Harness; each chat registers and explicitly selects its own ownership ID. Earlier skill format/discovery checks passed against all three tools. Actual Claude/DeepSeek service usage and a deployed snapshot/restore drill remain unverified.

The private repository is [saikhamhein/agent-work](https://github.com/saikhamhein/agent-work). All installers and migration scripts are tracked; no installation depends on a one-off temporary script. See the [machine-auth decision journal](../journal/2026-11-25-machine-auth.md) for the correction.
