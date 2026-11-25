# Private deployment

Agent Work runs as a systemd **user service**, like agent-memory. The tracked installers work from any checkout location; installed files do not depend on that checkout. Routine installation, updates, configuration and restarts need no sudo.

## Client laptop

```sh
python3 deploy/install-client.py
# After pulling a reviewed update:
python3 deploy/install-client.py --update
```

Python 3.9+ is sufficient on Linux/macOS. The installer copies the standalone CLI to `~/.local/bin/agent-work`, installs one shared skill under `~/.local/share/agent-work/skill/agent-work`, and links it into `.agents/skills` for Codex/DeepSeek and `.claude/skills` for Claude Code. Add `~/.local/bin` to PATH if necessary. `--check-only` checks without writing. Updates preserve the machine config and refuse unrelated skill links.

Configure the connection once per machine: privately transfer that machine's credential into mode-0600 `~/.config/agent-work/client.json`, inside a mode-0700 directory. Every chat uses this same config and registers/selects its own non-secret ownership ID. No new credential or server restart is needed for a new chat. Follow [agent setup](agent-workflow.md).

## Server layout

| Item | Location |
| --- | --- |
| Server / client CLI | `~/.local/bin/agent-work-server` / `~/.local/bin/agent-work` |
| Server / machine client config | `~/.config/agent-work/server.toml` / `client.json` |
| Database | `~/.local/share/agent-work/work.sqlite` |
| User unit | `~/.config/systemd/user/agent-work.service` |
| Shared skill | `~/.local/share/agent-work/skill/agent-work` |
| Backend / private HTTPS | `127.0.0.1:8790` / tailnet port `8791` |

Keep agent-memory's state, service, endpoint and credentials separate. Machine credentials authenticate machines; chat IDs distinguish cooperative ownership within each machine.

## Install a server

Requires Linux/systemd, Python 3.9+, a running Tailscale node with HTTPS enabled, and permission to manage that node's Serve mappings. Build the selected clean source revision with Rust/Cargo and a C compiler:

```sh
cargo build --release --locked
git rev-parse HEAD
sha256sum target/release/agent-work-server
cp deploy/machines.example.json "$HOME/agent-work-machines.json"
```

Edit the specification with one `{"name":"safe-file-name","machine":"ACTUAL_HOSTNAME"}` entry per machine, including the server. No chat ID belongs in credential specifications. Run as your ordinary user:

```sh
python3 deploy/install.py --check-only \
  --machines-file "$HOME/agent-work-machines.json" \
  --url https://NODE.TAILNET.ts.net:8791 \
  --expected-commit REVIEWED_FULL_COMMIT_SHA --binary-sha256 BUILT_BINARY_SHA256
```

Remove `--check-only` to install. Preflight verifies source/binary, destination conflicts, Tailscale hostname and endpoint mapping. Installation generates one credential per machine, installs server/CLI/shared skill, initializes a database and starts the user service. It checks authenticated HTTPS, rejection without a token, restart and preservation of existing Tailscale mappings. A matching existing Agent Work endpoint is reused; conflicting endpoints are refused.

The server's machine config is installed as `client.json`. Other machine configs are staged privately in `~/.config/agent-work/machines/NAME.json`; distribute each only to its intended machine over SSH. Credentials never belong in Git or chat messages. No project, ticket or chat is invented by the installer.

For later code updates, build the reviewed revision and run `deploy/install.py --update --expected-commit REVIEWED_FULL_COMMIT_SHA --binary-sha256 BUILT_BINARY_SHA256`. Omit `--machines-file`; the existing endpoint is read from the machine config. Existing database and machine credentials are reused. Never regenerate credentials merely to update code.

## Operate and back up

```sh
systemctl --user status agent-work
systemctl --user restart agent-work
journalctl --user -u agent-work -n 50 --no-pager
tailscale serve status --json
```

The unit follows the same user-session lifecycle as agent-memory. New chats need no service change. Adding or revoking a machine credential requires updating the server config and restarting; revocation does not release tickets.

Serve exposes the loopback backend privately within the tailnet. Preserve agent-memory's HTTPS 8787 mapping. Do not use Funnel or reset other mappings. [Tailscale Serve reference](https://tailscale.com/docs/reference/tailscale-cli/serve).

For snapshots use SQLite's backup API, with a new private output path:

```sh
python3 - "$HOME/.local/share/agent-work/work.sqlite" /PRIVATE/UNIQUE.sqlite <<'PY'
import os, sqlite3, sys
from pathlib import Path
source, output = map(Path, sys.argv[1:])
os.close(os.open(output, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
with sqlite3.connect(source.resolve().as_uri() + '?mode=ro', uri=True) as src:
    with sqlite3.connect(output) as dst:
        src.backup(dst)
        assert dst.execute('PRAGMA quick_check').fetchall() == [('ok',)]
print('Snapshot completed and checked')
PY
```

Keep matching binaries/configs with protected backups. To restore, stop the user service, preserve the current database and all sidecars offline, restore a checked snapshot into an empty location, and start a compatible binary. Inspect context/history before continuing: a snapshot loses later events and can restore older ownership. Never overwrite an open database.
