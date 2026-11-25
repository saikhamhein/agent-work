# Current handoff — 2026-11-25

Scope: passive shared ownership visibility: equal sessions, open/working/done tickets, atomic path claims, owner progress/blockers, advisory staleness, explicit takeover, and events. [Requirements](requirements.md) and [contract](api-contract.md) are authoritative.

Local implementation verified and independently reviewed at **`c6c8467346e201d03bafcf26d2ad0a2ff31cc3f4`**: backend `fd3c1f2`, CLI `2ad5d12`, replacement QA `c6c8467`. Earlier orchestration results do not apply.

## Verification

Coordinator executed these checks; documentation owner read the command outputs before recording them. No suites were rerun for this docs-only update.

| Check | Result |
| --- | --- |
| `cargo fmt --check` | Passed |
| `cargo test --locked --offline --no-fail-fast` | 26 passed: 9 unit + 17 independent ownership-board tests |
| `python3 -m unittest discover -s client/tests -v` | 19 passed |
| `cargo build --release --locked --offline` | Passed |
| Release-binary `PYTHONWARNINGS=error::ResourceWarning` suite `tests/test_board_cli.py` | All 3 passed |
| `cargo clippy --locked --offline --all-targets -- -D warnings` | Passed |
| Diff/working tree before this documentation update | Clean |

**48 distinct tests passed.** Real-executable tests use two synthetic equal sessions and temporary state: ownership/progress visibility, overlap/release/completion/restart, explicit stale takeover/fencing, and removed-command rejection. They are local simulations, not a deployed or actual-provider pilot.

Release binary SHA256:
```text
c4cf2d6d78a452e4897da6c437f126d128c0e6cc6f7ea26afa21bc53e7d9735a
```

Independent reviewer `01a210bc-31d8-7d10-942d-a52106ffb720`: **9/10, no actionable correctness or leftover-scope findings**, exact reviewed candidate above. Final verdict read directly through native `wait_threads`. Claims, owner writes, pure freshness reads, takeover/revisions/replay match the reduced contract; removed orchestration features are absent from production routes/schema/config/CLI. Review was read-only with no suites rerun.

Helper/config cleanup previously checked role-free single/three-session generation, unique token/session pairs, matching hashes, 0700/0600 modes, no secret output/overwrite, input/URL restrictions, and local links. [Scope-change journal](../journal/2026-11-25-scope-change.md) records the product reduction.

## Remaining operations

The private repository is pushed to [saikhamhein/agent-work](https://github.com/saikhamhein/agent-work). The shared skill is tracked at `skill/agent-work/SKILL.md`. The earlier one-off `/tmp/deploy-agent-work-sai-rog.py` is superseded by the reusable tracked `deploy/install.py`; use the [deployment runbook](deployment.md) for its inputs and commands.

Skill compatibility checked against official Codex, Claude Code and DeepSeek Harness documentation. One instruction-only `SKILL.md` uses `name`/`description` frontmatter, common CLI commands and an assigned config path for every agent. It passed the Codex skill-creator validator and Claude Code strict validation in a temporary discovery directory. The installed DeepSeek filesystem provider discovered a temporary `user-agents` symlink and loaded the exact skill body with no warnings. These are format/discovery checks, not a live three-agent service pilot. See [shared agent setup](agent-workflow.md).

Installer/helper validation: all 10 `tests/test_install.py` checks passed with resource warnings treated as errors. Two temporary CLI provisioning checks (legacy specifications and optional chat metadata/custom ports) passed actual release-server `init`/`check`, private mode checks, secret-output checks and overwrite refusal. Python compilation, local Markdown links and whitespace checks passed. An independent read-only review found a privileged HTTPS-port probe issue, which was fixed and covered by a regression check; no further actionable findings. This does not change the 48 product tests recorded above; backend/CLI code is unchanged and their suites were not rerun.

The real read-only installer preflight passed on `sai-rog` at commit `d5487f6`, using private ignored specifications at `.deployment/sessions.json`, the two actual Codex chat IDs, client user `sai`, backend port 8790 and `https://sai-rog.tail8d2936.ts.net:8791`. It generated no credentials or installation state. The release binary still matches SHA256 `c4cf2d6d78a452e4897da6c437f126d128c0e6cc6f7ea26afa21bc53e7d9735a`.

No root deployment or actual user configuration changes were performed. On `sai-rog`, sudo requires a locally entered password. Root installation, private live access, backup/restore, and shared visibility with independently active sessions remain unverified. Fresh installations never overwrite existing state; upgrades and adding sessions to an existing service still need explicit operator steps.
