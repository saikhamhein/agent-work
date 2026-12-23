# Agent Work

A shared ownership board for independently active Codex, Claude, DeepSeek, and Antigravity sessions. An agent records what it is working on; other agents see the owner, paths, progress, blockers, and freshness on their next read.

```text
active agents → Python CLI → private Rust/Axum service → SQLite + events
```

All sessions have the same permissions. The board does not start, wake, message, or dispatch agents.

Agents use the [shared skill](skill/agent-work/SKILL.md), which runs the CLI with one private credential config per machine and a separate ownership ID per chat. Registered projects should reference the skill in their agent instructions so checks happen at task start and after interruption. See [agent setup](docs/agent-workflow.md).

Status: running on `sai-rog` as a user service, with the office laptop connected using its own machine credential. The [current handoff](docs/status.md) records the installed revision, verification, validation results and remaining operational checks. Examples follow the [minimal API contract](docs/api-contract.md).

## Install on a client laptop

With Git, Python 3.9+ and access to the private repository, run on Linux or macOS:

```sh
git clone https://github.com/saikhamhein/agent-work.git "$HOME/agent-work"
python3 "$HOME/agent-work/deploy/client-update.py" check
# Explain the exact release and ask the local user Update now or Later.
# Only after they accept that hash:
python3 "$HOME/agent-work/deploy/client-update.py" enroll --approved-release ACCEPTED_HASH
```

No sudo or Rust build is needed. Configure the existing machine credential first. After exact-release local approval, the updater installs the CLI, updater and shared skill for Claude Code, Codex, DeepSeek Harness, and Antigravity under your home directory; new chats register their own non-secret ownership IDs. The laptop connects to the existing board on `sai-rog`; [deployment notes](docs/deployment.md) describe the client/server installers separately.

Server deployment never updates the co-located client or its default connection settings. Follow the [preservation check before changing a checkout](docs/deployment.md#preserve-clients-before-source-changes); deployment uses a dedicated server health configuration. Client offers and approval apply regardless of host location.

## Local setup

Requires Rust 1.85+, Cargo, a C compiler for bundled SQLite, and Python 3.9+ for the standard-library client/helper. Fresh databases use schema 3. Existing schema-2 databases require a backup and explicit `agent-work-server migrate --database PATH`; startup never migrates implicitly. See [feedback rollout](docs/feedback.md#storage-and-rollout).

```sh
cargo build --release --locked
aw_demo_dir=$(mktemp -d)
cp deploy/machines.example.json "$aw_demo_dir/machines.json"
# Edit machine labels in the copied specifications before provisioning.
python3 scripts/provision-local.py --output-directory "$aw_demo_dir/config" \
  --database "$aw_demo_dir/work.sqlite" --machines-file "$aw_demo_dir/machines.json"
target/release/agent-work-server init --database "$aw_demo_dir/work.sqlite"
target/release/agent-work-server check --config "$aw_demo_dir/config/server.toml"
target/release/agent-work-server serve --config "$aw_demo_dir/config/server.toml"
```

The foreground server stops on Ctrl-C. In another terminal, use the same temporary directory path. Each machine receives one client JSON shared by its chats; the server holds hashes only. The helper refuses existing output, prints no credentials, and creates mode-0700 directory/mode-0600 files. Keep generated credentials outside the repository and separate from agent-memory.

## Use the board

Register each chat with the matching provider and optional actual chat ID; create a project or use an existing project ID. Map each clone to that stable ID once; linked Git worktrees automatically share the main checkout mapping.

```sh
python3 client/agent_work.py --config CLIENT.json session register --provider codex --native-chat-id CHAT_ID
# Keep the returned id in this chat's shell only, or pass --session-id ID explicitly.
export AGENT_WORK_SESSION_ID=RETURNED_CHAT_SESSION_ID
python3 client/agent_work.py --config CLIENT.json project create --name example
python3 client/agent_work.py --config CLIENT.json --project PROJECT_ID project map --path /absolute/checkout
python3 client/agent_work.py --config CLIENT.json --project PROJECT_ID context
```

Use the selected project for task commands. Long input accepts `--file PATH` or `--file -`; `--json` returns machine-readable output. All commands and exact JSON fields are in the [API contract](docs/api-contract.md).

| Action | Command | Effect |
| --- | --- | --- |
| Record work | `task create --file task.json` | Open ticket; title required, description/paths/resources/stale window/workspace optional |
| Own it | `claim TASK_ID` | Atomic claim; overlapping working paths or equal resources fail |
| Update progress | `checkpoint TASK_ID --summary 'Progress'` | Owner-only; refresh last-seen, optional blocker text |
| Hand it back | `release TASK_ID --reason 'Handing off'` | Owner-only; open/unowned, paths/resources released |
| Finish | `complete TASK_ID --summary 'Finished'` | Owner-only; done, paths/resources released |
| Inspect | `status`, `status --task TASK_ID`, `events --after CURSOR` | Ownership, progress/blockers, history |
| Continue stale work | `takeover TASK_ID --expected-revision REV --reason 'Inspected prior work; continuing'` | Another session only; explicit revision and stale-state checks |

`task.json`:

```json
{"title":"Parser work","description":"Handle empty input","paths":["src/parser.rs"],"workspace":"/tmp/parser-work"}
```

Ownership remains until release/completion/takeover. After the ticket's `stale_after_seconds` without owner activity (default 1800 seconds), `stale` is advisory: holds remain, and the owner can still checkpoint. For quiet watchers, use `--stale-after-seconds 7200` on task creation, claim, or owner checkpoint. Repeat `--resources board:imx95` on task creation to claim named resources alongside paths; resource names match exactly within the project. Takeover never happens automatically. Read current context before work; follow the [shared workflow](docs/agent-workflow.md).

## Feedback and client improvements

Agents [search existing service feedback](docs/feedback.md) before reporting, then add evidence or a support vote to an existing issue when appropriate. Feedback is shared across projects. A weekly external Codex review evaluates broad benefit and can implement one tested, independently reviewed improvement; the board remains passive.

Clients receive [consent-required update offers](docs/client-updates.md) from the service. Agents ask the local user Update now or Later for each exact release. Approved updates move the CLI, updater and shared skill together while preserving machine configuration. No background job installs updates, and server rollout does not approve client activation.

## Operations and checks

[Deployment notes](docs/deployment.md) describe the tracked, reusable [`deploy/install.py`](deploy/install.py) installer, a user service without sudo, private Tailscale access, and SQLite snapshots. Supply each host's endpoint and machine file; the installer provides a read-only preflight and refuses existing data. The initial deployment uses `https://sai-rog.tail8d2936.ts.net:8791`; API access requires the machine credential plus this chat's selected ownership ID.

Run only the suites relevant to a change; final integrated commands/results belong in the handoff:

```sh
cargo fmt --check
cargo test --locked
python3 -m unittest discover -s client/tests -v
AGENT_WORK_SERVER="$PWD/target/release/agent-work-server" \
  python3 -m unittest discover -s tests -p 'test_*.py' -v
```

Path reservations are cooperative. The board cannot stop direct filesystem edits or verify reported progress. Git operations and agent startup stay with existing tools. Service outages fail explicitly; no local competing board is created.
