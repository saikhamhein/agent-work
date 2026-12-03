# Independent client updater review

Review performed 2026-12-03 against the shared uncommitted working tree based on a3d80de. Read-only source inspection plus temporary probes only; no live enrollment, timer, release, publication, deployment or broad suite.

## Final disposition — approved within reviewed scope

Both reproduced P2 findings are resolved. No open actionable findings remain in the reviewed updater changes. Final confidence: **9/10**.

The recovery change persists exact original/intended entry states, uses a parent enrollment lock before atomically creating a marked bundle root, restores only recognized state, and refuses intervening destination edits. The missing-config path now always defers activation, including the absent implicit default, so a configured compatible service is required before update.

Independent narrow re-review executed these four regression methods successfully:

- `Enrollment.test_forced_exit_recovers_entrypoints_and_preserves_private_files` — subprocess exit 77 after first entrypoint conversion; successful retry; config/session bytes and config mode preserved.
- `Enrollment.test_forced_exit_before_current_link_recovers` — subprocess exit 78 immediately after root rename; successful retry.
- `Enrollment.test_interrupted_enrollment_refuses_intervening_foreign_edit` — recovery refuses to overwrite a changed skill.
- `ReleaseUpdates.test_missing_config_explicit_or_default_defers_update` — both missing-path cases defer and retain current selection.

Earlier independently executed sticky-rollback/newer-release regression also passed. Review inspected the updated implementation and documentation. No full suite repeated, no live enrollment/scheduler/deployment/publication, and no actual macOS launchd validation. Documented macOS manual bootout for reenrollment remains a known platform limitation rather than an undisclosed claim of automatic reload.

## Findings — resolved on narrow re-review

### Resolved P2 — hard-interrupted enrollment could not resume

`deploy/client-enrollment.py:131-134` publishes `current` before replacing both existing direct-install files. A forcibly terminated process after the first replacement leaves `current` and the CLI as managed symlinks but the original skill as a regular file. The next enrollment derives `enrolled=True` from current and rejects the original skill at lines 84-86. An earlier interruption between root creation and current creation likewise leaves a root rejected at lines 78-79. CLI bytes remain usable, but enrollment cannot complete without manual repair. Documentation acknowledges this limitation; it does not provide an automatic recovery path.

Reproduced in a temporary home: normal direct install, child enrollment with `os._exit(99)` immediately after the CLI atomic-link replacement, then retry. Exit 99; CLI symlink true; skill symlink false; retry raises `Refusing a non-managed installed file: TEMP_HOME/.local/share/agent-work/skill/agent-work/SKILL.md`.

Fix: persist a durable enrollment transaction recording exact old and intended states before mutation, and recover/resume under the same update lock, refusing unrelated changed files. Author acknowledged and is implementing recovery. Confidence: 10/10.

### Resolved P2 — an explicitly selected missing config bypassed service validation

`deploy/client-update.py:225-229` returns success whenever the selected config is absent and not a symlink. `update(..., config=...)` and main's `--config`/`AGENT_WORK_CONFIG` route explicit selections through the same branch as an unconfigured default. Thus a typo, moved file or unavailable explicit custom config permits activation without verifying the service API that the operator selected. The same applies to a scheduled `--auto-update-config` path.

Narrow probe: call `compatible_service()` with an absent explicit path and a valid v1 manifest; it returns successfully without any service request.

Fix: carry whether config was explicitly selected; defer when an explicit path is unavailable, while retaining the intended fresh-machine behavior for an absent implicit default. Author notified. Confidence: 9/10.

## Inspected behavior and checks

- Fixed github.com repository; published stable metadata gate, exact release tag/name, semantic no-downgrade/no-op checks, no branch/main fallback.
- Manifest exact fields/types, API range, payload hashes, archive names/count/type/encryption/size checks; trusted GitHub release authorization remains the trust root, with no independent-signature requirement.
- Credentials/config preserved by code paths; health rejects redirect and non-loopback plaintext HTTP, suppresses token-bearing errors; gh failure stderr suppressed.
- Existing update locking, candidate smoke before activation, one current symlink for CLI plus skill, exception rollback and rollback hold inspected.
- Independently ran only `ReleaseUpdates.test_success_noop_next_release_and_explicit_rollback`: passed (one method), including next daily-run hold and subsequent newer release activation.
- Linux timer and macOS plist/arguments inspected. macOS actual launchd behavior not exercised; bootstrap-only reenrollment needing manual bootout is explicitly documented. No live scheduler commands run.
- Existing direct installer path inspected; no additional actionable regression found there or in build-client-release.py/_helpers.py.

Initial review confidence: 8/10 before fixes; see final disposition above. No claim of broad QA or live platform validation. Shared memory recall was unavailable in the sandbox; board registration/context/pathless claim succeeded through approved network access.

## Final reviewed file hashes

- `deploy/client-update.py`: `5618431e0863cffd815af7fd4ba7c2e837d7c6d0e0d02b63deab68648b8fa7c3`
- `deploy/client-enrollment.py`: `c7819d109e191bdc60d99474e577fa8cabfedcf7c161308c198307c8de2f20f9`
- `deploy/build-client-release.py`: `443307f077a51900527fddea51a762b55d2c1cb8e9aa8b024d393bc1fb018734`
- `deploy/install-client.py`: `8db8ef48428720538d0224020ac3179d3df919e4b536e5b927c72668909805fa`
- `deploy/_helpers.py`: `699a26acb23e887738b4ddb87dd63aa41d772595993e5e65267afead84bbba71`
- `tests/test_client_update.py`: `84c52c6ee78ac229893ccc1a55904596d55dfc9ed4ceb3d06840a73a5c60a99e`
- `docs/client-updates.md`: `48b10e5e4ef0b22669a149715827a1825a5fc704cacb16f4c691d0dfccebe448`
