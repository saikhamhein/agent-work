# Engineering journal

## 2026-11-25 — bootstrap

Read requirements and startup memory. Inspected agent-memory's service Cargo/config/router/store entrypoint patterns read-only and its existing graph; did not alter that repository. Created a separate local repository scaffold and v1 API contract. No existing deployment, credential values, or service configuration was read or changed. Bootstrap Rust methods explicitly fail until backend implementation; an empty router is not a working service. Verification and commit are recorded in the bootstrap handoff.

Bootstrap verification: `cargo check --offline`, `cargo fmt --check`, and `git diff --check` passed. Cargo.lock records resolved dependencies. No behavioral tests exist in the bootstrap; service behavior remains unimplemented.

## 2026-11-25 — documentation and deployment templates

Added README, shared agent workflow, private deployment/backup/restart runbook, manual three-provider pilot checklist, coordinator state, systemd/config templates, and a local credential provisioning helper. Generated examples contain unusable placeholders; helper writes fresh separate per-session secrets to a new private directory without printing them. No production installation, actual config changes, private exposure, or provider pilot was performed.

Checked integrated source/help and main `a31dc7ff4307afa1698037948f3095a9da7d64a9`. Formatting and all 39 Rust tests passed; 24 client tests and 6 independent Python failure tests passed. Helper checks verified unique session/token pairs, matching hashes, restrictive modes, no credential output, and no overwrite. Temporary local init/check/serve plus CLI registration/create/map/context passed with synthetic identities. Unit verification passed after substituting only its missing installed binary path with the local test binary. Original installed-path verification reports the expected absent binary; no unit was installed. Temporary service was terminated and all temporary test data cleaned up. Deployment, tailnet policy checks, restore drill, and active three-provider pilot remain pending.
