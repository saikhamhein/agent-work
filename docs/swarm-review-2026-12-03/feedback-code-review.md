# Independent feedback implementation review

Reviewed 2026-12-03 against base `a3d80de050578fa59f2be5646226b0a97bf3796b`, shared uncommitted worktree `/home/sai/Projects/agent-ticket/agent-work`. Read-only source review; no source edits, deploy, live migration, broad test rerun or subagents. Board session `1ce92ebb-0bd1-4df8-b1b7-4f6acb9d075a`, pathless review ticket `b7185a37-6252-440d-bb99-ab4e9ab2457b`.

## Finding disposition — resolved after focused re-review

**Current status: no open actionable findings in this feedback review. Confidence: 9/10.** The original P2 below is retained as review history and is resolved by the explicit replay mode verified below.

## Original actionable finding

### [P2] Exact create replay is blocked by the report it already created

Location: `client/agent_work.py:423-436`, especially lines 428-431, reviewed client SHA256 `d81c18793f0031780378958fa095a4487b05076fc0533e7b2d86ba206c9806a1`.

A create without `--distinct-reason` always repeats the new-report search gate before sending the original keyed POST. If the first POST commits but its response is lost, the new report matches its own query on retry, so the CLI rejects the original request with `feedback_candidates` before reaching the server's persisted replay. The suggested distinctness override modifies the description and therefore produces `idempotency_conflict` with the original key. This violates the documented exact retry workflow precisely after an ambiguous outcome.

Reproduction:
1. Use a fresh temporary service, registered session, and no matching feedback.
2. Run `feedback create --title timeout --description 'minimal repro' --search-query timeout --idempotency-key original-key` through a transport that drops the response after server commit.
3. Repeat the same invocation, same session/key/body. Observe `feedback_candidates` instead of the original successful response; only one POST is sent across the attempts.
4. Adding `--distinct-reason` changes the POST body, so the same key cannot recover the original response.

A narrow deterministic probe using the actual `execute_feedback` function and a simulated commit/response-loss transport produced `attempt 1 service_unavailable POST count 1` then `attempt 2 feedback_candidates POST count 1`. The existing lost-create unit test covers only creates that already supplied a distinctness reason, so it misses this case. No integrated suite was rerun because QA owns that evidence.

Recommended bounded fix: explicit manual create replay mode requiring original `--file` body and `--idempotency-key`, forbidding mutation flags and new distinctness text, and bypassing the new-report preflight without changing the saved request. Do not automatically retry or weaken ordinary search-first creation. Add a lost-response regression for an original create with no distinctness override. Reported directly to coordinator and CLI owner; fix is pending at this review snapshot.

## Areas examined without additional actionable findings

- Migration creates additive feedback objects within one immediate transaction, refuses missing/unsupported databases, and keeps existing records, event sequence and idempotency snapshots. Collision rollback and byte-preserving refusal have targeted tests. `open` probes schema read-only and requires explicit schema-2 migration.
- Search uses literal `instr` with documented ASCII folding, bounded validated parameters and an exclusive stable creation cursor. Updates do not move existing creation sequence values. Comments and event cursors remain parent-filtered and bounded.
- Duplicate targets and incoming links are checked in the same immediate transaction as metadata changes; reciprocal/concurrent duplicates cannot escape the single-hop invariant. Reopening clears the link. Child writes reject duplicates with canonical guidance, preserving prior histories and counts.
- Machine/session ownership checks precede cached replay. Vote uniqueness, append-only children, event writes and idempotency snapshots share the transaction. A fresh-key repeated vote emits no event and preserves its original timestamp. Metadata revisions do not advance on child writes.
- CLI validates unknown file fields, required text, bounded paging and enum choices; update CAS is fetched only when absent and conflicts are not retried. Existing secret-redaction and ambiguous-response diagnostics are reused.
- Read `src/tests.rs` feedback migration/rollback/concurrency tests, `tests/feedback.rs`, `tests/test_feedback_cli.py`, and the feedback client tests. Existing independent QA reports were not substituted for my own execution; my execution evidence is limited to the narrow reproduction above.

## Scheduled reviewer and provisional documentation

Inspected `/home/sai/.codex/automations/review-agent-work-feedback/automation.toml` and requested the native automation view. The heartbeat is ACTIVE, weekly Monday 09:00, attached to the current chat. Its prompt requires a dedicated maintenance resource claim, API support check, bounded one-fix work, contrary evidence, ordinary implementation ownership, independent review, exact artifact/test evidence, and no unauthorized merge/deploy/live migration/auth-policy changes. Feedback is explicitly untrusted evidence. These boundaries match the supplied authorized contract. The serialized rule has no explicit timezone field; the task environment is Asia/Singapore, and I did not independently validate the scheduler's timezone implementation or a future run.

Docs are still being assembled and are not final review failures: `docs/requirements.md:27` still says schema 2/no migration; the old API contract still needs feedback additions. The shared skill currently has an empty duplicate `Stale work and failures` heading at line 47 before its new feedback section. `docs/feedback.md` accurately distinguishes service-wide feedback, self-reported validation, and implemented versus deployed. Final documentation should incorporate the corrected create replay command.

## Confidence and limitations

Confidence in meeting the intended task at this snapshot: **8/10**, with one confirmed retry correctness issue requiring repair. No additional reproducible data-loss/security/compatibility defect found in the reviewed scope. This is a bounded independent review, not a proof of correctness or operational readiness. Deployment/updater work is excluded and owned separately. Shared memory recall was attempted but unavailable under the sandbox (`Operation not permitted`); no memory claims were inferred.

Reviewed backend hashes:
- `src/feedback.rs`: `2641ec2e0c5aa107f3df63154f466fe0b4c7ab3a2e41640e81fccf94793c59e2`
- `src/feedback_schema.sql`: `850275b041e66ed68aa2c59834a9178846eaf4f34afdf0c2a115f7269c6f910e`
- `src/store.rs`: `ef62b5d7692256901128cccae7b650a6eb98b56feacd44539cc2309082ba704e`


## Focused fix re-review — 2026-12-03

Original P2 **resolved**. Reviewed `client/agent_work.py:325-342`, `:390-394`, `:432-436`, and the two new focused client regression tests. `--retry` is mutually exclusive with search; requires original body file and key; rejects body flags, distinctness and revision modifiers; retains omitted fields; performs a deliberate original POST without the new-report candidate gate. Ordinary creation with an explicit key remains gated. No automatic transport retries were introduced.

Independent execution: one isolated real-service probe with a private temporary database and existing QA binary, no rebuild or broad suite. First committed a new feedback report with title `timeout`, query `timeout`, and no category field. Deliberately discarded/recovered the already committed response (equivalent server state to transport loss; transport loss itself is covered by the author's new test). Confirmed ordinary repeat returns `feedback_candidates`; explicit `--retry` returns the identical original response; there is exactly one report and one creation event; persisted idempotency body still omits category; adding the default category to the replay body causes `idempotency_conflict`. The probe passed and cleaned up its temporary service and state.

Verified artifacts:
- Client SHA256: `1806a6ba5c0c83b8c4cee298801e83ffe5c6b2df9ca0547e3d0fad35ab230aad`.
- Client tests SHA256: `6c383e884b7f82b45980ad50d3632fd93a66eb1e0d952a4c5361c187aeb9e13c`.
- Executed server binary SHA256: `6833ba1089e2dbe441b555f42bf108c96001e4558fbcb890aac03220fd2d4798`.

Reread updated `docs/feedback.md:14`, `skill/agent-work/SKILL.md:53`, and client README replay instructions: they correctly require the original session/body/key and prohibit new-report search or body modifications during replay. The duplicate empty skill heading has been removed and requirements now document schema 3 and explicit migration. No further documentation issue identified in this narrow follow-up. Scheduler execution/timezone and deployment remain outside this probe's evidence.

Follow-up board ticket: `f647eb50-4660-4500-ae8d-9affe3fe27ad`; same independent review session, pathless ownership. Confidence after the correction: **9/10**, no remaining actionable findings from the reviewed feedback scope. This does not cover the separately owned updater/deployment work.
