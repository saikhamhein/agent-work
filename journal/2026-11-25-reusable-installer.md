# Reusable installation — 2026-11-25

The user questioned the installer living only in `/tmp` and asked whether setup was tracked and reusable. That temporary script was untracked and hardcoded to `sai-rog` and two chats. It must not be the installation entry point.

Added `deploy/install.py` as the tracked fresh-install entry point for Linux/systemd/Tailscale hosts. Host URL, session specifications, client owner, reviewed commit, release hash, backend port, and optional skill links are inputs. It reuses `scripts/provision-local.py`, which retains legacy specifications and adds optional native chat metadata/custom backend ports. No host/chat IDs or bearer secrets are embedded in tracked code. No projects or tickets are created by installation.

Preflight creates no installation files, accounts, credentials or services. Fresh setup refuses existing state and preserves existing Tailscale mappings. Reusing the script on another host needs configuration inputs, not rewritten deployment code. Restarting an existing installation retains its database/credentials; upgrade/migration and adding later chats are not automated.

Verification: 10 focused deployment tests passed; two real release-server config/init checks verified legacy/new provisioning, private permissions, no bearer output, and overwrite refusal. Python compilation, local Markdown links and diff checks passed. Independent review caught an unnecessary privileged HTTPS socket probe; only the backend socket is now probed, HTTPS is checked through Serve configuration, and a regression test covers port 443 without root. Review then found no additional actionable issues. Full privileged installation remains pending, since sudo requires the operator's local password. Product code/binary is unchanged.

Repository: private `https://github.com/saikhamhein/agent-work`. The old temporary installer is superseded; use the versioned entry point and `docs/deployment.md`.

After committing the installer as `d5487f6`, ran its real `--check-only` on `sai-rog` with the ignored `.deployment/sessions.json`, user `sai`, private HTTPS port 8791, default backend port 8790, and the verified release hash. Preflight passed without creating credentials or installation state. The root installation is still pending local sudo authentication.
