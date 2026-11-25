# Engineering journal

## 2026-11-25 — earlier bootstrap snapshot, 85bbaf6

Read requirements and startup memory. Inspected agent-memory's service Cargo/config/router/store entrypoint patterns read-only and its existing graph; did not alter that repository. Created a separate local repository scaffold and v1 API contract. No existing deployment, credential values, or service configuration was read or changed. Bootstrap Rust methods explicitly fail until backend implementation; an empty router is not a working service. Verification and commit are recorded in the bootstrap handoff.

Bootstrap verification: `cargo check --offline`, `cargo fmt --check`, and `git diff --check` passed. Cargo.lock records resolved dependencies. No behavioral tests exist in the bootstrap; service behavior remains unimplemented.

## 2026-11-25 — earlier documentation snapshot, a31dc7f

Added README, shared agent workflow, private deployment/backup/restart runbook, manual three-provider pilot checklist, coordinator state, systemd/config templates, and a local credential provisioning helper. Generated examples contain unusable placeholders; helper writes fresh separate per-session secrets to a new private directory without printing them. No production installation, actual config changes, private exposure, or provider pilot was performed.

Checked integrated source/help and main `a31dc7ff4307afa1698037948f3095a9da7d64a9`. Formatting and all 39 Rust tests passed; 24 client tests and 6 independent Python failure tests passed. Helper checks verified unique session/token pairs, matching hashes, restrictive modes, no credential output, and no overwrite. Temporary local init/check/serve plus CLI registration/create/map/context passed with synthetic identities. Unit verification passed after substituting only its missing installed binary path with the local test binary. Original installed-path verification reports the expected absent binary; no unit was installed. Temporary service was terminated and all temporary test data cleaned up. Deployment, tailnet policy checks, restore drill, and active three-provider pilot remain pending.

## 2026-11-25 — earlier candidate 106caca, launch-time review finding

Added a single current [verification record](verification.md), updated README/state, and added the independent reviewer to the team table. Read coordinator command outputs before recording 39 Rust tests, 28 CLI tests, and 9 Python failure/real-executable tests (76 total); release build and checksum were verified in those outputs. Server source/Cargo inputs are unchanged from the tested `a31dc7f`; checked the diff directly. Broad suites were not rerun for this docs-only update.

Read reviewer chat `01a210bc-31d8-7d10-942d-a52106ffb720` through native `wait_threads`. Focused verdict on `106cacaf0e3063d62e0804541a62a2aee6823718`: confidence 8/10, one remaining P2. SIGINT during child launch can leave the child running because deferred launch handling omits SIGINT. Reviewer reproduced it by fault injection; local acceptance remains pending a fix/regression and focused review.

Recorded coordinator's read-only `sai-rog` preflight after checking its outputs: agent-memory user service active, ports 8790/8791 unused at check, existing private HTTPS8787 proxy unchanged, proposed distinct HTTPS8791 → loopback8790. No deployment/config/Tailscale changes were performed. Restore drill and the actual active Codex/Claude/DeepSeek pilot remain pending. Earlier reports above remain historical snapshots, not current acceptance claims.

## 2026-11-25 — final local candidate 56e4e8e

Final candidate `56e4e8ea92cc0452cb80916a6b32afca62546091` adds SIGINT to deferred launch handling with a deterministic actual-signal regression. Read coordinator outputs: 29 CLI tests passed and all 3 real-server/CLI scenarios passed again against the unchanged release binary. Combined latest per-suite results are 77 passing tests (39 Rust from unchanged server inputs, 29 CLI at final revision, 6 independent failure tests last run at `106caca`, 3 real-server/CLI at final revision). No broad suites were rerun by the documentation owner.

Read the final native reviewer verdict directly: confidence 9/10, remaining P2 resolved, no actionable findings in the final diff; exact reviewed main SHA is `56e4e8ea92cc0452cb80916a6b32afca62546091`. The final reviewer did not rerun tests or change files. Updated the single verification record, README, team state, and linked operations status. Local implementation verification/review are complete; deployment, restore drill, and actual active three-provider pilot remain pending. Documentation links and whitespace were checked before the docs-only commit.
