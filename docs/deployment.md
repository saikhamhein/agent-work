# Private deployment

Agent Work runs as a systemd **user service**, like agent-memory. The tracked installers work from any checkout location; installed files do not depend on that checkout. Routine installation, updates, configuration and restarts need no sudo.

## Preserve clients before source changes

A server and an agent client on the same machine are separate roles. Do not edit, pull, switch or reset a checkout while installed client artifacts still refer to it. Run this check first, before source contents change:

```sh
python3 deploy/client-preservation.py --source "$PWD" --check-only
```

If recognized legacy CLI/updater or skill links depend on the checkout, preserve their existing bytes and resources, then recheck:

```sh
python3 deploy/client-preservation.py --source "$PWD"
python3 deploy/client-preservation.py --source "$PWD" --check-only
```

The helper does not install new release content, execute candidate code, change credentials or grant consent. It supports the exact reviewed v0.2.0/v0.3.0 standalone components, the historical CLI wrapper with its adjacent module, and complete bounded skill trees. Unknown executable bytes or dynamic wrappers fail closed; do not infer arbitrary Python dependencies from imports. New client releases require a reviewed preservation allowlist update before deployment. The v0.3.1 client bytes are identical to v0.3.0.

Snapshot data and a recovery journal are private under `~/.local/share/agent-work/client-preservation`. Interrupted swaps can be retried only when original/expected paths still match. Changed parent links stop before recovery writes. Check-only writes nothing. Checkout-linked managed bundle containers, shared parent directories, credential paths, dangling/cyclic/escaping links and unsupported layouts stop for deliberate safe detachment; never override the guard or silently migrate them. Preserve credentials privately without changing their content. Rerun the check before continuing.

If an older checkout lacks this helper, fetch the reviewed revision without changing checkout contents and inspect/extract the helper outside that checkout before pulling. `git fetch` alone does not alter checked-out files. Both server deployment helpers also refuse remaining checkout dependencies, but that later guard cannot recover bytes already changed by a premature pull.

## Client laptop

```sh
python3 deploy/client-update.py check
# Ask the local user Update now or Later for the exact offered hash.
# Only after acceptance:
python3 deploy/client-update.py enroll --approved-release ACCEPTED_HASH
```

Python 3.9+ is sufficient on Linux/macOS. Configure the machine credential before checking. Approved enrollment installs the complete CLI/updater/shared-skill generation and preserves machine settings. Existing unattended clients require approved migration, which stops their old scheduler. Subsequent releases also require local approval. Check commands fetch metadata only. Add `~/.local/bin` to PATH if necessary. See [client updates](client-updates.md).

Configure the connection once per machine: privately transfer that machine's credential into mode-0600 `~/.config/agent-work/client.json`, inside a mode-0700 directory. Every chat uses this same config and registers/selects its own non-secret ownership ID. No new credential or server restart is needed for a new chat. Follow [agent setup](agent-workflow.md).

## Server layout

| Item | Location |
| --- | --- |
| Server / client CLI | `~/.local/bin/agent-work-server` / `~/.local/bin/agent-work` |
| Server / dedicated health config | `~/.config/agent-work/server.toml` / `server-health.json` |
| Session client config (independent) | `~/.config/agent-work/client.json` |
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

Remove `--check-only` to install. Preflight verifies source/binary, destination conflicts, Tailscale hostname and endpoint mapping. Installation generates one credential per machine, installs only the server and its dedicated health configuration, initializes a database and starts the user service. An existing unrelated session client configuration and its permissions/links remain unchanged. It checks authenticated HTTPS, rejection without a token, restart and preservation of existing Tailscale mappings. A matching existing Agent Work endpoint is reused; conflicting endpoints are refused.

The local server's health credential is installed as `server-health.json`, never as the session's default `client.json`. Other machine configs are staged privately in `~/.config/agent-work/machines/NAME.json`; distribute each only to its intended machine over SSH. Credentials never belong in Git or chat messages. No project, ticket or chat is invented by the installer.

For an existing server, use the rollout helper below. It derives health targets from the local server configuration and supports explicit schema-2 upgrade and release-managed clients. The older installer's `--update` path is retained for compatibility but is not the schema-upgrade/enrolled-client rollout path. Never regenerate credentials merely to update code.

```sh
python3 deploy/rollout.py --check-only \
  --expected-commit REVIEWED_FULL_COMMIT_SHA --binary-sha256 BUILT_BINARY_SHA256 \
  --session-id EXISTING_SERVER_SESSION_ID
python3 deploy/rollout.py \
  --expected-commit REVIEWED_FULL_COMMIT_SHA --binary-sha256 BUILT_BINARY_SHA256 \
  --session-id EXISTING_SERVER_SESSION_ID
```

Existing installations need a dedicated health file. Supply `--server-health-config /absolute/path/to/provisioned-local-machine.json` to both commands, or privately copy that already-provisioned local server credential to mode-0600 `server-health.json`. Never copy or select the default session `client.json` as a shortcut; it may target another service. Default-client aliases are rejected. No credentials are regenerated for this separation.

The helper verifies the selected token and machine against generated, JSON-quoted token records in local `server.toml` before any probe. Unsupported handwritten token syntax fails closed. Rollout always sends the credential only to the loopback listener derived from that server file; the credential file's URL does not redirect it. Installer public-health checks separately validate the actual Tailscale node. If the session's default connection targets another service, register a chat ownership ID on this server using `agent-work --config /absolute/path/to/provisioned-local-machine.json session register --provider codex`, and retain that returned ID for the rollout. Never reuse an ID registered on a different service.

Preflight requires a clean pinned checkout, the expected release binary, a healthy existing user service and a registered session belonging to the selected server credential's machine. It rehearses migration on a consistent temporary copy. Execution stops the service, saves a checked private database snapshot and matching binary/configuration, migrates offline, verifies record preservation and starts the candidate. Authentication, existing session and feedback-read probes must pass. Credentials, service unit and Tailscale mappings are not edited. Client enrollment is separate.

On failure, the helper retains failed data for inspection and restores the prior binary/database only when doing so cannot discard writes accepted after candidate startup. If newer writes exist, it retains the candidate generation and reports recovery-needed rather than resurrecting old ownership. The safe report identifies the private backup location; inspect it before any manual recovery.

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

## Feedback schema upgrade and client propagation

The 2026-12-03 feedback source uses schema 3. Existing deployments must not be assumed upgraded from a source checkout alone. Stop the service, take and verify a consistent backup, run the new binary's explicit `migrate --database ABSOLUTE_PATH`, run `check`, then start and smoke-test core board and feedback operations. Keep the old binary and matching pre-upgrade database backup for recovery; an old binary cannot open schema 3. Client updates never migrate server data.

See [feedback rollout](feedback.md#storage-and-rollout) and [client release updates](client-updates.md). The reviewed server release embeds the client offer. Each machine needs local-user approval of the exact content hash before enrollment or a subsequent update. CLI, updater and shared agent instructions move together; credentials remain machine-local. Server installation never activates client software. A tested local patch, approved draft PR and published release are different delivery stages.
