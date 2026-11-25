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

## Deployment and operations

The private repository is pushed to [saikhamhein/agent-work](https://github.com/saikhamhein/agent-work). The shared skill is tracked at `skill/agent-work/SKILL.md`. The earlier one-off `/tmp/deploy-agent-work-sai-rog.py` is superseded by the reusable tracked `deploy/install.py`; use the [deployment runbook](deployment.md) for its inputs and commands.

Skill compatibility checked against official Codex, Claude Code and DeepSeek Harness documentation. One instruction-only `SKILL.md` uses `name`/`description` frontmatter, common CLI commands and an assigned config path for every agent. It passed the Codex skill-creator validator and Claude Code strict validation in a temporary discovery directory. The installed DeepSeek filesystem provider discovered a temporary `user-agents` symlink and loaded the exact skill body with no warnings. These are format/discovery checks, not a live three-agent service pilot. See [shared agent setup](agent-workflow.md).

Installer/helper validation: all 10 `tests/test_install.py` checks passed with resource warnings treated as errors. Two temporary CLI provisioning checks (legacy specifications and optional chat metadata/custom ports) passed actual release-server `init`/`check`, private mode checks, secret-output checks and overwrite refusal. Python compilation, local Markdown links and whitespace checks passed. An independent read-only review found a privileged HTTPS-port probe issue, which was fixed and covered by a regression check; no further actionable findings. This does not change the 48 product tests recorded above; backend/CLI code is unchanged and their suites were not rerun.

The real read-only installer preflight passed on `sai-rog` at commit `d5487f6`, using private ignored specifications at `.deployment/sessions.json`, the two actual Codex chat IDs, client user `sai`, backend port 8790 and `https://sai-rog.tail8d2936.ts.net:8791`. It generated no credentials or installation state. The release binary still matches SHA256 `c4cf2d6d78a452e4897da6c437f126d128c0e6cc6f7ea26afa21bc53e7d9735a`.

On 2026-11-25 the user ran the tracked root installer successfully on `sai-rog` at **`ab3a0a5d7e55ac86f6205182fc11c7eeb83fbbfa`**. Its report confirms authenticated HTTPS, 401 without a token, service restart and preserved prior Tailscale mappings. Coordinator independently verified:

- `agent-work.service` is enabled, active/running, under dedicated user `agent-work`.
- The installed binary matches the release SHA256 above; installed shared skill contents match the tracked source.
- Backend listens only on `127.0.0.1:8790`; authenticated loopback and `https://sai-rog.tail8d2936.ts.net:8791` health return 200 with API version 1; both reject missing tokens with 401.
- This chat's client config is owned by `sai` with mode 0600; its config/session directories have mode 0700.
- Existing agent-memory user service remains active, and its HTTPS 8787 mapping is unchanged.
- Actual root chat registered as session `0712096e-8a05-4834-a690-85ae82a27fad`; stable project `08278f8d-469e-4085-872d-94d3f7880e15` maps this checkout. Deployment-verification task: `70d8f13b-9abe-4d79-a577-d9d9b510ae38`.
- Two actual Codex chats completed the live visibility pilot using distinct credentials. CLI chat `01a210a6-84fc-75f1-8209-3b96e81605dd` saw the root ticket/owner/paths, reported its duplicate claim rejected with `invalid_state`, and created/claimed/checkpointed/completed disjoint ticket `6236eb10-f762-4e4a-a493-c4e5fbdaefce`. Coordinator independently reread context/events: root ownership stayed at revision 2; the second ticket was done at revision 4 with the second session's identity, and events 7–10 recorded its lifecycle. Latest event cursor at that check: 10.

The deployed database's snapshot/restore drill, access from a separate machine, and actual Claude/DeepSeek usage remain unverified. Fresh installations never overwrite existing state; upgrades and adding sessions to an existing service still need explicit operator steps.

## Office-laptop client installer

Added tracked `deploy/install-client.py`, a user-level Python installer for the CLI and shared skill. It needs no sudo/Rust and does not create a server, credentials, or local database. Installation copies work independently of the source checkout. Identical reruns are allowed; conflicting files/links are refused before mutation, and existing private configs are untouched. See [client setup](deployment.md#client-installation).

Six focused `tests/test_install_client.py` checks passed with resource warnings treated as errors, using temporary user directories and the actual installed CLI. They cover checkout independence, both shared-skill discovery links, non-mutating preflight, credential-preserving reruns, and file/dangling-link/parent conflicts. Installer help and Python compilation passed. Backend/server installation behavior is unchanged; their suites were not rerun. Linux was exercised; macOS and the office laptop remain untested. Next: user runs the client installer, then supplies SSH access for connection/session setup.
