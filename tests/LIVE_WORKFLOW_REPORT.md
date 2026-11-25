# Local real-executable workflow verification

QA base: `a31dc7ff4307afa1698037948f3095a9da7d64a9`, branch `qa-live`.
Date: 2026-11-25, Asia/Singapore. Runner: independent Codex QA chat on the local
Linux workspace host. Only `tests/**` changed.

This is a **local simulation**, not the required active Codex/Claude/DeepSeek pilot.
The tests use fresh credential-bound UUID sessions with provider metadata for
those three tools. They do not launch or communicate with models or other chats.

## Reproduce

From the repository root:

```sh
PYTHONWARNINGS=error::ResourceWarning python3 -m unittest discover -s tests -p 'test_live_workflow.py' -v
```

The reusable `LiveWorkflow` fixture builds `agent-work-server` once from the
checkout with `cargo build --quiet --bin agent-work-server`. It invokes the real
`client/agent-work` entrypoint in separate Python processes. Optional
`AGENT_WORK_SERVER` and `AGENT_WORK_CLI` select explicit executable paths; providing
the server override bypasses the build. It uses an ephemeral loopback port, a new
temporary SQLite database, separate temporary server/client configuration, fresh
random secrets, and private client homes. It runs the server's real `init`, `check`,
and `serve` commands. SIGTERM shutdown is checked and all temporary processes and
state are cleaned up. No user configuration, deployed service, or production
database is used.

## Scenarios and observed results

All three scenarios passed through real HTTP and CLI subprocesses:

1. **Work lifecycle and persistence.** Propose bounded tasks; exclude proposed work
   from ready; reject worker approval; approve with designated coordinator; map two
   actual Git clones to one project; start two disjoint claims concurrently; reject
   an overlapping reservation with the actual holding task/session; make real
   commits in the separate clones; checkpoint, hand off and record discussion;
   restart and verify exact status/events persistence; replay the original claim
   key/body/revision without altering later state; check readable status/context;
   reject the wrong submitted commit and author self-review; review each exact
   commit under a distinct credential-bound session; reject worker integration;
   acquire the project integration slot and reject the competing integration;
   merge each reviewed commit serially into the temporary integration repository;
   complete with the real resulting merge commit; verify both files, released
   holds, completion evidence, ordered event cursors, readable event discussion,
   and completion persistence after another restart.
2. **Interruption and recovery.** Hold a named hardware resource, record handoff,
   stop the real service and adjust only the stopped temporary database's lease
   timestamp. On restart, require recovery while preserving stage/handoff/hold;
   reject competing claim and expired renewal; reject worker recovery; transfer
   with coordinator inspection evidence; retain the resource hold; fence the old
   owner/lease; successfully renew using the new owner's lease. The clock adjustment
   uses the current `leases`/JSON `tasks` schema; it does not wait 30 minutes.
3. **Real outage and wrapper.** Verify a wrapped child's output and exit code 7;
   start a long-running child under the real lease-renewing wrapper; terminate the
   actual service; observe explicit `service_unavailable`, child SIGTERM handling
   and no child completion; fail direct context/renew requests explicitly; verify
   client homes/configuration are unchanged and contain no queued state; restart
   and retain working ownership/lease identity.

The first run passed but exposed a test-harness SQLite connection ResourceWarning.
The fixture now closes that connection explicitly. The warning-strict rerun passed
all 3 scenarios. No backend or CLI defect was observed in these scenarios.

## Evidence boundary

Validated executables and environment:

- Python `3.14.7`, Git `2.56.0`, Cargo `1.99.0`.
- Server debug executable SHA256:
  `1f4221c753ca93710358029529a4dd6a10f7d7a1b38879d40b7d6f4e173158f2`.
- CLI launcher SHA256:
  `971a4c8c6e3d5fa2a84acdba9a03b77963e6fe4dc8f5a9e9157ed40021b868b1`.
- CLI module SHA256:
  `0279b32fb39f0f0c8c177c46ffd20daa3bfa5474e38e590416edb5df51d4f29f`.
- `cargo fmt --check` and `git diff --check`: passed.

The recorded approval, review and validation strings explicitly identify the local
simulation. Actual temporary Git commits/merges are checked by the harness, but
the service itself still records supplied evidence. These tests do not establish
live deployment, Tailscale access, multi-machine behavior, active model sessions,
or genuine human approval of a project change. Existing Rust and fake-service CLI
suites were not rerun: their product code is unchanged, and the coordinator is
independently verifying the integrated tree.
