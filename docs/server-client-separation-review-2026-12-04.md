# Independent server/client separation review — 2026-12-04

Outcome: no remaining blocking findings in the reviewed source. Confidence 9/10. Read-only review against base 50a5549 and the file hashes below. The reviewer changed no repository files and made no live installation or deployment changes.

## Findings fixed and independently rechecked

- P2: the first preservation guard treated arbitrary standard-library-only Python as standalone. A regular installed launcher using runpy and a computed relative checkout path passed assert_detached, while editing checkout code changed installed command output. Reproduced in a private temporary tree. The final guard accepts exact reviewed v0.2.0/v0.3.0 component hashes and the exact historical wrapper with a validated adjacent module; unknown launchers fail closed. The original independent dynamic-wrapper probe now refuses unchanged. Old-updater hash was checked against the v0.2.0 Git artifact and frozen fixture.
- P2: independent .agents and .claude skill links to the same checkout target were incorrectly deduplicated by resolved target. Preserving one left the other source-backed, so the operation rolled back instead of detaching the common two-provider layout. Removing the alias dedup fixes this bounded set. The independent two-link probe now detaches both, and a subsequent checkout skill edit leaves both installed skill copies unchanged.

## Verified boundaries

Dedicated server health configuration never falls back to ordinary client.json; default-path aliases are rejected. The credential's machine and token hash must match the local server configuration before probing. Rollout derives the HTTP endpoint from local server listen configuration; installer public HTTPS checks are tied to the actual Tailscale node. Fresh server install can coexist with an unrelated default-client symlink without changing its inode, target, contents or mode. Server mutation paths recheck checkout independence. No server/client health convenience function installs or updates client components.

The backend has no colocated-server consent exemption. Added tests exercise legacy server-mode flags without changing package code. All three client payloads are byte-identical to base HEAD; current canonical release is `c1741f6cdaaeecbc3ed7d8bbb7e76046bb76fb048355475734bb29c19b10855c`. This change therefore does not silently replace the accepted client/skill/updater package.

Twelve targeted tests independently passed: six dedicated-health/fresh-install/rollout cases and six preservation cases covering wrapper companion survival, independent skill aliases, unknown dynamic wrappers, real interruption recovery, changed-parent recovery refusal, and source changes during copy. Two additional independent temporary probes reproduced and rechecked the identified defects. This was not a second full-suite run.

## Limits

Preservation handles the explicitly reviewed standalone components and exact historical wrapper. Unknown Python/shell launchers, linked credentials, linked managed bundle containers and unsupported parent layouts refuse for manual inspection; the helper does not prove arbitrary programs independent of all external code. No test here establishes a real remote client update, real user prompt or deployment. Live installed artifacts were not altered. Linux/macOS user/session authorization remains separate from server administration.

## Reviewed SHA-256

- `deploy/server-health.py`: `48b10a812425df7ab4059d68678b3d1c3de4cb6a244da6c5ec19450e4116139b`
- `deploy/install.py`: `a8c641984c0803ef957a035b925756ed8a60c576a6f576c7923776ca406560cb`
- `deploy/rollout.py`: `c9ac9414fcb76cf7f699692a49314a5123f321f3372c15baa928d0762a45f06d`
- `deploy/client-preservation.py`: `42887e8954cb66d4449965d997f2c4f4c0bf7a06e2757667471d85427f6d5cf9`
- `tests/test_client_preservation.py`: `37a5db78bdd43120db6b6d258fe086f416525098967832ca4bee9fea6fbdc3db`
- `tests/test_install.py`: `c0c47ffd493ad950807ed5495adaaf5f0212026bcba283e8f8454b3caaf34ab5`
- `tests/test_rollout.py`: `f0a3f9be447912c2670ab58b7410bb523e6557465b5425c3cf6ee765d73e473c`
- `src/tests.rs`: `901137cd286d17a85bcbce182312255a5280da749b408a952bafde801b9dd1c9`
- `tests/test_client_offers.py`: `1ab175044cdbe9c00211bcfdc3d1ef6fcf6c15e427a7ae7272354dcbc22a47a1`
