# Private deployment

The tracked installers are [`deploy/install-client.py`](../deploy/install-client.py) for client machines and [`deploy/install.py`](../deploy/install.py) for the central Linux/systemd server. No deployment script needs to be recreated. The initial `sai-rog` server installation is active; see [current status](status.md) for the installed revision and verification.

## Client installation

On a Linux/macOS laptop with Python 3.9+, run from a checkout:

```sh
python3 deploy/install-client.py
```

Run as your ordinary user, without sudo. No Rust, database, service or credential setup is required. The installer copies the standalone CLI to `~/.local/bin/agent-work`, copies the shared skill to `~/.local/share/agent-work/skill/agent-work`, and links it into `~/.agents/skills/agent-work` (Codex/DeepSeek) and `~/.claude/skills/agent-work` (Claude Code). Installed files work after the checkout is moved or removed. Add `~/.local/bin` to your shell PATH if it is absent; the installer prints the export command and does not edit shell startup files.

Optional `--check-only` checks destinations without creating files. Repeating an identical installation is safe. Different existing files or skill links are refused before installing anything; inspect them rather than forcing an overwrite. The installer leaves `~/.config/agent-work` and all existing credentials untouched.

Connection setup is a separate operator step, suitable for SSH after installation: ensure the laptop can reach the private `sai-rog` endpoint, provision a unique session config for each active chat on the existing server, transfer only its assigned private config, register its actual provider/machine/chat metadata, and map its local checkout to the shared project. Follow [agent setup](agent-workflow.md); never copy a ROG chat's credentials to another chat. No office-laptop configuration has been performed yet.

## Server layout

| Item | Agent-work location |
| --- | --- |
| Binary | `/usr/local/bin/agent-work-server` |
| CLI / shared skill | `/usr/local/bin/agent-work` / `/usr/local/share/agent-work/skill/agent-work` |
| Config | `/etc/agent-work/server.toml`, root:agent-work, mode 0640 |
| Database | `/var/lib/agent-work/work.sqlite`, dedicated account, mode 0600 |
| Unit | `/etc/systemd/system/agent-work.service` |
| Listener / private proxy | Loopback `127.0.0.1:8790` / tailnet HTTPS `8791`, after collision check |
| Per-chat client JSON | `CLIENT_HOME/.config/agent-work/sessions/NAME.json`, mode 0600 |

Keep agent-memory's state, user service, port, and credentials separate. All agent-work sessions have identical API permissions.

## Prepare and install

Requires Linux/systemd, Python 3.9+, an authenticated Tailscale node with HTTPS available, and a normal local user for client configs. Rust/Cargo and a C compiler are needed to build from source. Review the source and current [verification status](status.md), then build the selected clean commit:

```sh
cargo build --release --locked
git rev-parse HEAD
sha256sum target/release/agent-work-server
cp deploy/sessions.example.json "$HOME/agent-work-sessions.json"
```

Edit that session file with the actual agents' provider and machine labels. Each item requires `name`, `provider`, and `machine`; optional `native_chat_id` records the real chat identifier as metadata. Use a distinct name for each active chat, then give that chat its generated `sessions/NAME.json` path through `AGENT_WORK_CONFIG` or task instructions. A session specification contains no generated tokens. Keep host-specific specifications and generated credentials outside tracked files.

Run the tracked installer from the selected checkout, substituting the reviewed commit, built binary hash, ordinary username, and this node's Tailscale DNS URL. The backend port defaults to 8790; `--listen-port` changes it. The HTTPS port comes from `--url` and defaults to 443 when omitted.

```sh
python3 deploy/install.py --check-only \
  --sessions-file "$HOME/agent-work-sessions.json" --client-user USERNAME \
  --url https://NODE.TAILNET.ts.net:8791 \
  --expected-commit REVIEWED_FULL_COMMIT_SHA --binary-sha256 BUILT_BINARY_SHA256 \
  --install-skills
```

Preflight checks inputs, the clean source commit/binary, existing paths/account/service, the backend socket, the node's Tailscale DNS name, and existing Serve mappings. It creates no accounts, credentials, installation files or services. It can run without sudo when the operator can read Tailscale status.

For an authorized installation, run **the same command with `sudo python3` and remove `--check-only`**. The installer generates unique private credentials, installs the server/CLI/skill and hardened unit, initializes a fresh database, starts the service, adds only the new private endpoint, and checks authenticated HTTPS, missing-token rejection, preserved mappings, and service restart. It prints a report without tokens and records it in `/var/lib/agent-work/deployment.json`.

`--install-skills` links the shared skill into the specified user's `.agents/skills/agent-work` (Codex and DeepSeek Harness) and `.claude/skills/agent-work` (Claude Code). It does not register chats, create projects/tickets, or map repositories; each agent follows [agent setup](agent-workflow.md) using its own config. Distribute only each session's own JSON to remote clients, privately.

This is a **fresh-install command**, reusable on new machines. It refuses existing installations, accounts, databases, credentials, and skill links. To restart an existing installation, use `sudo systemctl restart agent-work`; do not regenerate credentials or run `init` again. After a partial failure, inspect the reported state and finish or repair it explicitly; do not delete an existing store to force a rerun. In-place upgrades and schema migration are not automated. Minimal schema version 2 rejects old/unknown stores without changing them.

The unit limits ordinary persistent writes to its state directory and grants no capabilities. [systemd reference](https://www.freedesktop.org/software/systemd/man/latest/systemd.exec.html).

## Private access and restart

The installer configures a free dedicated endpoint and retains existing mappings. Serve exposes the loopback service privately within the tailnet, and background mode persists until disabled. [Tailscale Serve reference](https://tailscale.com/docs/reference/tailscale-cli/serve).

```sh
tailscale serve status --json
```

Confirm tailnet policy permits only intended clients. Verify registration/context from another machine, loopback binding, and unchanged existing services. Do not use Funnel or public listeners. Remove only this endpoint with `sudo tailscale serve --https=8791 off`; never reset other mappings.

Restart: `sudo systemctl restart agent-work`, inspect status/journal, then read context/events. Ownership persists through restart; stale is derived from last owner activity, without automatic release. Fetch live state before continuing work.

New chats need unique config token/session entries and a validated service restart. Removing a credential revokes access after restart; it does not release owned work. Another session may explicitly take over only once the task is stale, with a reason/revision.

## Snapshot and restore

Use SQLite's backup API for a consistent snapshot; never copy only a live main database while committed pages may be in a journal/WAL. The following uses a new private output path and refuses overwrite:

```sh
sudo install -d -o root -g root -m 0700 /var/backups/agent-work
sudo python3 - /var/lib/agent-work/work.sqlite /var/backups/agent-work/UNIQUE.sqlite <<'PY'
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

Keep a checked snapshot, matching binary/schema revision, and separately protected config. A failed partial snapshot is unusable.

For restore: stop agent-work, preserve the current database and all sidecars offline, then restore a checked snapshot into an empty location with correct ownership. Start a compatible binary, check context/history, and reconcile external work: a snapshot loses later events and may restore previous ownership. Do not overwrite an open database or clear an unknown owner's work. The deployed database's snapshot/restore drill remains pending; follow the operational evidence in status.
