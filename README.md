# Agent Work

Agent Work gives active Codex, Claude, and DeepSeek sessions one approved work queue. A Rust/Axum service owns SQLite; a Python standard-library CLI reads and updates it.

Its primary use is to let agents see that someone is already working on a task. Each agent checks the shared board before starting work, records its claim and progress, and reads other agents' updates when it next checks. Tickets do not wake chats or deliver unsolicited messages; visibility depends on agents reading the board.

```text
active agent sessions → CLI → private HTTP service → SQLite + event history
                              one authority
```

| Question | CLI answer |
| --- | --- |
| What is approved and executable? | `plan list`, `ready` |
| Who owns work; what is blocked? | `context`, `status` |
| What needs review or recovery? | `context`, `status --stage review` |
| What supports completion? | `status --task ID`, `events --task ID` |

Status: the local implementation is built and independently reviewed at `56e4e8e`, with no remaining actionable findings. Latest per-suite results total 77 passing tests at the recorded revisions. [Verification](docs/verification.md) records exact revisions, evidence, and remaining gates; [coordinator state](docs/coordinator-state.md) records ownership. Production deployment, restore drill, and the active three-provider pilot remain pending.

## Build and local setup

Requirements: Rust 1.85+ with Cargo, a C compiler for bundled SQLite, and Python 3.9+ for the client. Provisioning helper requires Python 3.9+; the validation procedure uses Python 3.11+ `tomllib`.

```sh
cargo build --release --locked
cargo fmt --check
cargo test --locked
python3 -m unittest discover -s client/tests -v
AGENT_WORK_SERVER="$PWD/target/release/agent-work-server" PYTHONWARNINGS=error::ResourceWarning \
  python3 -m unittest discover -s tests -p 'test_*.py' -v
python3 client/agent_work.py --help
```

Create a temporary directory and edit a copy of [session specifications](deploy/sessions.example.json). Each entry represents a distinct active chat, even when provider/machine match. Use the actual machine labels.

```sh
aw_demo_dir=$(mktemp -d)
cp deploy/sessions.example.json "$aw_demo_dir/sessions.json"
# Edit machine values in "$aw_demo_dir/sessions.json" before provisioning.
python3 scripts/provision-local.py --output-directory "$aw_demo_dir/config" \
  --database "$aw_demo_dir/work.sqlite" --sessions-file "$aw_demo_dir/sessions.json"
target/release/agent-work-server init --database "$aw_demo_dir/work.sqlite"
target/release/agent-work-server check --config "$aw_demo_dir/config/server.toml"
target/release/agent-work-server serve --config "$aw_demo_dir/config/server.toml"
```

The last command stays in the foreground. Use another terminal with the same `aw_demo_dir` path for the CLI. Stop with Ctrl-C. These files contain fresh local demo credentials; keep them outside the repository.

The helper refuses an existing output directory, creates mode-0700 directories and mode-0600 files, and prints no secrets. The server receives hashes; each session receives only its own client JSON. Agent-memory credentials/configuration remain separate.

## Register and approve work

The following CLI syntax was checked against the integrated client's help/source and temporary service smoke. Automated real-server workflows are a local simulation; the actual active-provider pilot remains pending.

```sh
python3 client/agent_work.py --config "$aw_demo_dir/config/codex-coordinator.json" \
  session register --provider codex --native-chat-id 'ACTUAL_CHAT_ID'
python3 client/agent_work.py --config "$aw_demo_dir/config/codex-coordinator.json" \
  project create --name pilot
```

Save the returned project ID. Each session registers with its own credential and provider, then maps each isolated checkout/worktree root explicitly to that ID:

```sh
python3 client/agent_work.py --config CLIENT.json --project PROJECT_ID project map --path /absolute/worktree
python3 client/agent_work.py --config CLIENT.json --project PROJECT_ID context
python3 client/agent_work.py --config CLIENT.json --project PROJECT_ID plan propose --file plan.json
python3 client/agent_work.py --config COORDINATOR.json --project PROJECT_ID \
  approve PLAN_ID --message-ref 'ACTUAL_USER_APPROVAL_MESSAGE_REFERENCE'
```

`plan.json`, workspace objects, and all evidence bodies are specified in the [API contract](docs/api-contract.md). Long content uses `--file PATH` or `--file -`; `--json` supplies machine-readable results. Full CLI flags and retry rules are in the [client reference](client/README.md).

## Implement, review, integrate

| Actor | Sequence |
| --- | --- |
| Worker | `context` → `ready` → `claim TASK --file workspace.json` → `checkpoint`/`handoff` → `submit` |
| Different session | `review claim TASK --commit OID` → `review approve` or `review changes` with exact commit and evidence |
| Designated coordinator | `integrate` with validation/authorization → external authorized Git merge → `complete` with resulting commit and acceptance evidence |

Renew the 30-minute lease before edits and during long commands:

```sh
python3 client/agent_work.py --config CLIENT.json --project PROJECT_ID \
  run --task TASK_ID -- cargo test
python3 client/agent_work.py --config CLIENT.json --project PROJECT_ID events --after 0 --task TASK_ID
```

Every agent follows the same [workflow instructions](docs/agent-workflow.md). Expiry keeps conflict holds until coordinator inspection/recovery. Only `done`, recorded after integration evidence, satisfies dependencies.

## Operations and limits

- [Private deployment, backup, restart, rollback](docs/deployment.md); templates in [deploy](deploy/).
- [Manual pilot checklist](docs/pilot-checklist.md), including active Codex/Claude/DeepSeek sessions.
- [Architecture](docs/architecture.md), [requirements](docs/requirements.md), and [wire contract](docs/api-contract.md).

The service records approval references and reported evidence; it does not prove those claims or execute Git. Reservations cannot prevent direct filesystem edits. Scope subdivision depends on coordinator judgment. There is no model launcher, idle-chat wakeup, local fallback queue, dashboard, or automated deployment.
