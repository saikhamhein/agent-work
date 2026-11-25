# Agent Work

Read `docs/requirements.md` and `docs/api-contract.md` before changing behavior. The product is a passive shared ownership board: all sessions are equal. Keep current work/evidence in `docs/status.md` and scope decisions in `journal/`; Git history preserves superseded designs.

At task start and after context replacement run `agent-memory-client recall --project "$PWD" --query "agent-work task keywords"`. Inspect the working tree and stage only owned changes; other sessions share it. Do not create agents/chats or message other chats without the human's authorization.

Backend owns `src/` and Cargo files; CLI owns `client/`; QA owns `tests/`; documentation owns README, AGENTS, docs, deploy templates, provisioning helpers, and journal. Agree API shape changes before implementation. Do not modify the parent checkout's `.git`, agent-memory state/configuration, or existing credentials. Local work does not deploy or publish anything.

Owners run checks appropriate to their changes. Backend/QA use temporary databases; CLI uses temporary configs/services. Coordinate integrated test runs rather than repeating another owner's suite. Documentation changes require link/whitespace checks; helper changes require private temporary-output checks. Report exact tested revisions and limitations, never old product test totals as current evidence.

No model launching, agent wakeup, automatic Git actions, local queue, or automatic takeover. Never print bearer secrets or reuse agent-memory credentials. Shared agent usage instructions are in `docs/agent-workflow.md`; deployment notes are in `docs/deployment.md`.

Once this project is registered with the deployed board, use the `agent-work` skill before work, after context replacement, and before resuming edits. Select this chat's own provisioned config, read context, and successfully claim the relevant ticket before editing. Skill source: `skill/agent-work/SKILL.md`.
