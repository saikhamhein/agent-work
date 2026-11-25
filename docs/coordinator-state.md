# Coordinator state

Updated: 2026-11-25. Phase: implementing and acceptance verification. Production deployment and actual three-provider pilot: **not done**.

## Team

All chats run on `remote-ssh-codex-managed:b4840909-4327-45a0-86d5-df45c29be435`.

| Role | Chat ID | Ownership |
| --- | --- | --- |
| Coordinator | `01a210a4-9ca2-77c2-874f-45b0a16fd997` | Integration, verification, user handoff |
| Architect/docs | `01a210a5-e759-7062-8e49-4184dd0f8013` | README, docs, deploy templates, provisioning helper |
| Backend | `01a210a6-3ad2-7763-8123-06a74bdfffd8` | `src/`, server behavior/config/store |
| CLI | `01a210a6-84fc-75f1-8209-3b96e81605dd` | `client/`, Python CLI/wrapper |
| QA | `01a210aa-8cae-7ab3-a531-03a87d94f04f` | `tests/`, independent boundary/invariant checks |

## Verified repository facts

| Fact | Evidence |
| --- | --- |
| Separate local Git repository, no remote publication | Bootstrap `85bbaf6ace783d2b81425111ee6b6b268887939c`; nested `.git` |
| Backend and CLI now exist on main | Source/help inspected after commits `9356c50` and `4ef32eb` |
| Independent QA files integrated | Main history includes `a31dc7f`; test presence verified, acceptance results belong to coordinator |
| Config is loopback-only with per-session hashed tokens | Inspected `src/config.rs` validation; no real token values inspected |
| Server executable surface is init/check/serve | Inspected `src/main.rs`; command setup documentation follows those names |
| CLI command families and files/stdin inputs exist | Executed client --help/session --help/project --help and inspected client reference/source |

## Documentation validation

Architect checked main `a31dc7ff4307afa1698037948f3095a9da7d64a9` on 2026-11-25 while adding documentation/templates:

| Check | Observed result |
| --- | --- |
| `cargo fmt --check`, `cargo test --locked` | Passed; 39 Rust tests, no failures |
| Client unit tests / independent Python failure tests | Passed; 24 / 6 tests |
| Provisioning helper | Three unique token/session pairs, matching hashes, 0700 directory/0600 files, no secret output, repeat output refused |
| Temporary server/CLI setup smoke | init/check/serve; missing auth 401; three synthetic registrations; project create/map/context |
| `systemd-analyze verify` | Installed-path template reports missing `/usr/local/bin/agent-work-server` as expected; identical unit with local executable path substituted passes |

The smoke used only temporary files/database and a temporary loopback port. It did not use actual provider sessions, install the unit, change Tailscale, or exercise production credentials. The tests establish local behavior only; the coordinator still owns final review and acceptance.

## Completion gates

1. Coordinator verifies final implementation against contract and records exact tested SHA/results.
2. Resolve meaningful backend/client/QA failures and contract drift; inspect actual diff before integration acceptance.
3. Review concrete deployment target, unit/config, backup, and private exposure; obtain first-deployment approval.
4. Perform private deployment and operational checks only after approval.
5. Run [manual pilot](pilot-checklist.md) with actual active Codex/Claude/DeepSeek sessions; record evidence and limits.

Documentation templates and local helper tests do not prove a deployed service, tailnet policy, restore drill, or active multi-provider coordination. No actual user configs, agent-memory state, or remote services were changed by documentation work.
