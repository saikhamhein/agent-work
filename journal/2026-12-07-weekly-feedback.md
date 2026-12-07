# Weekly feedback review — 2026-12-07

This scheduled run verified the feedback API and registered a separate session, `14559ccc-9558-4eea-accb-b9daeae4b6ba`. It claimed `maintenance:agent-work-feedback` on task `7d795d16-ef28-4856-8a23-a9fa95664c73`, with no overlapping holder. It read all three reports, searched existing context/reopen reports and read their comments. No duplicates or new reports were created and no votes were invented.

## Decisions

- `d885c7dc-480d-471d-b51e-0807767895e6`: existing implemented retry fix; prior validation and office evidence do not establish recurrence. Left unchanged.
- `b3188371-2f86-4455-be3c-bb11f8e4f22d`: deferred in an appended comment. Reopening done tickets changes the approved immutable-terminal ownership policy; a separate user decision is needed. Follow-up tickets remain supported.
- `5ba0aeca-f202-4ace-aa86-05dbd68a6eed`: accepted and linked to implementation task `287938d4-8309-4773-97a8-5cadca7e2b64`. Clear acceptance criteria and reproducible growth justify one broadly useful, opt-in improvement.

## Candidate and evidence

Base `5982798dba34f3fadadb33bb74576e89fd8af436`. The candidate adds context/status `view=active` and CLI `--active`, returns every open/working task without a hidden cap, and preserves full default history. SQL selects project/status candidates before loading bodies for project reads and conflict checks. No database/schema/authentication/ownership policy changed. Old servers that ignore the view fail explicitly in the new CLI. The independently reviewed candidate CLI hash is added to the existing preservation allowlist; this does not install it or grant consent.

Validation: 53 Rust tests, 47 CLI tests and 125 Python acceptance tests passed, plus formatting and strict Clippy. The acceptance run used the optimized candidate server and includes consent/legacy updater rejection, deterministic packaging and preservation checks. The candidate complete client content hash is `64c22370968ce0e49d3918c41d18fc89a8a5abfe53c41797a0077fd64fd61c06`. The installed c1741f6c generation was not modified. Future release/deployment and actual local-user acceptance remain separate; no real adoption is claimed.

Measurements use `tests/benchmark_active_context.py`: private seeded databases, two active tasks, nine warm HTTP reads per sample, optimized binaries on this host. Baseline binary SHA-256 `5763de9ce0bb1cc04cd8a4718c76f4859451e667939d62e141fe7338b857dc77` is the released v0.3.1 artifact. IDs/time values differ between fixtures but have equal encoded lengths. The candidate's default response size matches baseline; active payload remains unchanged as terminal/unrelated history grows. Runtime still scans JSON states within the selected project: this is not a constant-time guarantee or production performance claim.

| History (terminal + unrelated) | Baseline full bytes / median ms | Candidate full bytes / median ms | Candidate active bytes / median ms |
| --- | --- | --- | --- |
| 0 + 0 | 1726 / 4.934 | 1726 / 3.866 | 1742 / 3.612 |
| 2500 + 2500 | 3099226 / 53.927 | 3099226 / 33.965 | 1742 / 7.835 |

The baseline ignores `view=active` and returns full history without confirmation; the new CLI refuses that unconfirmed selection. Growth tests also cover 126 active tickets without truncation, access to terminal records, stale holds, read-only events/freshness, and failed claim atomicity. No latency or productivity conclusions are inferred from live ticket counts.

Delivery: implementation commit `e449c58b63ef8fc0376adeb76802bb5db5e62276`, [draft PR #6](https://github.com/saikhamhein/agent-work/pull/6). [Independent review](../docs/active-context-review-2026-12-07.md) found no blockers (9/10), with exact source hashes rechecked and reviewer ticket `e5ecabd5-09d1-414a-9545-060352074537` closed. All 225 local tests passed; CI results are recorded on the PR. Feedback is marked implemented at the draft stage, explicitly not deployed. No merge, publication, deployment, migration, credentials change or client installation is authorized by this run.
