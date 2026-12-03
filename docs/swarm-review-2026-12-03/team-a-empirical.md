# Team A empirical review: Agent Work as swarm infrastructure

Reviewed source HEAD `a3d80de050578fa59f2be5646226b0a97bf3796b` on 2026-12-03, read only. Repository root for all source references: `/home/sai/Projects/agent-ticket/agent-work`. No suites, load benchmarks, model trials, deployments or physical-device experiments were run. The working tree was clean when inspected. I registered my own session and claimed a pathless review ticket; these board bookkeeping mutations are separate from source review.

## Verdict

Agent Work has a credible, deliberately narrow role: a durable shared ownership substrate for independently active agents. Its ambitious opportunity is to make useful parallelism measurable and recoverable across tools/providers, without becoming the executor. It currently demonstrates a small cooperative handoff and carefully designed ownership semantics. It does **not** establish that a swarm is faster, cheaper, more correct, or more autonomous than a strong single agent—or that the board improves a swarm relative to the same swarm without it.

Confidence: **9/10** in this evidence boundary; **8/10** in the source-backed assessment of coordination mechanisms; **2/10** in any presently asserted net productivity advantage, because the necessary comparison has not been done. These are reviewer judgments, not calibrated experimental probabilities.

## Six findings

### 1. The product has a defensible architectural niche, but it is not an orchestrator

`README.md:3-11`, `docs/requirements.md:5`, and `docs/requirements.md:40` explicitly make the board passive and exclude dispatch, dependencies, review gates and model launching. This is compatible with heterogeneous agents and external execution frameworks. It also means completion of a ticket cannot establish completion of the user's objective. An external worker/harness still chooses work, checks dependencies, transports artifacts, verifies results and decides when to stop.

For comparison, Microsoft's official [AutoGen Swarm documentation](https://microsoft.github.io/autogen/stable/user-guide/agentchat-user-guide/swarm.html) describes tool-call handoffs, shared message context, next-speaker selection and termination conditions. Those are execution semantics that this board intentionally does not supply. Therefore compare it as an optional substrate under a fixed runner, not as a head-to-head replacement for an entire multi-agent framework. This is a scope distinction, not a request to add excluded features.

### 2. The three-agent study is valuable usability evidence, not a productivity experiment

`docs/field-study-2026-11-30.md:7-9` reports three Codex participants, two logical machines on one host, assigned roles, a synthetic rig and a facilitator-created abandoned draft. It explicitly leaves physical hardware, actual inter-host transfer, other providers and routine adoption unmeasured. At `:18-20`, firmware supplied the correct worktree, QA narrowed its claim and obtained the bench, and the operator recovered history after takeover. At `:26-28`, the report identifies independent checks and reproductions supporting scoped fixes.

That is good formative research: it finds failures that API tests missed. It lacks randomized/control conditions, repeated task families, cost/token counts, wall-clock results, intervention counts and a strong single-agent baseline. The tiny temperature-label change cannot support a broad engineering-speed claim. Three completed tickets are workflow state, not three independent task-quality observations. The reported **9/10** at `:28` applies to the proposed fixes, not swarm effectiveness.

Revision boundaries matter: study baseline is `f60b74c`; candidate recheck is `4bc5cc9` (`:32-34`); reviewed source is `a3d80de`. `docs/status.md:23` identifies installed code as `79cd456`, and `:7` still says PR review/deployment pending. Treat the status as a historical handoff, not fresh verification of today's installed revision. I did not verify installed artifact hashes.

### 3. Ownership correctness has meaningful tests, but only inside the board's boundary

`src/tests.rs:350-383` races claims through two separate Store connections and checks one success, one conflict and one claim event. `:493-521` checks checkpoint/takeover competition. `:525-595` checks replay after takeover and restart without restoring old ownership or appending events. `:663-691` injects event failure and checks atomic rollback. `tests/test_board_cli.py:195-218` exercises partial resource handoff and failed-scope rollback through the real CLI/server fixture. These are substantive correctness tests, not merely implementation mirrors. I read them; I did not rerun them.

The contract (`docs/api-contract.md:9-11`, `:100-107`) and implementation (`src/store.rs:61-128`) combine transactionality, revision checks and persisted successful-response replay. These can prevent two cooperating board clients from holding overlapping declared scope. They cannot prevent an old owner editing files after takeover, work performed without claiming, incorrect workspace selection, or false completion reports (`README.md:91`; `docs/requirements.md:29`). Board fencing is not filesystem or hardware fencing. Exact project-local resource names also cannot identify the same physical device under different projects or aliases (`docs/api-contract.md:100-101`). Those are important operating assumptions, not automatically bugs.

### 4. The most consequential swarm failures are semantic and behavioral, not just simultaneous writes

The field study already shows a correct ownership record did not tell QA which checkout held the edit (`field-study:18,26`). `docs/api-contract.md:38` makes workspace free text and blocker non-gating; `:118` completes without artifact or evidence fields. `docs/agent-workflow.md:17` explicitly acknowledges that skill discovery does not guarantee board checks.

Plausible failure modes to test: stale-context decisions; ignored checkpoints; parallel edits to disjoint files with incompatible APIs; duplicate investigation under different titles; incorrect “done”; untested artifact handoff; local paths unusable on another host; idle owners retaining scarce resources; and two working tickets each retaining one resource while requesting the other's resource. Per-ticket atomic acquisition prevents partial acquisition within one request, but does not establish deadlock freedom or fairness across already-held ticket scopes. Stale status intentionally retains holds (`requirements:18,35`), trading accidental overlap prevention for externally managed recovery.

The primary [MAST paper, v3](https://arxiv.org/abs/2503.13657v3) analyzes 1,600+ annotated traces across seven frameworks and identifies 14 failure modes across system design, inter-agent misalignment and verification. Its [taxonomy](https://arxiv.org/html/2503.13657v3) includes history loss, ignored input, reasoning/action mismatch and incomplete verification. Use it to label failures; do not import its observed rates as Agent Work's rates. The board plausibly reduces some ownership ambiguity, but provides no evidence that it fixes those broader categories.

### 5. There are two coordination taxes: model attention and serialized board work

`src/store.rs:152-159` lists all IDs and loads every record individually. `:210-215` invokes that global task load before filtering working tasks/project for scope conflicts; `:257-264` does so for project task lists. `:406-425` returns all project tasks and associated owners in context. Every request takes the same process mutex (`:61`), while `src/api.rs:24,169-175` admits at most 64 in-flight blocking operations before a busy error. `client/agent_work.py:348-350,374-390` adds identity and, by default, revision reads to mutations. Text filtered status still fetches full context (`:410-415`).

Inference: growing terminal history and unrelated-project task counts can increase request work even with fixed active-agent count. Full-context polling can also grow tokens and distract agents. This is not a measured capacity ceiling, and SQLite alone is not the diagnosis. The useful experiment varies history size independently of agent count, and separates server time, wire size and model-consumed tokens. Event cursor reads already provide a bounded mechanism (`store:428-450`; schema index `src/schema.sql:7`), but workflow adherence and polling cadence determine whether agents use it.

The primary [Scaling Agent Systems paper, v3](https://arxiv.org/abs/2512.08296v3) reports 260 configurations over six benchmarks with controlled tools/prompts/compute and task-dependent gains or losses. Its [limitations](https://arxiv.org/html/2512.08296v3) describe only preliminary scaling to nine agents and leave larger collectives an open question. This supports testing task/architecture fit, not extrapolating a universal multiplier. Anthropic's [engineering account](https://www.anthropic.com/research/multi-agent-research-system) likewise reports that token use and task parallelizability matter, with poor fit for tightly dependent work. Its internal research results are not evidence for this repository.

### 6. The event log is a reliable state-change audit, not sufficient experimental telemetry

Successful mutations append events; failed actions leave records unchanged (`docs/api-contract.md:9-12,44`; `src/store.rs:126-128`). Reads do not emit events. The field study explicitly puts failed claims and local tests in participant observations/completion summaries (`field-study:7`). The board thus lacks direct evidence of who actually saw a checkpoint, prevented versus attempted collisions, edits, test execution, retries that never succeeded, token spending or human interventions. A claim-conflict count extracted only from events would be wrong.

Instrument the external experiment harness, without changing product scope: request attempts/outcomes/latency, model/tool usage, board observations, file/artifact hashes, test results and facilitator interventions. Use a monotonic clock for local durations plus correlated IDs across hosts. Keep board-reported “done” separate from independently verified end-state success.

## Falsifiable experiment program

**Primary question:** For which task and interruption regimes does adding the passive board move a fixed agent system onto a better quality/cost/latency frontier?

### Controlled causal comparison

Use a paired 2×2 experiment: one agent/no board, one agent/board, multiple agents/no board, multiple agents/board. A neutral harness supplies identical task material, artifacts, scheduling opportunities and tools; it does not rescue one arm more often. Keep the same non-board communication channel and human assistance policy across comparable arms. The no-board arm may use its ordinary permitted coordination channel; prohibit hidden substitution with another locking/ticket service. The estimand includes the actual cost of following the board skill. An optional text-ledger arm separates shared visibility from atomic ownership semantics.

Start with a minimal diagnostic: 12 held-out tasks (three each from independent work, coupled changes, shared-resource handoff, and interruption recovery), with two repeated runs per arm: 96 runs total. Use this only to estimate variance and identify large failures, not to announce victory. Pre-register outcomes and power the confirmatory sample from the pilot; a 120-task, three-repeat campaign would yield 1,440 runs for four arms. Repeated seeds are clustered by task, not counted as independent task samples. Run number-of-agent sweeps at 1, 2, 4 and 8 first; 16/32 are later stress/exploration points only if the earlier budget/quality results justify them.

Use separate budget regimes: equal aggregate model/tool spend to isolate architecture, and equal wall-clock deadline to measure attainable output with parallel resources. Report the unconstrained operating point separately. Keep model versions, effort, temperature, context limits, hardware/tool capacity, runner, task prompts and decomposition policy fixed or explicitly randomized. Allow the single agent the same parallel tool capabilities. A multi-agent result with extra aggregate compute is not a free coordination gain.

### Task families and ablations

1. Independent modules with unambiguous acceptance tests: the favorable parallelism case.
2. Coupled API/schema changes across disjoint paths: tests whether ownership hides semantic conflict.
3. Shared bench/resource workflows: narrow holds, contention, wrong aliases, cross-project identity and hold-and-wait scenarios.
4. Long investigations with interruptions: compaction, owner disappearance, delayed checkpoint reads and explicit takeover.
5. Two-host artifact transfer and mixed-provider sessions: same-revision evidence and actual portability, not two machine labels on one host.
6. Ambiguous verification tasks with plausible but wrong “done” reports: hidden tests plus blinded expert outcome review.

Randomize seeded failures at predeclared task phases: lost POST response, delayed/out-of-order agent observation, service restart/outage, abandoned owner, stale replay, wrong workspace and misleading progress. Do not give only board arms more faults. Compare recovery against fault-free controls. Measure board compliance both as intention-to-treat (all assigned runs) and secondary per-protocol analysis; silently dropping agents that forget the board inflates effectiveness.

### Measurements and analysis

Primary outcomes: independently verified completion under deadline/budget, hidden-test pass rate, introduced regressions and unresolved requirements. Report time-to-verified-completion, total model input/output/reasoning tokens when exposed, cached-token accounting, dollar spend with recorded price schedule, tool/server costs and human intervention minutes. Failed runs consume cost and receive censored completion times rather than disappearing from averages.

Coordination outcomes: duplicated work judged from traces/artifacts, attempted and actual scope violations, stale-decision incidents, time waiting for held resources, handoff success, artifact-revision mismatches, false completion, takeover recovery time, and board command/observation tokens. Code reviewers and outcome raters should be blind to arm; adjudicate disagreements. Use MAST plus board-specific codes for failure analysis, not an LLM judge alone as ground truth.

Report paired effects and task-clustered confidence intervals, stratified by task family. Estimate the interaction between board presence and multiple agents rather than attributing every multi-agent improvement to the board. Plot quality vs total cost and quality vs latency; avoid one combined score that hides quality regressions. Publish task manifests, exact revisions, prompts, privacy-scrubbed traces, interventions and negative results.

### Bounded infrastructure benchmark, independent of LLM trials

Use only a temporary database/service pinned to the reviewed revision. Factor total task history at 100/1,000/10,000 (and 100,000 if justified), fixed working-task count, multiple projects, 1/4/16/64 concurrent clients, short/large summaries and 1/5/30-second polling. Exercise context, filtered task list, event cursor, claim/checkpoint and same-resource contention separately. Measure p50/p95/p99 latency, errors, throughput, CPU/RSS, bytes and invariant violations. Explicitly compare adding unrelated-project history against same-project history. Bound duration and database size, retain failures, clean temporary artifacts. This is a proposed benchmark, not a result.

### Decision rules

Predeclare a practically meaningful improvement, for example at least 20% lower duplicate-work cost on contention tasks with no more than a 2 percentage-point loss in verified completion, supported by uncertainty intervals. These are proposed thresholds for agreement, not observed facts. Reject the board-benefit hypothesis if the relevant confidence interval excludes the practical benefit, if quality degrades beyond the margin, or if gains vanish under equal aggregate compute. Do not interpret an underpowered null as equivalence. Favor task-conditional adoption if benefits occur only in contention/interruption regimes. A finding that one strong agent wins sequential tasks is a useful result.

The ambitious target is a reproducible operating envelope: which workloads, team sizes, histories and failure rates benefit from passive ownership coordination—and when an agent should choose less collaboration. That would be a more valuable contribution than an unsupported universal “100×” claim.

