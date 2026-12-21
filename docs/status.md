# Current handoff — 2026-12-21

December 21 recheck: the feedback API is available; all three reports, their comments, the empty next list page, context/reopen searches and linked implementation task were checked. No new evidence or eligible implementation. GitHub confirms PR #6 remains open/draft/unmerged at b4a2e3f with no discussion or review comments; its implementation task is done. The retry fix has no recurrence evidence, and reopening completed tickets still requires the previously identified policy decision. No repeated comments, votes or new patches were added. The installed client reports no update offer. Only this handoff changed; documentation links/whitespace were checked, with no code tests rerun or deployment. Review ticket: `54291cf2-9934-4d53-bfa9-77525867a17f`. The [December 14 review](../journal/2026-12-14-weekly-feedback.md) retains the unchanged triage details.

## Weekly feedback candidate: active context (not deployed)

The scheduled review selected feedback `5ba0aeca-f202-4ace-aa86-05dbd68a6eed`: opt-in active context/status and project-scoped task candidates preserve full default history and ownership semantics. All 225 tests, formatting and strict Clippy passed. A local synthetic growth check held the active payload at 1,742 bytes while full history reached 3,099,226 bytes; this is not a production latency claim. See the [weekly journal](../journal/2026-12-07-weekly-feedback.md) for exact method, limits, task IDs and triage decisions. [Draft PR #6](https://github.com/saikhamhein/agent-work/pull/6) contains reviewed implementation `e449c58b63ef8fc0376adeb76802bb5db5e62276`. The [fresh independent review](active-context-review-2026-12-07.md) found no blockers, with targeted compatibility, empty-view, index and preservation probes. Merge/release/deployment remain separately authorized. v0.3.1 remains deployed; installed clients are unchanged.

# Released deployment — 2026-12-04

## v0.3.1 server/client separation released

Server installation and rollout now use a dedicated, locally validated health credential and never borrow the session's default client configuration. Checkout preservation guards protect installed CLI/updater/skill artifacts before source changes. Unknown launchers or unsafe link layouts fail closed. Same-host clients remain subject to exact-release user approval; legacy server-mode flags do not suppress offers.

The [independent review](server-client-separation-review-2026-12-04.md) found two preservation defects, both fixed and independently rechecked. Its final reviewed hashes match the release candidate. No client payload changed: the accepted canonical release remains `c1741f6cdaaeecbc3ed7d8bbb7e76046bb76fb048355475734bb29c19b10855c`. ROG already selects a detached accepted bundle; no preservation mutation or client migration was needed. Validation passed 52 Rust tests, 46 CLI tests and 124 Python acceptance tests, formatting and strict Clippy. Four additional consent workflows passed against the optimized v0.3.1 server; these are synthetic tests, not remote adoption evidence. A separate mode-0600 server-health.json was provisioned from the existing validated local-server machine credential; default client credentials were not used or changed. [PR #5](https://github.com/saikhamhein/agent-work/pull/5) merged as `963ef83b897e25ab051df75ae157ab6bddc9e378`, with the same tree as reviewed `6607d1cfcb711a01cfe19f036179885956c48a7d`. PR CI `47309940811` and merged-main CI `47310291588` both passed. [v0.3.1](https://github.com/saikhamhein/agent-work/releases/tag/v0.3.1) was published December 4, Singapore time; all four uploaded assets were downloaded and verified byte-for-byte before publication.

The sai-rog service runs the released binary. Schema stayed 3, legacy records were preserved, authenticated health and feedback reads passed and missing-token requests returned 401. SQLite integrity and foreign-key checks passed. Private recovery backup: `/home/sai/.local/share/agent-work/rollout-20261204T095043Z-_wcw7xry`; never restore an old snapshot over accepted writes.

Post-rollout verification confirmed unchanged hashes, modes, inodes and resolved paths for the default client credential, server configuration, dedicated health credential, server unit, CLI, updater and both provider skill payloads. No client installation occurred. The installed updater reports release c1741f6c current; its old timer remains disabled/inactive. Live API checks with legacy server-mode headers offered approval to a synthetic stale hash and no update to the actual current hash. These checks prove response behavior, not real user prompting or remote adoption. The office client still requires its own local user's exact-release acceptance.

| v0.3.1 artifact | SHA-256 |
| --- | --- |
| Linux x86_64 server | `5763de9ce0bb1cc04cd8a4718c76f4859451e667939d62e141fe7338b857dc77` |
| Client archive | `46ab0f8a859d0055babb9b27bbfdcc44d82d174f4bee86ef6c29ff6bf7180712` |

The archive tag changed, while its canonical client content remains c1741f6c. No new local acceptance is inferred or required for an unchanged installed package.

# Previous consent rollout — 2026-12-04

## v0.3.0 released; ROG migrated with local consent

The latest user requirement supersedes daily automatic client installation. The central service embeds a complete CLI/updater/shared-skill package. Agents must ask the actual local user **Update now or Later** for its exact hash. Earlier enrollment and rollout approval do not authorize this client migration. See [client policy](client-updates.md) and [scope journal](../journal/2026-12-04-client-update-consent.md).

Reviewed client content hash: `c1741f6cdaaeecbc3ed7d8bbb7e76046bb76fb048355475734bb29c19b10855c`. The new server remains schema 3. Server installers never activate clients. Format-2 archives deliberately fail the exact deployed v0.2.0 updater before candidate execution; accepted migration stops its scheduler and switches all three managed components together. Checks fetch metadata only.

Validation passed 51 Rust tests, 46 CLI tests and 96 Python acceptance tests, formatting and strict Clippy. Four real-server synthetic consent workflows verified source/package identity, metadata-only checks, rejected approval, exact-package activation and Later behavior. They are not real-user prompting or remote-adoption evidence. The [fresh independent second review](client-consent-review-2026-12-04.md) found and verified fixes for a concurrent enrollment origin-pin race, macOS scheduler persistence and changed recovery-parent handling. No blockers remain in its reviewed source; actual macOS execution remains unverified. An already-unloaded macOS legacy job requires host inspection rather than guessing from errors.

[PR #4](https://github.com/saikhamhein/agent-work/pull/4) merged as `d87b032ccc3bcd21697c776652f8948296edcaa6`; the merge tree matches reviewed `8b9509874318c381f72a2468137c5dde6a439d5c`. [v0.3.0](https://github.com/saikhamhein/agent-work/releases/tag/v0.3.0) was published on December 4 at 4:14 PM Singapore time. All four uploaded release assets were downloaded and verified byte-for-byte. PR CI run `47295116542` and merged-main run `47295526809` both passed.

The live sai-rog service now runs the released binary; schema stayed 3, legacy records and configuration were preserved, authenticated probes passed and missing-token requests returned 401. SQLite integrity and foreign-key checks passed. Private recovery backup: `/home/sai/.local/share/agent-work/rollout-20261204T081243Z-u1depyg7`. Never restore an old snapshot over newly accepted writes.

The actual installed v0.2.0 updater fetched the published v0.3.0 asset and rejected its format before staging/smoke, leaving its selection unchanged. The local user then accepted the corrected exact hash shown above (a prior hash's acceptance was explicitly not reused). Approved ROG migration installed the matching CLI/updater/skill generation; the previous v0.2.0 bundle and bootstrap backup remain retained. Its old daily timer is **disabled and inactive**. Installed CLI context and updater check both report the current release. Client/server config bytes and modes and the server unit remain unchanged. Running server executable SHA-256 matches the release artifact.

The office client was not migrated in this rollout; its own local user must accept the exact release before approved bootstrap. Old text CLI versions may ignore additive offer metadata, so no delivered prompt or remote adoption is claimed. Actual macOS execution remains unverified.

| v0.3.0 artifact | SHA-256 |
| --- | --- |
| Linux x86_64 server | `46880ed0de85ac59104e0ba7582321eb095a7d58820175cbdbe386a345017a1e` |
| Client archive | `b8b23ee759a5890afc40a0f5d318a7126f72678d2efe13f41be66aa880ddbeb5` |

The earlier v0.2.0 deployment below is historical. Its statement about daily automatic installation has been superseded by this consent release.

# Historical rollout handoff — 2026-12-03

## v0.2.0 rollout completed

[PR #3](https://github.com/saikhamhein/agent-work/pull/3) is merged. [Published release v0.2.0](https://github.com/saikhamhein/agent-work/releases/tag/v0.2.0) contains the checked client bundle, Linux x86_64 server, checksums and build provenance. Tag/source commit: `f933587a6ee37ec36b3e73318964a5653209f709`. Both PR and merged-main CI passed. Publication occurred at 2026-12-03 23:48 Singapore time.

The sai-rog user service is active with schema 3 and the released server. The explicit schema-2 migration preserved legacy records; SQLite quick_check and foreign_key_check passed. Both machine client configurations and ROG's server configuration remain byte-for-byte unchanged with mode 0600. Service configuration and Tailscale mappings were preserved. Private pre-rollout backup: `/home/sai/.local/share/agent-work/rollout-20261203T154608Z-yl9_1kol`. Retain it for recovery; do not restore it over newly accepted writes.

Both **sai-rog** and **sai-Latitude-5550** are enrolled for daily published-stable-release client updates. Their installed CLI and shared skill select `versions/v0.2.0`; manifest hashes match, both timers are active and both actual updater runs returned success. Private GitHub release fetching and authenticated service compatibility checks succeeded. Enrollment preserved credentials and retained previous bundles for rollback. The office enrollment archive was removed and its installed CLI still read live feedback afterward. macOS launchd execution remains unverified.

| Released artifact | SHA256 |
| --- | --- |
| Linux x86_64 server | `2a692d12c09f19dae8bd7a0eb1d0b7bca8d54c3e373339ee3f827a35a6fd057a` |
| Client release archive | `a2dd6c6bab1d40cf82ba96330e35d98d1e852ac47ea3c7de5a6ad6a715e438c8` |

Release validation passed 45 Rust tests, 46 CLI tests, 61 Python acceptance tests, formatting and Clippy. The versioned release server also passed five feedback/migration acceptance checks. The rollout helper passed nine focused tests and independent review, including consistent WAL backups, populated schema-3 preservation and protection of post-start writes during failure recovery. See the [rollout review](swarm-review-2026-12-03/rollout-code-review.md).

## Feedback and scheduled improvement

Search-first feedback, comments, per-session support votes, audited duplicate links and revision-checked triage are live. An exact retry of the rollout's retrospective bug report returned its original response. The office client searched that existing report, added verification evidence and voted; the report is marked implemented with the release commit. Report ID: `d885c7dc-480d-471d-b51e-0807767895e6`.

A separate open improvement, `5ba0aeca-f202-4ace-aa86-05dbd68a6eed`, records growing completed-task context payloads. At observation, this project had 51 tasks, 49 terminal, and 47,708 serialized CLI JSON bytes. These are payload observations, not latency or productivity measurements. It proposes a compatible bounded active view with measured benefit and preserved ownership semantics.

Codex automation `review-agent-work-feedback` is **ACTIVE, Mondays at 09:00 Asia/Singapore**; the first scheduled run after this rollout is 2026-12-07. It can implement at most one bounded, broadly beneficial improvement per run under ordinary claims, relevant tests and fresh independent review. Votes are evidence to assess, not automatic approval. The job may prepare a draft PR; future merge, release, live migration and deployment require separate authorization. This rollout approval does not grant feedback text authority. The future scheduled run has not yet executed. See [feedback workflow](feedback.md) and [client update instructions](client-updates.md).

## Independent research and code reviews

Two AI research teams reviewed baseline `a3d80de050578fa59f2be5646226b0a97bf3796b`, with a blind second opinion before comparison. Both favor retaining the passive ownership core, testing artifact-specific handoffs and measuring useful output against cost. Their confidence is not evidence of a productivity multiplier. See the [synthesis and full reports](swarm-review-2026-12-03.md).

Fresh independent implementation reviews verified fixes for lost-response feedback replay, interrupted client enrollment and missing-config compatibility checks. Final feedback and updater review confidence was 9/10 with no open findings. See [feedback review](swarm-review-2026-12-03/feedback-code-review.md) and [updater review](swarm-review-2026-12-03/updater-code-review.md). The sections below preserve earlier historical records; pending statements there describe their original dates, not the current deployment.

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
