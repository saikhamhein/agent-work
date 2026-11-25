# Private deployment and operations

Status: templates/runbook only; no production installation, Tailscale change, restore drill, or deployed pilot has been performed. First deployment requires review of the concrete build, tests, configuration, and target host before approval.

The recorded [2026-11-25 target preflight](verification.md#read-only-target-preflight) identifies the existing service/mapping and proposed separate endpoint. Recheck it before deployment; local implementation review is complete, and first-deployment approval remains pending.

## Layout and preflight

| Item | Separate agent-work location |
| --- | --- |
| Binary | `/usr/local/bin/agent-work-server` |
| Server configuration | `/etc/agent-work/server.toml`, root:agent-work, mode 0640 |
| Database | `/var/lib/agent-work/work.sqlite`, agent-work:agent-work, mode 0600 |
| Unit | `/etc/systemd/system/agent-work.service` |
| Client configuration | Per-chat private JSON, mode 0600; never the server's complete credential bundle |
| Local/private ports | `127.0.0.1:8790` / tailnet HTTPS `8791`, subject to collision check |

1. Identify the authoritative agent-memory host; record the host, OS, reviewed agent-work SHA, existing service/Serve mappings, and available ports.
2. Keep agent-memory database, unit, ports, and credentials unchanged. Stop if proposed paths or ports overlap.
3. Build/test the exact candidate SHA; review changes and [pilot checklist](pilot-checklist.md).
4. Inspect `tailscale serve status --json`, installed `tailscale serve --help`, and `ss -ltn` before selecting a free port.
5. Confirm an existing tailnet policy grants only intended clients access to the chosen host/HTTPS port. Review any policy change separately.

## Prepare credentials and configuration

1. Copy `deploy/sessions.example.json` outside the repository; assign actual session names, providers, machines, and coordinator capability.
2. Run `scripts/provision-local.py` with a new private output directory, database `/var/lib/agent-work/work.sqlite`, and the planned private HTTPS URL.
3. Review generated `server.toml` against the unit and [API configuration rules](api-contract.md); do not print its values or distribute it to workers.
4. Deliver each client JSON only to its matching active chat/operator. Keep the coordinator credential separate from workers.
5. Preserve the coordinator session ID across restarts; coordinator reassignment has no API in v1.

```sh
python3 scripts/provision-local.py --output-directory /PRIVATE/NEW/agent-work-config \
  --database /var/lib/agent-work/work.sqlite --sessions-file /PRIVATE/sessions.json \
  --url https://NODE.TAILNET.ts.net:8791
```

Each new chat needs a new token/session entry, followed by service config validation/restart. Registration only binds metadata to that provisioned identity. Revocation removes the token entry and restarts the service; held tasks still require coordinator inspection/recovery.

## Install after deployment approval

Commands below are operator steps, not actions already performed. Confirm the service account does not exist before the account-creation command; reuse only a dedicated existing agent-work account.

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
sudo systemctl status agent-work --no-pager
```

Run `init` only for the first empty installation; never during upgrade/restart. The unit gives the service no capabilities, hides home directories, and limits normal persistent writes to its state directory. [systemd execution reference](https://www.freedesktop.org/software/systemd/man/latest/systemd.exec.html).

Verify authenticated health via the registered CLI's `session show` and project `context` from the host. An unauthenticated `/v1/health` must return 401; do not put a token in shell command arguments or command history.

## Expose privately

Use a free dedicated HTTPS port, retaining existing mappings. Serve makes the loopback service available inside the tailnet; background mode persists until disabled. [Official Serve reference](https://tailscale.com/docs/reference/tailscale-cli/serve).

```sh
sudo tailscale serve --bg --https=8791 http://127.0.0.1:8790
tailscale serve status --json
```

1. Record the actual returned HTTPS URL; set only the relevant client config URLs to it with mode 0600.
2. From an authorized second machine, register/show the session and read project context.
3. Verify an unauthorized tailnet identity cannot connect under policy, and invalid/missing bearer tokens fail.
4. Confirm the application still listens on loopback and agent-memory still works unchanged.

Do not use Funnel, public listeners, or `serve reset`. To remove only this endpoint, use `sudo tailscale serve --https=8791 off`, then compare Serve status with the recorded preflight snapshot. Other ports/mappings must remain intact.

## Backup and restart

Use SQLite's backup API for a consistent snapshot while running. Never copy only a live main database file; committed pages may be in a journal/WAL. Protect backups as operational data and keep credential configs separately under restricted access.

```sh
sudo install -d -o root -g root -m 0700 /var/backups/agent-work
sudo python3 - /var/lib/agent-work/work.sqlite /var/backups/agent-work/UNIQUE_SNAPSHOT.sqlite <<'PY'
import os, sqlite3, sys
from pathlib import Path
source, output = map(Path, sys.argv[1:])
fd = os.open(output, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
os.close(fd)
with sqlite3.connect(source.resolve().as_uri() + '?mode=ro', uri=True) as src:
    with sqlite3.connect(output) as dst:
        src.backup(dst)
        if dst.execute('PRAGMA quick_check').fetchall() != [('ok',)]:
            raise SystemExit('Backup integrity check failed; do not use this snapshot')
print('Snapshot completed and checked')
PY
```

Record snapshot path/time, candidate binary SHA, schema version, and separately secured matching server config. A partial snapshot after failure is not a verified backup.

For restart: `sudo systemctl restart agent-work`, then inspect status/journal and current context/events. Revisions, checkpoints, holds, and idempotency survive restart; elapsed lease time still counts. Agents fetch context before resuming edits.

## Upgrade, restore, rollback

1. Pause active work, record context/event cursor and leases, and take/check a snapshot before changing binary/schema.
2. Stop only agent-work; preserve the previous binary/config and all database/journal sidecar files offline.
3. Validate candidate compatibility on a restored temporary copy. No migration command is specified in v1; unsupported schema must fail.
4. Install the reviewed candidate, run `check`, start, then read context/events from a client before admitting work.
5. For restore, keep service stopped and archive the current database plus any `-wal`, `-shm`, and `-journal` sidecars together. Restore a checked snapshot into an empty database location with correct ownership; retain the archive for investigation.
6. Start with a compatible reviewed binary/config; inspect every active or recovered task before resuming. A snapshot restore loses events after the snapshot and may restore superseded ownership—reconcile external work explicitly.

Never overwrite an open database or discard unknown work to clear a hold. Record the restore/reconciliation and first live context in the operational journal. A restore drill is still required before production acceptance.
