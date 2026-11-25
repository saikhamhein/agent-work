# Shared agent workflow

The maintained instructions are the [Agent Work skill](../skill/agent-work/SKILL.md). Install the same skill for each supported agent tool, or have the agent read that file directly. The skill calls the CLI; the CLI talks to the service.

For registered projects, add a short project instruction: “Before work, after context replacement, and before resuming edits, use the agent-work skill to check the board and claim this chat's work.” Skill discovery alone does not guarantee that an agent performs a check on every task. Each active chat needs its own operator-provisioned session config. New credentials require updating the service configuration and a validated restart in this version.
