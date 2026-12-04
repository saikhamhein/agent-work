# Consent updater and CLI independent review A

Scope: updater/CLI only; reviewer authored backend and does not independently review it.

## CLI inspection completed

No blocking finding from current CLI and skill inspection. Notices use fixed local wording and a validated exact hash; no candidate code or updater imports occur in normal commands. Headers come from bounded local metadata/payload reads. Deferrals are origin/release scoped and time bounded; they do not grant installation authority. JSON retains offer metadata. Older text clients cannot display this new notice before migration, so receiving an API response is not proof of prompting or adoption.

Validation: python3 -m unittest discover -s tests -p test_client_offers.py -v passed 10 tests.

## Updater inspection

The initial P2 macOS migration finding is resolved for successful migration: recognized legacy plist bytes are backed up, the job must unload successfully, and the plist is then removed so later approved updates do not call bootout again or reload the old job at login. I inspected this correction and independently reran both macOS migration/stop-failure tests successfully. An already-unloaded job, or a crash between successful bootout and plist unlink, deliberately fails closed and requires host inspection/manual removal of the backed-up plist before retry. This is an explicit recovery limitation, not proof that macOS host execution was tested.

No remaining blocking finding in the reviewed updater/CLI scope.
Other inspected boundaries: `approved_bundle` compares accepted hash before fetching package and after full-file validation, before staging/execution. Check and legacy run are metadata-only. New managed updater is in the same atomic generation as CLI/skill. Pinned origin/custom config checks and an authenticated API-1 health gate are present; recovery only recognizes recorded before/after destination snapshots. Missing approval and old enrollment do not authorize installation. No automatic rollback command restores an old unattended updater. Server installer no longer invokes client enrollment.

Independent targeted reruns: three approval tests, one forced-exit recovery test and one exact legacy-updater rejection test passed. The frozen legacy updater was also compared byte-for-byte against `git show v0.2.0:deploy/client-update.py`; SHA256 `5618431e0863cffd815af7fd4ba7c2e837d7c6d0e0d02b63deab68648b8fa7c3` matched. These isolated tests do not establish real remote adoption or actual local-user prompting.


## Inspected source hashes

- `client/agent_work.py`: `457038d3656f66326ea80d14c254dc2b0ed695c9df7118aa71e77823d12faebb`
- `skill/agent-work/SKILL.md`: `f15663484def0efd8988ff8dc5c6a6a1d776952ba196ea7a4d31fa7b4f82a63b`
- `tests/test_client_offers.py`: `6b0524d61b9e90d461d3e2860aa6afba6c8860639fd385433522396bad981628`

## Initial updater audit hashes

- `deploy/client-update.py`: `5d94716640be621e76162301a0384c029912cb41abd0aae3efc4a29758849c4d`
- `deploy/install-client.py`: `d3f0854879f8d5fdd7c7f0aae1447c1c6061220930508c2b82a0e69ab77f265a`
- `deploy/client-enrollment.py`: `2b4541f305fa86334d86aec15ff604bda72ed9a42fc2f294f9eb84b01d036483`
- `deploy/install.py`: `15e8e37343f6bad6c28f67959c9b9c0d7437a62d7fc2669d63c3697d426b6f0a`
- `tests/test_client_update.py`: `a10a7c4a79df979dd217a4c5380bc246f7ac672a951a6bf3a2753fb09619b59e`

## Final targeted verification

On the final inspected updater, independently reran nine focused tests: two macOS scheduler tests, incompatible-health rejection, metadata-only/no-write check, three missing/stale/changed approval tests, exact v0.2.0 updater rejection and forced-exit recovery. All passed. Earlier ten CLI-offer tests passed; no full-suite rerun or live installation was performed by this reviewer.

## Final inspected source hashes

- `client/agent_work.py`: `457038d3656f66326ea80d14c254dc2b0ed695c9df7118aa71e77823d12faebb`
- `skill/agent-work/SKILL.md`: `f15663484def0efd8988ff8dc5c6a6a1d776952ba196ea7a4d31fa7b4f82a63b`
- `deploy/client-update.py`: `5d94716640be621e76162301a0384c029912cb41abd0aae3efc4a29758849c4d`
- `deploy/install-client.py`: `d3f0854879f8d5fdd7c7f0aae1447c1c6061220930508c2b82a0e69ab77f265a`
- `deploy/client-enrollment.py`: `2b4541f305fa86334d86aec15ff604bda72ed9a42fc2f294f9eb84b01d036483`
- `deploy/install.py`: `15e8e37343f6bad6c28f67959c9b9c0d7437a62d7fc2669d63c3697d426b6f0a`
- `tests/test_client_update.py`: `a10a7c4a79df979dd217a4c5380bc246f7ac672a951a6bf3a2753fb09619b59e`
- `tests/test_client_offers.py`: `6b0524d61b9e90d461d3e2860aa6afba6c8860639fd385433522396bad981628`

## Addendum: second-review race correction

My original updater audit missed an origin-pin race that independent review B found. Initial offer/package fetching occurred before acquiring the update lock; another approved enrollment could establish a different origin while the first request was in flight. The first request could then replace that newly pinned installation. The earlier no-blocking-findings statement describes the earlier review and is superseded by this addendum.

I inspected the correction: while holding the update lock, `update()` reruns `config_origin(home, config)` and compares both selected config and origin with the values used for fetch, before recovery, preflight, scheduler changes, staging or activation. This rejects both a competing enrollment pin and a config-origin edit during fetch. I also inspected both staging branches: they revalidate manifest/file hashes against the accepted bundle after candidate smoke execution, rejecting candidate self-modification before activation.

Independent targeted checks on the corrected source passed: `test_concurrent_initial_enrollment_cannot_replace_another_origin_pin`, `test_config_change_during_initial_fetch_is_refused_before_stage`, and `test_smoke_must_not_modify_approved_payload`. No remaining blocking finding in this inspected updater/CLI scope. The previously stated macOS recovery and live-adoption limitations still apply. I did not rerun the whole suite or install a client.

### Corrected source hashes (supersede earlier hash listings)

- `deploy/client-update.py`: `646640e672c01b17b8a2c66a8b3b874082e0ecb3702f7b3b65f97c04a4d28ade`
- `tests/test_client_update.py`: `f577c9eba118ff70e19c12ffe29423318510375adc8da660b6d1f98a3865b21d`
- `client/agent_work.py`: `457038d3656f66326ea80d14c254dc2b0ed695c9df7118aa71e77823d12faebb`
- `skill/agent-work/SKILL.md`: `f15663484def0efd8988ff8dc5c6a6a1d776952ba196ea7a4d31fa7b4f82a63b`
- `deploy/client-enrollment.py`: `2b4541f305fa86334d86aec15ff604bda72ed9a42fc2f294f9eb84b01d036483`
- `deploy/install-client.py`: `d3f0854879f8d5fdd7c7f0aae1447c1c6061220930508c2b82a0e69ab77f265a`
- `deploy/install.py`: `15e8e37343f6bad6c28f67959c9b9c0d7437a62d7fc2669d63c3697d426b6f0a`

## Addendum: late recovery-parent finding and correction

Independent review B subsequently reproduced another issue I missed in the earlier audit: after forced exit during enrollment, moving a destination parent tree and replacing it with a symlink could leave the recorded child-link snapshot apparently unchanged. Recovery could then delete or rewrite the link in the moved tree outside the intended managed parents. The prior review conclusions did not cover this reproduced case and are superseded by this correction.

I inspected the new guard. Before reading the recovery journal's snapshots or restoring any entry, `recover()` checks the complete parent chain of `root/versions` and of every journal destination. `safe_parents` includes each ancestor, so this also verifies root. A replaced parent symlink now raises an error before any snapshot restore, leaving the moved external tree and recovery journal intact.

I independently ran `test_fresh_interrupted_recovery_does_not_delete_link_through_changed_parent` and `test_legacy_interrupted_recovery_does_not_rewrite_link_through_changed_parent`; both passed on the hash below. Two initial test-name filters matched no tests, and are not counted as validation. No full-suite run or production mutation was performed. No remaining blocking finding in this inspected updater/CLI scope; earlier evidence limits remain.

### Latest inspected hashes (supersede prior updater/test hashes)

- `deploy/client-update.py`: `dfad0793190b5d0d857995703374a807beb0d1efeeb3331bb4b19b1dfc15e2af`
- `tests/test_client_update.py`: `ccc9d0a27449baaf5bde1ff63aa697749ee020ea0fde5f5928f82a404ba2f9ee`
