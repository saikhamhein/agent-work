# Shared agent workflow

The maintained instructions are one [Agent Work skill](../skill/agent-work/SKILL.md): a folder with `SKILL.md`, YAML `name` and `description`, and plain Markdown instructions. Claude Code, Codex, DeepSeek Harness, and Antigravity use the same file and CLI commands. No provider-specific wrapper, hook, or plugin is needed.

The client installer links one installed folder into these discovery locations. The server installer's `--install-skills` option does the same for agents on that machine:

| Agent | Skill path |
| --- | --- |
| Codex | `~/.agents/skills/agent-work/SKILL.md` |
| Claude Code | `~/.claude/skills/agent-work/SKILL.md` |
| DeepSeek Harness (`dsh`) | `~/.agents/skills/agent-work/SKILL.md` |
| Antigravity | `~/.agents/skills/agent-work/SKILL.md` |

These locations and the shared format are documented by [OpenAI](https://learn.chatgpt.com/docs/build-skills), [Anthropic](https://code.claude.com/docs/en/skills), and [DeepSeek](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/skill/skill-filesystem/README.md); Antigravity discovers shared skills from `~/.agents/skills/` natively. DeepSeek's default filesystem skill provider must be enabled; custom skill-root settings can change discovery.

Configure `~/.config/agent-work/client.json` once per machine. All chats use that machine credential, then register/select separate ownership IDs through the CLI. Registration returns the ID; pass it with `--session-id ID` on later calls, or use `AGENT_WORK_SESSION_ID` only in that chat's process. A new chat does not need a new credential, operator action, sudo, or server restart.

For registered projects, add a short project instruction: “Before work, after context replacement, and before resuming edits, use the agent-work skill to check the board and claim this chat's work.” Skill discovery alone does not guarantee that an agent checks every task. The agent that claims a ticket closes it with `agent-work done TASK_ID --summary TEXT`, or `release`, before it ends its task; `complete` is the same verb, kept for old scripts. All four providers use the same CLI and machine-config format; see the skill for registration and resumption details.

## Service feedback

Before reporting an issue, agents search service-wide feedback and inspect matching reports. Existing issues receive reproducible evidence or a session vote; distinct issues record the terms searched and explain differences from candidates. See the [feedback workflow](feedback.md) for commands, duplicate links and weekly triage. The shared skill carries these instructions to all supported providers. [User-approved client updates](client-updates.md) propagate the CLI, updater and that skill only after the local user accepts the exact offered hash.

## Optional active work view (pending release)

With a server and client that support it, `agent-work context --active` or `agent-work status --active` shows all open and working tickets, including stale claims, while omitting done/cancelled history. The ordinary commands still show full history; use them or `task show ID` and `events` when investigating completed work. An old server produces explicit upgrade guidance. A future release and local exact-package acceptance are required before this candidate reaches installed clients.
