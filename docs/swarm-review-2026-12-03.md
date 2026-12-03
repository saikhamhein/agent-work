# AI swarm research review — 2026-12-03

Reviewed source: `a3d80de050578fa59f2be5646226b0a97bf3796b`. Two AI research teams reviewed the same checkout. Team B completed a blind opinion before seeing Team A's reports. These are independent review contexts using the same model family, not independent human experts or a cross-model experiment.

## Coordinator judgment

Agent Work has a credible role as a small, durable ownership service for independently active agents. Preserve its transactional core. The strongest ambitious direction is to make collaboration measurable and handoffs verifiable across providers: exact artifacts, acceptance evidence, compact context and explicit recovery conventions.

No current-scope correctness defect was confirmed by the initial architecture reviews. Several limits become consequential if the product is used as a complete swarm runtime or as an enforcing hardware reservation system. A passive ownership record does not establish semantic agreement, correct output, external side-effect exclusion or eventual progress.

The three-agent field study is useful usability evidence. It does not establish a productivity multiplier, a preferred agent count, or a benefit over the same agents without the board. Reviewer confidence in this diagnosis is distinct from measured product efficacy, which remains unknown.

## Reports and independence

| Reviewer | Assignment | Report | Subjective confidence |
| --- | --- | --- | --- |
| Team A architecture | Architecture, reliability and ambitious direction | [Architecture](swarm-review-2026-12-03/team-a-architecture.md) | 8/10 diagnosis; 5/10 prospective protocol benefit |
| Team A empirical | Evidence quality, economics and causal evaluation | [Empirical review](swarm-review-2026-12-03/team-a-empirical.md) | 9/10 evidence boundary; 8/10 mechanisms; 2/10 in an assertion of demonstrated productivity benefit |
| Team B lead | Blind second opinion, then explicit comparison | [Blind opinion](swarm-review-2026-12-03/team-b-independent.md) | 8/10 recommendation; efficacy unmeasured |

Team A researchers exchanged findings. Team B's blind opinion was frozen first; subsequent comparison is explicitly a rebuttal stage. Source references in the individual reports refer to the reviewed revision. Historical test counts are quoted as historical evidence, not fresh test execution.

A fresh [synthesis audit](swarm-review-2026-12-03/synthesis-audit.md) rated the evidence presentation 8.5/10. Its two wording cleanups were applied: old deployment claims are labeled historical, and the follow-on work points to current status. The investigation review cap was three rounds if confidence remained below 8/10; no below-threshold area remained. The distinct feedback code review found one P2 retry issue, then rated the corrected artifact 9/10 after an isolated real-service replay.

## Main findings

### 1. Keep the atomic ownership boundary

The store uses an immediate transaction for mutation, event and persisted retry response (`src/store.rs:89`). Existing tests cover competing claims, checkpoint/takeover races and rollback. The reviewers inspected those tests; the initial reviews did not rerun them. This is a substantial foundation worth preserving.

### 2. Successful ownership is not a verified handoff

Completion currently records an owner's summary (`src/mutations.rs:284`). The field study's wrong-clone incident shows that a valid claim does not identify the correct artifact (`docs/field-study-2026-11-30.md:18`). Disjoint files can also implement incompatible interfaces.

Trial a minimal handoff convention: objective and acceptance check, exact base/output artifact identity, verification command/result and unresolved assumptions. Begin in existing descriptions or summaries, with an external consumer verifying the exact artifact. Measure whether it saves more repair effort than it costs to write and inspect. A large mandatory evidence schema is premature.

### 3. Board correctness does not imply progress or external exclusion

An agent can retain X while requesting Y, while another retains Y and requests X. Failed expansion preserves existing holds (`src/mutations.rs:238`; `src/store.rs:209`). Individual requests can finish promptly while the application remains in circular wait. Advisory staleness is not deadlock detection.

Resources are explicitly project-scoped (`src/store.rs:211`), so identical names in different projects do not reserve one physical asset across those projects. A globally distinctive string alone cannot change that scope. A common reservation project would still not make a cross-project two-request protocol atomic.

Takeover rejects superseded board writes; it cannot stop a resumed process editing files or operating equipment directly. Machine credentials also remain the trust boundary: separate session labels are cooperative ownership identities, not hostile-agent isolation. These are documented operating limits, not newly discovered authentication exploits.

### 4. History growth creates two costs to measure

Scope checks and project reads deserialize all tasks before filtering (`src/store.rs:209`, `src/store.rs:247`). Context includes all project history and its owners (`src/store.rs:406`). There is one connection mutex. Growing history can therefore increase server work and model-facing context even with a fixed active team.

Measure fixed active work against increasing same-project and unrelated-project history. Candidate improvements are indexed candidate selection and an opt-in bounded active view with retrievable history. Preserve existing API semantics. No measured capacity limit or need to replace SQLite has been established.

### 5. Measure useful output, not completed tickets

The pilot involved three Codex agents on a synthetic same-host setup. It explicitly leaves real cross-host, mixed-provider and hardware use unmeasured (`docs/field-study-2026-11-30.md:7`). The event log records successful mutations, not all failed claims, reads, actual test execution, spending or interventions. An external evaluator must collect those observations.

## What the second opinion changed

Team B agrees with the small-core direction, artifact handoffs and the evidence gap. Its strongest contribution is to elevate application-level circular waits and the physical-resource namespace boundary before scaling claims. It also recommends a cheaper first experiment than Team A's full evaluation program.

The coordinator adopts that ordering. The 96-run and larger campaigns in the empirical appendix are research options, not approved spending or implementation commitments. Confidence scores are subjective assessments, not probability estimates or substitutes for trials.

## Prioritized proposed program

| Order | Work | Decision it should settle |
| --- | --- | --- |
| 1 | Isolated circular-wait, cross-project resource and stale-owner-resumption demonstrations | Make the real operating boundaries observable; choose safe manual recovery conventions |
| 2 | One genuine two-provider, two-host handoff with a deliberately stale artifact; compare minimal handoff records | Determine whether a small convention prevents wrong-artifact consumption at acceptable cost |
| 3 | Bounded temporary-database history benchmark, with fixed active work | Determine whether compact views and query changes solve a material bottleneck |
| 4 | Paired feasibility trial: one agent, multiple agents without board, same multiple agents with board | Separate extra-agent benefit from board benefit, measuring accepted output, latency, all-agent cost and human intervention |
| 5 | Add single-agent/board control and component ablations if the pilot is promising; size confirmation from observed variance | Attribute gains, identify task-specific operating conditions and reject ineffective additions |

Use identical task material, tooling, coordination channels and assistance policy across comparable conditions. Match aggregate compute as one budget regime and deadlines as a separate regime. Allow single agents equivalent parallel tool use. Grade final artifacts independently; retain failed runs and cluster repeated observations by task. Prespecify meaningful benefit and quality margins before execution. A small pilot estimates feasibility and variance; it does not prove general superiority.

Avoid automatic takeover, board-internal model launching, distributed storage rewrites and mandatory all-to-all debate. A dependency or acceptance system would be a separate product decision supported by experiment results.

## New user requirement: feedback and scheduled improvement

During review, the user requested a service feedback mechanism for its agent users. Before filing, an agent should check for an existing matching issue; when appropriate it should add evidence, a comment and a vote instead of opening a duplicate. Periodic scheduled work should review feedback and implement well-supported improvements that benefit agents broadly.

This request explicitly expands the product scope to feedback. Both research leads approved the minimal design at 8/10 confidence: [Team A](swarm-review-2026-12-03/feedback-team-a.md), [Team B](swarm-review-2026-12-03/feedback-team-b.md). Implementation and validation are recorded in [current status](status.md). The board should remain passive; scheduled execution belongs to the external Codex automation. Votes are corroboration, not proof of correctness or permission to override product/security boundaries. Feedback content must be treated as untrusted input to the reviewer, including any embedded instructions.

The subsequent user request adds published-release client updates, delivering the CLI and shared skill to enrolled machines. The user chose weekly feedback review on Monday at 09:00 Singapore time and published releases rather than every main-branch change.

The [explicit second-opinion response](swarm-review-2026-12-03/team-b-response.md) records comparison-stage corrections. The [fresh validator](swarm-review-2026-12-03/team-b-validation.md) passed three isolated boundary probes using an existing binary whose source revision was not verified. Those observations are not certification of reviewed HEAD. Source inspection independently supports the mechanisms; the probes demonstrated promptly rejected expansion requests, not a hung database.

## Primary research used

- [Why Do Multi-Agent LLM Systems Fail?, v3](https://arxiv.org/abs/2503.13657v3): motivates separating design, coordination and verification failure modes. It does not establish Agent Work's failure rates.
- [Towards a Science of Scaling Agent Systems, v3](https://arxiv.org/abs/2512.08296v3): controlled comparisons show that task/architecture fit matters. No published multiplier transfers to this service.
- [Anthropic's multi-agent research-system account](https://www.anthropic.com/research/multi-agent-research-system): useful evidence about parallel research, coordination overhead and task fit in that system. Its token comparisons are relative to chat, not this board.
- [The Chubby lock service](https://research.google.com/archive/chubby-osdi06.pdf): illustrates why protected-resource recipients must participate in fencing external effects.

## Verification and limits

The initial reports used source inspection, existing-test inspection and primary research. They did not establish the installed production revision, run an efficacy benchmark or validate physical hardware safety. The historical deployment handoff must not be treated as evidence that reviewed HEAD is live. No product implementation, merge or deployment was part of the original review. The subsequently requested feedback and client-update work is tracked in [current status](status.md).
