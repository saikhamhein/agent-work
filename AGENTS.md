# Agent Work

Read `docs/requirements.md`, `docs/api-contract.md`, and `docs/architecture.md` before changing behavior. The API contract is the shared backend/client/test boundary; coordinate changes to it before implementing a different shape.

This is a separate Git repository. Never edit the parent checkout's `.git`, agent-memory service/configuration, or existing credentials. No deployment or publication is authorized by local implementation work.

At task start and after context replacement run `agent-memory-client recall --project "$PWD" --query "agent-work task keywords"`. Keep transient progress and verification in `docs/journal.md`. Inspect the working tree; other sessions share it. Stage only owned files and make coherent commits. Do not create agents or other chats unless the human user authorizes them.

Backend owns `src/`; CLI owns `client/`; QA owns `tests/`; architect owns `docs/`. Bootstrap scaffold ownership transfers to backend after its first commit. Use temporary databases for tests. Never print bearer tokens or reuse agent-memory credentials.

Run `cargo fmt --check`, `cargo test`, and relevant Python client tests before reporting completion. Distinguish implementation, verified behavior, and deployment/pilot work still outstanding. No model launching, automatic Git operations, or local fallback queue.
