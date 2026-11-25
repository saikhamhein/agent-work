# Verification record — 2026-11-25

Local candidate: `56e4e8ea92cc0452cb80916a6b32afca62546091`. Build/test verification and independent review are complete for the local implementation, with no remaining actionable review findings. Production deployment, restore drill, and the active three-provider pilot have not been performed.

## Tests and build

The coordinator ran these checks; the documentation owner read the command outputs from coordinator chat `01a210a4-9ca2-77c2-874f-45b0a16fd997` before recording them. No broad suites were rerun for this documentation update.

| Check | Revision / result |
| --- | --- |
| `cargo fmt --check` | `a31dc7f`: passed |
| `cargo test --offline --no-fail-fast` | `a31dc7f`: 39 passed; 9 backend unit + 7 boundary + 20 invariant + 3 protocol tests |
| `cargo build --release --locked --offline` | Passed; server sources/Cargo inputs unchanged through `56e4e8e` |
| `python3 -m unittest discover -s client/tests -v` | `56e4e8e`: 29 passed, including the final launch-interruption regression |
| `AGENT_WORK_SERVER=/home/sai/Projects/agent-ticket/agent-work/target/release/agent-work-server PYTHONWARNINGS=error::ResourceWarning python3 -m unittest discover -s tests -p 'test_*.py' -v` | `106caca`: 9 passed; 6 failure tests + 3 real-server/CLI tests |
| Same environment, `python3 -m unittest discover -s tests -p 'test_live_workflow.py' -v` | `56e4e8e`: all 3 real-server/CLI tests passed again against the unchanged release binary |
| `git diff --check`, working tree | Clean before documentation changes |

Latest per-suite results total **77 passing tests**: 39 Rust + 29 CLI + 6 failure + 3 real-server/CLI. These are the exact runs listed above, not a claim that every suite was rerun at the final revision. The 6 independent failure tests were last run at `106caca`; the final patch changed only deferred SIGINT launch handling and its regression.

`git diff a31dc7f..56e4e8e -- src Cargo.toml Cargo.lock` is empty; the Rust results cover the unchanged server source/configuration inputs. Real-server/CLI tests were rerun on the final revision.

Release executable: `target/release/agent-work-server`.

```text
SHA256 e0cf46129eff457c490c19a702788437dafc27b722cd35759e2bd1bb2240b021
```

The real-executable tests use temporary databases, loopback service processes, and synthetic identities. They exercise lifecycle/concurrency/review/integration/restart, expired-owner recovery, and outage/child termination. They are a **local simulation**, not actual active Codex/Claude/DeepSeek participation.

## Independent review

Reviewer: `01a210bc-31d8-7d10-942d-a52106ffb720`, read-only audit. Final focused verdict read through native `wait_threads` on 2026-11-25.

| Item | Recorded finding |
| --- | --- |
| Final reviewed commit | `56e4e8ea92cc0452cb80916a6b32afca62546091` |
| Final confidence/verdict | 9/10; remaining P2 resolved, no actionable findings in the final diff |
| Earlier candidate | `106cacaf0e3063d62e0804541a62a2aee6823718`, client tree `672562bba044dd9f666c30041e98913950c21ca0`; 8/10 with one remaining P2 |
| Earlier review fixes | Retry request snapshots/redaction and running-child signal cleanup were added in `106caca` |
| Launch-time P2 | Reviewer reproduced Ctrl-C orphaning a child before its `Popen` handle was assigned |
| Final correction | `56e4e8e` includes SIGINT in deferred launch handling and a deterministic actual-signal regression |
| Final regression coverage | Interruption before Popen returns, exit 130, restored handlers, stopped child/grandchild, and no delayed orphan marker |

The final reviewer read only the small correction/regression diff, reran no tests, and changed no files. Test results above come from the coordinator's executed checks. The earlier finding is resolved in the final reviewed candidate.

## Read-only target preflight

The coordinator inspected the following on 2026-11-25; documentation owner checked the recorded command outputs. Port availability is a snapshot and must be rechecked before deployment.

| Observation | Result |
| --- | --- |
| Host | `sai-rog` |
| Existing agent-memory user service | Active; `/home/sai/.config/systemd/user/agent-memory.service` |
| TCP ports 8790 / 8791 | No listeners at check |
| Existing Tailscale Serve | Only HTTPS `sai-rog.tail8d2936.ts.net:8787` → `http://127.0.0.1:8787` |
| Proposed separate agent-work endpoint | HTTPS `sai-rog.tail8d2936.ts.net:8791` → `http://127.0.0.1:8790` |
| Changes performed | None: no installation, user config changes, Tailscale changes, or production database creation |

The templates use a dedicated system service/account; the existing agent-memory user service remains separate. Preflight does not establish tailnet authorization policy, production uptime, backup restore, or active-provider coordination.

## Remaining gates

1. Review target configuration, unit, backup plan, and private endpoint before first-deployment approval.
2. Perform authorized deployment/private-access checks and a restore drill.
3. Complete [manual pilot](pilot-checklist.md) with actual active Codex, Claude, and DeepSeek sessions and record evidence.

Earlier bootstrap and documentation smoke results remain in [journal](journal.md) as dated historical snapshots; they do not replace this candidate's checks or the remaining operational gates.
