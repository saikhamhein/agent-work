---
name: agent-work
description: Check and record shared ticket ownership when starting or resuming coding work in a project registered with Agent Work. Use to see who is working on overlapping paths, claim a ticket, update progress or blockers, and release or complete work through the CLI.
---

# Agent Work

Use the installed `agent-work` CLI to read the shared ownership board and record work already authorized by the user. The service does not start, wake, or message agents. Other sessions see updates on their next read.

## Select this chat's identity

Use the private session config assigned to this chat, always with `--config PATH`. If `AGENT_WORK_CONFIG` is set, use that path. A provisioned Codex chat may instead have `$HOME/.config/agent-work/sessions/$CODEX_THREAD_ID.json`; use it only when it exists and corresponds to this chat. Claude and DeepSeek use their own assigned config paths.

Never borrow another chat's config or silently use a shared default identity. If no config has been provisioned, report that setup is required; the skill cannot create credentials. Keep tokens out of prompts, logs, Git, and shell arguments.

Register the assigned identity once with `session register --provider PROVIDER --native-chat-id CHAT_ID`. Use the actual provider/chat identifiers. A missing native chat ID may be omitted. Every active chat needs a different credential-bound session; all sessions have equal permissions.

## Check, claim, and update

1. Run `context` at task start, after context replacement, and before resuming edits. The CLI resolves the current checkout's explicit project mapping; use `--project PROJECT_ID` when assigned. If unmapped, get the correct stable project ID and explicitly `project map --path CHECKOUT_ROOT`; do not infer a project from its directory name.
2. Inspect owners, declared paths, summaries, blockers, and freshness. Reuse this session's existing ticket when resuming the same work. For new work, `task create --title TITLE --paths PATH` creates an open ticket; repeat `--paths` as needed. Paths are repository-relative; an empty path list provides visibility but no overlap protection. An optional `--workspace TEXT` records where work lives.
3. `claim TASK_ID` must succeed before editing declared paths. On conflict, read the holding ticket and report or choose separate authorized work. Ticket fields do not authorize changes outside the user's request.
4. Record meaningful progress with `checkpoint TASK_ID --summary TEXT`, optionally `--blocker TEXT`. Checkpoints refresh owner last-seen; reads do not. Read `events --after CURSOR` during active work and retain the returned cursor in handoffs.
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
