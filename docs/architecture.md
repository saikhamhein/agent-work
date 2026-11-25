# Architecture and decisions

Status: 2026-11-25. Backend, CLI, and independent acceptance tests are integrated locally. Exact results and resolved review history are in `verification.md`; production deployment and the active three-provider pilot remain outstanding.

The primary user scenario is shared work visibility: an agent records what it is working on so other agents can check ownership before starting overlapping work. Updates are retrieved by active agents through the CLI. A ticket does not wake a chat, push a message, or dispatch an agent. See the [user clarification](../journal/2026-11-25-coordinator-ticket-intent.md).

```text
Codex / Claude / DeepSeek active sessions
       | Python standard-library CLI + unique bearer credential per session
       v
private HTTP -> loopback Axum service -> one authoritative SQLite database
                                      -> transactional append-only events
```

Agent-memory's read-only reference supplies the Rust/Axum/SQLite/config pattern. Agent-work has its own repository, database, credentials, service, and lifecycle. No shared database or migration of agent-memory state. The existing reference graph identifies Config/Token, Store, and router boundaries; source files were checked directly because the graph predates current implementation.

The service serializes mutations in SQLite immediate transactions. Revisions prevent lost updates; actor-scoped persisted idempotency responses make retries safe across restarts. Time is server-owned UTC. A transaction evaluates expiry before granting authority. Expiry retains reservations and integration slot until explicit coordinator recovery.

Credentials bind one immutable session ID, rather than accepting caller-supplied ownership. Coordinator capability plus project coordinator identity is required for privileged project actions. Registration records provider/machine/chat metadata without allowing identity substitution. Provisioning unique credentials is an operator step; v1 does not create or return bearer tokens over the API.

Task stage, blockers, and recovery state are distinct. Review decisions bind a submitted commit and a different session. Integration is one slot per project, records external authorization and validation evidence, and does not execute Git. Scope subdivision is a coordinator attestation within a frozen approved plan; semantic scope inclusion cannot be proved from prose by this service.

Reservations use lexical repository-relative component normalization and project identity, not machine paths. The CLI maps canonical local checkout roots to stable project IDs. Named resources are global across projects. Reservations are cooperative; the service cannot prevent direct filesystem edits, prove Git/worktree isolation, authenticate a quoted user message, or independently verify reported tests/merge evidence.

The initial operational target is a separate systemd service beside authoritative agent-memory, loopback-bound and privately exposed through Tailscale. Deployment configuration, operator credentials, remote publication, active multi-provider pilot, and first deployment approval remain separate work. No model runner, dispatcher, dashboard, MCP adapter, or Jira integration is in v1.

Implementation boundary: public Rust entrypoints and wire behavior are in `api-contract.md`. Backend owns `src/`; CLI owns `client/`; QA owns `tests/`; architect owns documentation, deployment templates, and provisioning helpers. Contract drift must be resolved explicitly and documented before acceptance.
