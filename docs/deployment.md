# Private deployment

Runbook only. The minimal implementation is locally verified; deployment remains unverified. See [current status](status.md). These are operator steps for an authorized installation; no existing service/configuration is changed by local development.

## Separate layout

| Item | Agent-work location |
| --- | --- |
| Binary | `/usr/local/bin/agent-work-server` |
| Config | `/etc/agent-work/server.toml`, root:agent-work, mode 0640 |
| Database | `/var/lib/agent-work/work.sqlite`, dedicated account, mode 0600 |
| Unit | `/etc/systemd/system/agent-work.service` |
| Listener / private proxy | Loopback `127.0.0.1:8790` / tailnet HTTPS `8791`, after collision check |
| Per-chat client JSON | Private mode-0600 file; one unique identity/token per active session |

Keep agent-memory's state, user service, port, and credentials separate. All agent-work sessions have identical API permissions.

## Prepare

1. Record the reviewed candidate SHA and current [verification status](status.md). Build/test the minimal product before installation.
2. Confirm target host, free ports, existing services, and `tailscale serve status --json`; do not overwrite an existing mapping.
3. Edit a private copy of `deploy/sessions.example.json` with actual provider/machine labels. Run the helper outside the repository:

```sh
python3 scripts/provision-local.py --output-directory /PRIVATE/NEW/agent-work-config \
  --database /var/lib/agent-work/work.sqlite --sessions-file /PRIVATE/sessions.json \
  --url https://NODE.TAILNET.ts.net:8791
```

4. Check generated server paths against the unit. Distribute only each session's own client JSON. The server needs hashes, not plaintext tokens; no other service credentials are reused.
5. Use a fresh database. Minimal schema version 2 rejects old/unknown stores without changing them; no migration is provided. Keep any old local store aside rather than overwriting it.

## Install

Create the dedicated account only if it does not already exist. The unit's executable/config paths must match the installation.

```sh
sudo useradd --system --user-group --home-dir /var/lib/agent-work --shell /usr/sbin/nologin agent-work
sudo install -d -o root -g agent-work -m 0750 /etc/agent-work
sudo install -d -o agent-work -g agent-work -m 0700 /var/lib/agent-work
sudo install -o root -g root -m 0755 target/release/agent-work-server /usr/local/bin/agent-work-server
sudo install -o root -g agent-work -m 0640 /PRIVATE/NEW/agent-work-config/server.toml /etc/agent-work/server.toml
sudo install -o root -g root -m 0644 deploy/agent-work.service /etc/systemd/system/agent-work.service
sudo -u agent-work /usr/local/bin/agent-work-server init --database /var/lib/agent-work/work.sqlite
sudo -u agent-work /usr/local/bin/agent-work-server check --config /etc/agent-work/server.toml
sudo systemd-analyze verify /etc/systemd/system/agent-work.service
sudo systemctl daemon-reload
sudo systemctl enable --now agent-work
```

`init` is first-install only. Restart uses the existing store. The unit limits ordinary persistent writes to its state directory and grants no capabilities. [systemd reference](https://www.freedesktop.org/software/systemd/man/latest/systemd.exec.html).

## Private access and restart

Configure only a free dedicated endpoint; retain existing mappings. Serve exposes the loopback service privately within the tailnet, and background mode persists until disabled. [Tailscale Serve reference](https://tailscale.com/docs/reference/tailscale-cli/serve).

```sh
sudo tailscale serve --bg --https=8791 http://127.0.0.1:8790
tailscale serve status --json
```

Confirm tailnet policy permits only intended clients. Use the returned HTTPS URL in each private client config; verify registration/context from another machine, missing bearer token rejection, loopback binding, and unchanged existing services. Do not use Funnel or public listeners. Remove only this endpoint with `sudo tailscale serve --https=8791 off`; never reset other mappings.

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

For restore: stop agent-work, preserve the current database and all sidecars offline, then restore a checked snapshot into an empty location with correct ownership. Start a compatible binary, check context/history, and reconcile external work: a snapshot loses later events and may restore previous ownership. Do not overwrite an open database or clear an unknown owner's work. A temporary restore drill and real active-session visibility check remain pending until recorded in status.
