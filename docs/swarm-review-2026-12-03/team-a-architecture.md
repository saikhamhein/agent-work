# Team A — architecture review

Reviewed SHA: **a3d80de050578fa59f2be5646226b0a97bf3796b**, verified with `git rev-parse HEAD`. Date: 2026-12-03. AI reviewer; no claim of human credentials or demonstrated productivity multiplier. Read-only source review; no source edits, deployment, benchmark, or test-suite execution. Own pathless review ticket: `aa012f84-4f7a-41ea-ba7d-b090ba182592`.

## Opinion

Keep Agent Work as the small, authoritative ownership kernel. Its most valuable future is an **evidence-aware collaboration protocol for independently active agents**, with compact context and explicit handoffs. Spawning more workers is a different product. The current board already addresses one difficult problem well: serializing cooperative claims and surviving ambiguous responses. It does not decide what work is useful, whether two independent edits agree semantically, or whether a completion claim is true.

No confirmed current-scope correctness defect emerged from this architecture review. The findings below separate implementation scaling debt, deliberate limitations, and missing evidence. Priorities indicate what must be resolved before making stronger swarm claims, not severity of an existing security vulnerability.

## Five findings

### 1. P2 implementation scaling debt: history drives hot-path work across projects

**Evidence:** `src/store.rs:152-159` enumerates all object IDs and separately loads every JSON body; `src/store.rs:209-215` invokes that for every scope check before discarding other projects and terminal tasks; `src/store.rs:257-264` does the same for project reads. `src/store.rs:61` serializes requests behind one connection mutex. Context calls `project_tasks(..., None, ...)` at `src/store.rs:408`, includes every historical owner at `:411-418`, and returns every task at `:425`. Even text `status --status working` fetches full context and filters locally (`client/agent_work.py:410-415`). There is already a project index (`src/schema.sql:4`), but these paths do not use it.

**Why it matters:** A quiet project can become slower as unrelated projects accumulate completed work. Context-token volume also grows with history even when active coordination stays small. This is a source-derived complexity finding, not a measured saturation threshold or evidence that SQLite is unsuitable.

**Recommendation/tradeoff:** First select project/working candidates in SQL; add a bounded active-context projection and explicit paginated history. Preserve the existing context contract unless versioned or opt-in. Keep one transactional authority until measurements justify a more complicated storage design. Do not solve an unmeasured query problem by introducing consensus infrastructure.

**Acceptance experiment:** Hold 20 active tasks constant while varying terminal history (100, 10,000, 100,000) and unrelated projects; separately vary readers (1, 8, 32). Record p50/p95 claim/checkpoint/context latency, payload bytes/tokens, lock wait, busy failures and invariant failures on temporary databases. A proposed target is active-context payload independent of terminal history and negligible unrelated-project impact on claims; choose a hardware-specific latency budget before running. All atomicity/replay tests must still pass.

### 2. High future-design priority, deliberate boundary: ownership fencing stops at the board

**Evidence:** Requirement explicitly says direct filesystem/Git edits cannot be prevented (`docs/requirements.md:29`). Takeover replaces the owner (`src/mutations.rs:290-302`); owner checks apply to board mutations (`:232-235`). Revisions protect board changes (`src/model.rs:130-143`). No external write authority is issued or validated. Same-machine session IDs are cooperative labels, not separate authentication (`docs/api-contract.md:8`).

**Why it matters:** Paused A can resume a filesystem edit or hardware command after B takes over. A revision check on A's next checkpoint rejects the report but cannot undo the earlier side effect. Therefore “fences previous owner” is sound for board writes, not a guarantee that a stale agent cannot damage shared work. This is documented, not a present implementation defect.

**Recommendation/tradeoff:** Preserve explicit takeover and advisory staleness. For any future automated execution experiment, isolate edits in worktrees and make integration a separately authorized operation. External resource brokers would need their own enforceable ownership generations; adding a token field to the board alone is insufficient. A pre-action ownership read alone has a time-of-check/time-of-use race. Cross-tool enforcement is substantial product expansion.

**Acceptance experiment:** Suspend A before an external effect, transfer ownership to B, resume A. The current product should accurately demonstrate its limitation. A future enforcing adapter must reject A at the actual integration/device boundary while B succeeds, including delayed requests and restarts. No automatic takeover proposal is justified before this is resolved. Chubby's sequencers illustrate why the recipient of a protected operation must participate in validating ownership, rather than relying on a lock record alone: [original OSDI paper](https://research.google.com/archive/chubby-osdi06.pdf).

### 3. Highest-value opportunity, deliberate boundary: handoffs need artifact identity and acceptance evidence

**Evidence:** Completion accepts only revision and summary (`src/mutations.rs:191`) and transitions directly to done (`:284-288`). Task creation uses free-text workspace and description (`:127-134`); requirement explicitly excludes evidence gates/dependencies/reviews (`docs/requirements.md:40`). The field study caught QA testing the original clone instead of the modified worktree (`docs/field-study-2026-11-30.md:18`), and says success depended on recording where the edit lived (`:26`).

**Why it matters:** Path-disjoint work can still disagree about an API or requirement. A finished ticket can refer to the wrong checkout, stale commit, unreviewed result, or a local path inaccessible to another machine. More agents increase these opportunities; mutex-correct ownership cannot validate semantic integration.

**Proposal/tradeoff:** Trial a companion handoff manifest, outside the board state machine: exact objective/acceptance checks, upstream artifact IDs, repository and base/produced commit identities, artifact hashes, test command/result/environment, known uncertainty, intended consumer. Link it from current descriptions/summaries initially. A consumer verifies evidence against the exact artifact. Treat evidence as untrusted assertions until checked. Keep `done` as owner-reported completion; a companion can track consumer acceptance without silently changing it. Optional, explicit publication avoids exposing worktree content automatically.

**Acceptance experiment:** Re-run the wrong-clone story with identical agents and task budget, with and without manifests. Inject stale commits, a changed API contract, missing artifacts and falsely reported tests. Measure correct artifact selection, detected mismatches, handoff repair time and added tokens. The manifest must help a fresh agent reproduce the result without reading the entire prior chat. Adopt only if saved rework exceeds authoring/verification overhead.

### 4. P2 expansion risk, deliberate boundary: named resources cannot reserve shared physical assets across projects

**Evidence:** `src/store.rs:211-215` excludes other projects before checking resources (`:227-239`). The contract makes names project-scoped (`docs/requirements.md:13,25`). `src/tests.rs:1051-1065` deliberately verifies that `board:imx95` can be claimed in another project simultaneously.

**Why it matters:** The name resembles a physical bench, but two repositories using the same real device can both obtain successful claims. Case/alias differences also evade identity. This is correct under today's declared project-scoped semantics, not a broken mutual-exclusion implementation.

**Recommendation/tradeoff:** Document the operational boundary clearly. If cross-project device sharing is actually required, choose a canonical resource authority or external reservation broker with stable device IDs and explicit scope. Do not merely make every string globally unique: unrelated projects may legitimately use the same generic label. A dedicated shared resource project can support manual coordination but does not atomically combine reservations across projects; do not claim otherwise.

**Acceptance experiment:** Use two projects that refer to one simulated device and one unrelated similarly named device. A proposed global resource authority must reject concurrent ownership of the former and allow the latter; test resource transfer, stale owner resumption, and crash between file-scope and device reservation. Avoid calling a two-request protocol atomic.

### 5. High evidence priority: the existing trace cannot establish swarm productivity

**Evidence:** The study is three Codex agents on a synthetic same-host rig; cross-host, physical-device, other-provider and routine adoption remain unmeasured (`docs/field-study-2026-11-30.md:7-9`). Failed claims and local test runs come from participant observations, not solely the board (`:7`). Successful mutations append events (`docs/api-contract.md:9-12`); failed actions leave records unchanged. Consequently the board lacks complete exposure to failed attempts, actual edits/tests, read receipt, model cost and task quality. `docs/status.md:23,42` records an older deployed revision and unverified operational/provider checks; current HEAD must not be described as deployed from that document.

**Why it matters:** Ticket throughput can rise while useful throughput falls. The product might prevent conflicts, impose overhead, or do both; completion counts do not identify which. No 100x, universal swarm, or optimal-agent-count claim follows from the evidence.

**Acceptance experiment:** External evaluator compares (A) one strong agent, (B) multiple agents with explicit scopes but no board, (C) those agents plus current board, (D) board plus proposed manifests/compact context. Separate decomposable work from tightly coupled edits. Hold task sets/model versions and total budget comparable; randomize execution order and repeat seeds. Evaluate exact-artifact tests with blinded review; collect accepted outcomes, elapsed time, tokens/cost, duplicate work, lost edits, blocked time, handoff repair and human interventions. Report uncertainty and quality-cost-latency Pareto tradeoffs. A small pilot (e.g. 12 tasks × 3 repetitions) is feasibility evidence, not sufficient proof of general superiority. Failed-claim/adherence telemetry belongs in the external evaluation harness; do not silently change the audit event contract.

## Strengths to preserve

- One immediate transaction contains authentication-bound mutation, revision/ownership checks, event and retry response (`src/store.rs:89-128`). This is a useful consistency boundary.
- Cross-connection simultaneous claims are explicitly tested (`src/tests.rs:350-383`), rather than only serial mock calls.
- Checkpoint-versus-takeover races assert one winner (`src/tests.rs:493-521`). Staleness does not silently free work.
- Replay snapshots survive takeover/restart (`src/tests.rs:525-595`); event insertion failure rolls back task and retry response (`:663-691`). CLI ambiguous failures preserve the original request/key/revision (`client/agent_work.py:99-128`). I encountered and used this recovery flow during review registration, without inventing a new request.
- Strong scope discipline: no local competing queue, machine-scoped credentials, separate chat ownership, path/resource claim atomicity. These are coordination foundations, not intelligence claims.

## Ambitious architecture thesis

```text
independently active agents / existing user-authorized runners
                  |         |
         compact context   artifact + evidence manifests
                  |         |
       passive ownership board       optional evaluator/consumer
       claims + revisions + events   acceptance + cost + repair data
                  |                         |
           authoritative SQLite     exact artifacts / existing CI
```

The ambition is to make parallel work **composable and falsifiable**: a consumer can establish which output satisfies which requirement at which revision, and whether parallelism helped. Begin with manifest conventions and a benchmark harness; add a separate dependency/acceptance graph only if those trials expose recurring failures. Graph nodes would refer to exact artifacts, and edges would mean a verifiable consumer contract, not just “agent B follows agent A.” Advisory recommendations can be read by already-active agents; the board remains passive and all current sessions remain equal. Any runner, launch policy or automatic integration would require a distinct user-approved product decision.

## Research interpretation

[Anthropic's engineering report](https://www.anthropic.com/research/multi-agent-research-system) reports benefits on breadth-first research and large token costs, while warning that dependency-heavy coding is a poorer fit. Its figures are workload/vendor observations, not expected gains for this repository. Do not misread its 15× chat token comparison as a 15× single-agent comparison.

[MAST v3](https://arxiv.org/abs/2503.13657v3) studies 1,600+ traces across seven frameworks and identifies system-design, inter-agent-alignment and verification failures. This motivates testing handoffs and acceptance, not attributing every failure to model intelligence.

[Scaling Agent Systems v3](https://arxiv.org/abs/2512.08296v3) evaluates 260 configurations and finds task/architecture-dependent gains and losses, with tool overhead and capability saturation. Its predictive fit is imperfect; these results support matched baselines and topology experiments, not transferring a benchmark's numerical gain to Agent Work. The latest version differs from the older 180-configuration abstract in some search results.

## Things not to build now

- Always-on autonomous swarm dispatch, automatic stale takeover or lease expiry.
- All-to-all conversation broadcast, agent-count maximization, or mandatory debate for every task.
- Consensus/distributed databases, a second local queue, or a vector store to compensate for avoidable SQL/context growth.
- Board-enforced review/evidence/dependency policy that silently contradicts the current product contract.
- A “safe to edit” promise based solely on ownership reads, project-scoped hardware names, or current revision numbers.

Confidence: **8/10** in the architecture diagnosis and staged direction; **5/10** that the companion protocol will improve net productivity before controlled measurement. Limits: static source and existing-test inspection only; no fresh test/benchmark execution, no adversarial production audit, no verified live HEAD deployment, no genuine cross-provider or hardware experiment. Team A empirical reviewer independently corroborated the evaluation gap and scan mechanism; that collaboration is not an independent second opinion on Team A's final proposal.
