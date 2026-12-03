# Independent rollout review — 2026-12-03

Confidence: **9/10**. No open material findings after the author fixed the post-start rollback boundary. This review authorizes no deployment or publication by itself.

## Reviewed snapshot

Checkout: `/home/sai/Projects/agent-ticket/agent-work`; base HEAD `a3d80de050578fa59f2be5646226b0a97bf3796b` with shared uncommitted release work. Exact reviewed SHA256 values:

- `deploy/rollout.py`: `752a3fa1dc7c2632c3bdf9002bf219a773d50dbd15fbb6de2edecda7d5b13a9e`
- `tests/test_rollout.py`: `2980073455df67cef9a045b1aeb3230b63a277979615d53d50cb18849f7ba5b9`
- `.github/workflows/ci.yml`: `bd00a81ec2b4c7792e87af8a2f9d23495f3e3b471c3672d42b315746eb753f75`
- Temporary migration probes used `target/debug/agent-work-server`: `07acc6864b3977305f6927ab7167c908a5e8fbe18604049b495dd3abc181d419`.

## Finding resolved

**P1: restoring the old snapshot after candidate startup could discard accepted writes.** Initial `deploy/rollout.py` lines 234–250 restored the schema-2 snapshot on every post-start probe failure. Clients could have committed writes between start and the failed probe. Keeping the abandoned generation in a backup did not preserve those accepted writes in the active service.

The author fixed current lines 223–254: capture full candidate database state before exposure, mark exposure before issuing start, stop before inspecting the failed generation, and refuse automatic snapshot restore if the current fingerprint differs or is unreadable. Retain candidate binary/database in place with the service stopped and an explicit manual-recovery message. No-write failures still restore the matching old binary/database pair.

Independent reproduction `/tmp/agent-work-rollout-review-probe.py` injects a committed project update during the candidate health phase and then raises. Verified the mutation remains in the active database path at schema 3, the candidate binary remains installed, the simulated service is inactive, and `RecoveryRequired` identifies the protected backup. Regression in the author's suite also covers an accepted task write.

## Verification

- `python3 -m unittest discover -s tests -p 'test_rollout.py' -v`: **9 passed**, no skips (2.081 seconds).
- `/tmp/agent-work-rollout-review-extra.py`: three independent temporary-layout checks passed: SQLite backup includes committed WAL records and mode 0600; populated feedback, comments and votes survive schema-3 rerollout; unreadable post-start candidate database is retained with candidate binary and service stopped.
- Inspected explicit schema 2→3 migration and fingerprints of sessions/projects/tasks/mappings/events/idempotency. Rollout takes the final backup after stop and verifies the live stopped database matches its SQLite backup before mutation.
- Clean full-SHA source gate and explicit release-binary SHA256 check precede disruption. Installed binary/configuration/unit bytes and modes are checked for preservation. Loopback endpoint is derived from server configuration, so an existing local HTTP client endpoint does not trigger credential regeneration or require HTTPS client setup.
- Secrets remain read from existing local files, absent from process arguments and reports. Requests disable redirects and proxies. Subprocess output is captured without echoing configuration diagnostics. Backups use private directories/files. No credential, unit, client or Tailscale mutation exists in this helper.
- CI inspection: pinned checkout SHA, `contents: read`, pull-request/push-to-main coverage, Rust formatting/clippy/test, explicit debug server build before Python discovery, both CLI and deployment tests included. No release, deployment, secrets or privileged action is configured.

## Limits

Only temporary databases/layouts were mutated; service manager and HTTP probes in tests were simulated. Real service restart, actual live endpoint authorization, source cleanliness at deployment, release binary provenance, repository Actions allowlist/hosted execution and live disk conditions remain coordinator rollout checks. No broad product suites were repeated, and no credentials, Tailscale settings, live database or installed service were changed. The first sandboxed memory/board calls could not reach local services; subsequent approved access succeeded. Reviewer session `c51a777e-c1b0-4b33-961e-a999fe3bbe0f`; pathless ticket `c31b1959-3870-42db-84b1-3ae39dc857ad`.
