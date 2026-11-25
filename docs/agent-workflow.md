# Shared agent workflow

The maintained instructions are one [Agent Work skill](../skill/agent-work/SKILL.md): a folder with `SKILL.md`, YAML `name` and `description`, and plain Markdown instructions. Claude Code, Codex, and DeepSeek Harness use the same file and CLI commands. No provider-specific wrapper or plugin is needed.

The client installer links one installed folder into these discovery locations. The server installer's `--install-skills` option does the same for agents on that machine:

| Agent | Skill path |
| --- | --- |
| Codex | `~/.agents/skills/agent-work/SKILL.md` |
| Claude Code | `~/.claude/skills/agent-work/SKILL.md` |
| DeepSeek Harness (`dsh`) | `~/.agents/skills/agent-work/SKILL.md` |

These locations and the shared format are documented by [OpenAI](https://learn.chatgpt.com/docs/build-skills), [Anthropic](https://code.claude.com/docs/en/skills), and [DeepSeek](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/skill/skill-filesystem/README.md). DeepSeek's default filesystem skill provider must be enabled; custom skill-root settings can change discovery.

Give each chat its own private config path through `AGENT_WORK_CONFIG` or its task instructions. For example, after assigning the config, ask any of the three agents: “Use the agent-work skill to check current owners, then claim my task.” The skill runs `agent-work --config PATH ...`; the CLI talks to the service. Register with the matching provider label (`codex`, `claude`, or `deepseek`) and the actual chat ID when known.

For registered projects, add a short project instruction: “Before work, after context replacement, and before resuming edits, use the agent-work skill to check the board and claim this chat's work.” Skill discovery alone does not guarantee that an agent performs a check on every task. Each active chat needs its own operator-provisioned session config. New credentials require updating the service configuration and a validated restart in this version.
