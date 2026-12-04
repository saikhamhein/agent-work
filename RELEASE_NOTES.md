# Agent Work v0.3.0

Client updates now require the local user's decision for each exact release. Agents receive an offer through normal board reads, explain that it updates the CLI, updater and shared skill, and ask **Update now or Later?** Silence, previous enrollment and scheduled tasks never authorize installation.

Update checks retrieve metadata only. Installation validates the complete bounded package from the pinned authenticated service and rejects a changed offer before staging or executing candidate code. Later keeps installed software unchanged and may defer the same origin/release reminder for 12 hours.

## Migration

Existing v0.2.0 unattended updaters reject the new bundle format. After the local user accepts the offered content hash, use the reviewed updater's `enroll --approved-release HASH` command. Migration preserves configuration, retains previous files and disables the old scheduler. No new automatic-update timer is installed. Future updates use `apply --approved-release HASH` after a new local-user decision.

The server database remains schema 3. Server installation and rollout offer the embedded client package but never activate clients. See [client instructions](docs/client-updates.md) and [deployment instructions](docs/deployment.md).

## Evidence limits

The service remains a passive ownership board. An offered notice or client header is not proof that an agent asked its user, that the user consented or that a remote machine updated. Validation and actual rollout status are recorded separately in [current handoff](docs/status.md).
