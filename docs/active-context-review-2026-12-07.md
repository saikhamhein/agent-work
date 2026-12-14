# Independent active-context review — 2026-12-07

Outcome: no blocking findings. Confidence 9/10 for the reviewed candidate against base `5982798dba34f3fadadb33bb74576e89fd8af436`. Final candidate commit: `e449c58b63ef8fc0376adeb76802bb5db5e62276`; its reviewed source hashes were rechecked unchanged. This reviewer authored none of the patch and changed no repository files, installed clients, configuration or deployment state.

## Correctness and compatibility

The active view returns every open/working task, including stale holders; it does not page or truncate claims. Sessions are reduced to the actor and selected owners, while the event cursor retains all project events. Ordinary context/status and explicit view=all keep their existing shapes. Invalid view values return an error. The SQL project/status predicates run before task-body loading, preserve creation/ID ordering, exclude the current task during conflict checks and remain inside the existing transactional ownership and retry boundary. The project ID column is populated by creation and is not mutable through task updates.

The CLI requires the active marker, labels the omitted terminal history and rejects conflicting status selections. Tests against the actual released v0.3.1 baseline binary confirmed that both context/status --active fail with upgrade_required when an old server ignores the query, while default commands remain usable. The previous CLI source from base 5982798 also read full context successfully against the candidate server.

The new preservation allowlist entry exactly matches reviewed standalone CLI SHA-256 `b0d5a5b75e9681db18919ba59c9c521529a53f952304d24441ed38947a2e72bb`. The client diff adds parsing, GET selection and rendering only; no new imports or checkout dependency were introduced. Accepting these exact known bytes for preservation is not authority to install them. Unknown code remains rejected; future client propagation still needs a separately approved release and actual local-user acceptance.

## Independent checks

Four focused tests passed: CLI active-marker/selection compatibility, real-service history growth and atomic conflicts, standalone client preservation after checkout deletion, and legacy wrapper/companion preservation after checkout deletion.

Additional independent temporary-service probes passed: new client with the actual old server; old client with the new server; all-terminal projects yielding an empty active task list with only the current actor while retaining the full event cursor and readable events; and EXPLAIN QUERY PLAN confirming SEARCH through the existing tasks_project index. The probes used private temporary databases only. Baseline binary SHA-256 was `5763de9ce0bb1cc04cd8a4718c76f4859451e667939d62e141fe7338b857dc77`.

I inspected the supplied synthetic benchmark and its measurement limits but did not repeat its timing run or the full suite. Full-suite and benchmark figures in the handoff are the author's evidence, not independent measurements.

## Limits

Response size is bounded by active work, not a fixed byte/task cap. SQLite still evaluates status JSON within the selected project's history, so latency is not constant and an index-only active-state lookup is not claimed. The benchmark is a single-host, warmed, synthetic HTTP experiment; no production latency or productivity conclusion follows. This review does not establish publication, deployment, remote adoption or actual user prompting. Historical source hashes below cover the exact reviewed artifact; later changes require checking the affected review conclusions.

## Reviewed SHA-256

- `src/store.rs`: `70b70655362545bc0b5fb5410d0cb92841704a07d65100d20764e8b5fb04b40b`
- `src/tests.rs`: `ae2c57946cd7035fc2e32d50a08f32b245fa1036d1f0885dc49ad62a447f5b5a`
- `client/agent_work.py`: `b0d5a5b75e9681db18919ba59c9c521529a53f952304d24441ed38947a2e72bb`
- `client/tests/test_client.py`: `62e6ccf176f3ee6633d4d0185804127d7e071f1e733c111e1fc910352f61d2f0`
- `deploy/client-preservation.py`: `1371decfb8d82fd63ed635ed38fba5aac5b05a38518726ff20889acddf26fed3`
- `tests/test_active_context.py`: `4d0274625dffc39f90aa802947a8bd81c5bb50cdba388e874bceb571e7828700`
- `tests/benchmark_active_context.py`: `2f62b2721f9b4411601ac830a9add08a8e82aa71645a2897e6b63d3894accba3`
- `docs/api-contract.md`: `b8a30b41d953b9f070180a859adedea501533d564ee84799b6b7e7377a4b5932`
- `docs/agent-workflow.md`: `3bcca5f693c685ad5526e3ceffca2f5c3a7a78353df9ea0c5bcaf24fea4c1f4d`
- `tests/README.md`: `78933fbdce966786e6b4614e121102378d173911e5fb93b0b5629517b1d09ab3`
