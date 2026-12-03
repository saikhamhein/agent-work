# Team B — blind independent research review

Reviewed 2026-12-03 at verified Git HEAD `a3d80de050578fa59f2be5646226b0a97bf3796b`. This report was completed before viewing Team A findings. Read-only source/document/test inspection; no product tests, implementation, deployment, credential inspection, or performance benchmark. Board registration/checkpointing is review administration only. Findings below are analytic conclusions, not newly observed production failures.

## Judgment

Keep the passive ownership board as a small, provider-neutral coordination substrate. It has a clear useful job: make cooperative intentions durable and serialize overlapping declarations. It cannot itself establish that a heterogeneous swarm is useful, correct, efficient, or making progress. The ambitious opportunity is **a portable, observable handoff protocol around this substrate**, validated across actual providers and task structures. Adding an autonomous manager now would entangle product-market discovery with orchestration research and make attribution harder.

Confidence in that architectural recommendation: **8/10**, subjective expert judgment. Confidence that this product currently improves completed-work quality or economics: **unmeasured**, not an 8/10 efficacy score.

## Five strongest findings

### 1. Mutual exclusion is the correct small primitive, but artifact agreement is the missing unit of successful collaboration

**Classification:** high product risk if called a swarm solution; not a demonstrated contract defect. **Confidence: 9/10** on the distinction; **7/10** that artifact handoff is the next highest-value extension.

The transaction boundary is well chosen: checks, mutation, event and persisted retry result share one immediate SQLite transaction (`src/store.rs:89–128`). Concurrent-claim and stale-owner race tests explicitly assert one winner (`src/tests.rs:349–383`, `493–521`), though I did not rerun them. Paths and named resources answer who may work, not which version someone should consume. Completion accepts only a summary, without artifact/evidence validation (`docs/api-contract.md:118`, `src/mutations.rs:284–288`). Workspace is explicitly free text (`docs/api-contract.md:38`).

The field study's consequential success was QA finding and testing the **changed worktree**, after failing against the old clone (`docs/field-study-2026-11-30.md:18`, `26`). Disjoint paths can still implement incompatible interfaces; identical paths in isolated worktrees can be legitimate competing hypotheses. Therefore path exclusion cannot be a universal collaboration-quality metric. The existing board should remain explicit about this.

**Next experiment:** give two providers a change whose consumer depends on a producer artifact. Compare current free-text workspace handoff against a standardized summary containing base revision, artifact URI/commit, verification command/result and unresolved assumptions; keep board/server code identical. Intentionally provide an old clone. Measure wrong-artifact test rate, recovery time and independently verified end-to-end completion. Falsify the proposal if the structured handoff does not reduce wrong-artifact use or adds greater review cost than it saves.

**Ambitious possibility:** a provider-neutral handoff envelope usable by coding, lab and document agents, with an external validator. Start in skill/template conventions; schema and enforcement require evidence and a separate product decision. This is an inference, not a claim that a paper validates Agent Work.

Primary research grounding: [MAST](https://arxiv.org/abs/2503.13657v3) distinguishes system design, agent misalignment and verification failures across 1,600+ traces; ownership addresses only a subset. Do not transfer its framework-level failure rates to this product.

### 2. Atomic acquisitions do not guarantee progress, and resource namespaces do not match every physical resource

**Classification:** high operational boundary for scarce shared equipment; intentional semantics rather than a discovered bug. **Confidence: 10/10** on namespace behavior; **9/10** on allowed hold-and-wait; frequency unknown.

All-or-nothing acquisition prevents partial acquisition *within one request*. It does not prevent agent A holding resource X while asking to add Y, while B holds Y and asks to add X. Checkpoints can expand scope and a failed expansion retains all previous holds (`docs/api-contract.md:109`, `src/mutations.rs:238–247`). Both agents can continue checkpointing without progress. Staleness never releases their holds, and takeover requires stale state (`docs/api-contract.md:102–103`, `119–121`). A long-lived circular wait is therefore possible under permitted usage; no scheduler is promised. A single initial claim of every needed resource avoids this particular cycle, but real tasks discover requirements later.

Separately, resources conflict **only within a project**, not across the server (`src/store.rs:210–215`, `227–238`). The existing test affirmatively permits the same `board:imx95` in another project (`src/tests.rs:1051–1065`). If two firmware projects use one physical bench, identical declarations do not protect it. Changing the resource string to a globally unique name alone will not fix that project scoping.

**Next experiments:** on an isolated service, demonstrate both the X/Y expansion cycle and two-project same-bench dual claim. Then compare a documented release-and-reacquire/ordered acquisition convention against unassisted agents. Measure resolution without human intervention and total blocked minutes. For shared hardware, choose explicitly between one common reservation project/external reservation authority and changing resource scope. The former does not magically make cross-project path-plus-resource acquisition atomic.

**Do not build:** automatic timeout release to hide deadlocks. A paused process may resume after timeout; automatic takeover without protected-resource enforcement merely moves the race. [Chubby §2.4](https://www.usenix.org/legacy/event/osdi06/tech/full_papers/burrows/burrows_html/index.html) makes the relevant distinction: sequencers are checked by the resource recipient. Board revision checks protect board mutations, not physical hardware operations.

### 3. Heterogeneous provider support is compatible with this model; mutually distrustful agents are not

**Classification:** acceptable current trust choice; high security/product risk if broadened to contractors, marketplaces or hostile agents. **Confidence: 10/10** about current boundary, **6/10** about demand for a stronger one.

One bearer credential authenticates a machine; `X-Agent-Session` is a non-secret label. The code checks that the selected session belongs to that machine before mutation/replay (`src/store.rs:91–116`), then owner checks compare the supplied session ID (`src/mutations.rs:232–235`). This provides cooperative attribution, not isolation between two processes holding the same machine credential. A same-machine actor can select a peer's ID. Cross-machine identity selection is rejected; authenticated reads have no project privacy partition (`docs/api-contract.md:8`). A read-only observer is not a separate role.

Likewise, after takeover the old owner is fenced from updating the board but can still edit a file or issue a device command directly. That limitation is already clearly stated (`README.md:91`, `docs/requirements.md:29`); presenting it as an implementation exploit would be wrong.

**Next experiment:** sandbox-only conformance matrix: same-machine foreign-session selection, different-machine foreign-session selection, and direct external action after takeover. Expected outcomes are allowed / denied / outside board control. Ask actual prospective users which of those boundaries they require. Do not infer requirement from the word “swarm.”

**Do not build:** multi-tenant marketplace or safety-critical resource arbitration atop today's machine credential model. If those become a chosen use case, design per-principal capabilities, project visibility and resource-side authorization as a separate architecture. The Chubby comparison above grounds why a revision token alone cannot enforce external action safety.

### 4. The economic bottleneck may be repeated context and historical scanning before it is SQLite throughput

**Classification:** medium engineering scaling risk and high unvalidated economic question. **Confidence: 9/10** on growth behavior, **5/10** that it is material at the user's present scale.

Context returns every task for a project, including terminal history, and all their owner sessions (`src/store.rs:406–425`; contract `docs/api-contract.md:60–70`). `project_tasks` loads *all tasks server-wide* before filtering (`src/store.rs:247–264`), and conflict checks also deserialize all tasks (`src/store.rs:152–159`, `209–215`). Thus historical accumulation raises query work; repeated model-facing context grows with project history. There is a project index (`src/schema.sql:4`) that these scans do not exploit. There are event cursors already; this is not a reason to replace SQLite or create a distributed event platform.

The useful economic equation is saved duplicate/rework cost plus latency value, minus registration/claim/checkpoint/read/recovery and integration costs. Counting tickets or model tokens alone misses quality and human attention. A larger swarm can look busy while lowering useful throughput.

**Next experiment:** seed 10/100/1,000/10,000 historical tickets in a temporary database with a fixed active set. Measure context bytes/tokens, conflict/status latency, and an agent's accuracy finding the current holder. Compare existing full context against active-only plus bounded recent history, leaving full history retrievable. Prespecify a contextual budget and user-relevant latency target; no performance claim follows from asymptotics alone.

**Do not build:** microservices, sharding, a scheduler or semantic vector-memory layer before measuring this simpler accumulation effect. Prefer bounded views and index-aware queries if measurements justify changes.

Primary comparison: [Anthropic's research-system account](https://www.anthropic.com/research/multi-agent-research-system) reports approximately 15× chat token usage for its multi-agent setup and notes dependency-heavy coding is less parallelizable. That is a directional cost warning from a different system, not an Agent Work cost estimate. [Scaling Agent Systems, v3](https://arxiv.org/abs/2512.08296v3) studies 260 configurations and finds architecture/task fit matters; it does not establish a universal best swarm architecture.

### 5. The current evidence validates a cooperative scenario and specific fixes, not heterogeneous-swarm benefit

**Classification:** high evidence gap for expansion claims; no implication that the pilot was poorly conducted. **Confidence: 10/10** on evidence limit, **7/10** on the proposed next trial's decision value.

The field study used three Codex agents, two logical machines on one host, a synthetic rig, assigned work and a facilitator (`docs/field-study-2026-11-30.md:7–9`). It found valuable real bugs and a successful handoff. It lacks a baseline without the board, independent repeated task samples, actual cross-provider coordination, actual cross-host artifacts, economic measurements, and adversarial interruption stress. Reported 101 candidate tests concern implementation validation, not swarm efficacy (`docs/field-study-2026-11-30.md:34`). The 9/10 reviewer score concerned proposed fixes, not this product's general value (`:28`). `docs/status.md:23`, `42` also separates deployed revision and unverified provider/restore checks; do not treat source HEAD as installed state.

**Minimum useful decision experiment:** first validate the installed revision and identities; then run a randomized, paired feasibility study on 12 independent task bundles spanning (a) independent changes, (b) producer-consumer handoffs, (c) scarce resource use. For each, compare one agent, three agents without the board, and the same three-agent setup with the board, with standardized goals/tools and explicit budget limits. Include actual providers, two hosts and balanced crossover assignments. Use hidden acceptance checks and blind artifact review. Log human rescue minutes, all-model cost, wall-clock time, duplicate work, wrong-artifact use, protocol compliance, blocking and accepted-output quality.

The 12 bundles are a **feasibility floor**, not statistical proof. Prespecify a minimum useful improvement (for example, 20% less human coordination time at unchanged accepted-output quality and no higher total cost, unless latency has a priced value). Report paired uncertainty; do not expand based on ticket completion alone. If promising, estimate variance and power a larger trial. If neutral/negative, keep the board for contexts that benefit rather than forcing every task through it. Separate board benefit from benefit of simply having more agents.

Inject owner interruption and a lost-response retry in isolated runs, preserving exact idempotency data. Outcome requires a verified artifact and closed/released claims; a terminal status alone is insufficient.

## What I would prioritize

1. Preserve the small reliable ownership core and its explicit boundary statements.
2. Run the resource/hold-and-wait boundary probes and a real two-provider, two-host handoff before any architecture expansion.
3. Test a portable handoff template and bounded context as independently attributable changes.
4. Use the paired study to decide where the board pays for itself.
5. Consider external validators or resource authorities only if a measured use case requires them.

Do not add universal agent launching, auto-takeover, reputation scores, emergent task markets, semantic dependency graphs, or a large dashboard in the name of ambition. The ambitious research result would be discovering the conditions under which independent agents reliably create more accepted work per unit of human attention—and demonstrating those conditions across providers. That result is not yet established.

## Evidence integrity

All source line references above are relative to `/home/sai/Projects/agent-ticket/agent-work` at the stated hash. Read AGENTS.md, README, requirements, API contract, status, field study, store/mutation/auth/schema/model code and the relevant existing concurrency/resource tests. Browsed primary papers and the provider's own engineering account. External quantitative findings are attributed to their respective systems and are not performance predictions for Agent Work. No Team A report or coordinator synthesis was read.
