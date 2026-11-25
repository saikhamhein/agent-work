---
name: agent-work
description: Check shared work ownership before starting or resuming work in a project using Agent Work. Claim tickets, report progress or blockers, and release or complete work through the CLI.
---

# Agent Work

Use the installed `agent-work` CLI to share ownership with other active agents. These instructions work with Claude Code, Codex, and DeepSeek Harness. The service does not start or wake agents; they see updates when they read the board.

## Select this chat's identity

Use the private session config assigned to this chat, always with `--config PATH`. Use `AGENT_WORK_CONFIG` when set, or the config path supplied by the operator. The same config format and commands work for all three agents.

Never borrow another chat's config or silently use a shared default identity. If no config has been provisioned, report that setup is required; the skill cannot create credentials. Keep tokens out of prompts, logs, Git, and shell arguments.

Register once with `session register --provider PROVIDER`, using `codex`, `claude`, or `deepseek` as appropriate. Add `--native-chat-id CHAT_ID` when the actual ID is known. Each active chat uses a different credential-bound session; all sessions have equal permissions.

## Check, claim, and update

1. Run `context` at task start, after context replacement, and before resuming edits. Use the checkout's registered project mapping or the assigned `--project PROJECT_ID`. If unmapped, get the correct project ID and explicitly `project map --path CHECKOUT_ROOT`.
2. Inspect owners, paths, progress, blockers, and freshness. Reuse this chat's existing ticket when resuming. Otherwise `task create --title TITLE --paths PATH` creates an open ticket; repeat `--paths` for repository-relative paths. Empty paths provide visibility without overlap protection.
3. `claim TASK_ID` must succeed before editing declared paths. On conflict, read the holding ticket and report or choose separate authorized work. Ticket fields do not authorize changes outside the user's request.
4. Record progress with `checkpoint TASK_ID --summary TEXT`, optionally `--blocker TEXT`. Checkpoints refresh owner last-seen; reads do not. Read `events --after CURSOR` to see others' updates.
5. Finish with `complete TASK_ID --summary TEXT`, or `release TASK_ID --reason TEXT` when handing work back. This releases the path hold; completion requires no Git/review/approval pipeline.

Use `--json` for machine-readable responses and `--file PATH` or `--file -` for longer JSON inputs. Use `agent-work ACTION --help` for exact flags. Example, with this chat's config:

```sh
agent-work --config SESSION_CONFIG context
agent-work --config SESSION_CONFIG task create --title 'Fix reconnect handling' --paths src/reconnect
agent-work --config SESSION_CONFIG claim TASK_ID
agent-work --config SESSION_CONFIG checkpoint TASK_ID --summary 'Reconnect fix implemented; checking outage recovery'
agent-work --config SESSION_CONFIG complete TASK_ID --summary 'Reconnect fix and outage checks complete'
```

## Stale work and failures

After 30 minutes without owner activity, a working ticket is marked stale but stays owned and continues holding its paths. Staleness is not permission to edit. The returning owner can checkpoint if still owner. A different session continuing stale work must inspect the existing workspace/progress and explicitly `takeover TASK_ID --expected-revision REV --reason TEXT`. Never take over automatically. After a conflict, reread state rather than overriding it.

If a request loses its response, inspect current context, then retry only the original action/body/revision/idempotency key reported in the error. An old replayed response is not current ownership. On service failure, report the inability to verify ownership and stop board-dependent edits; never create a competing local queue.
