# Independent second consent review — 2026-12-04

Outcome: no remaining blocking findings in the reviewed source. Confidence 9/10, limited to the evidence below. Base commit: 22a4143bdb7ef5adcaf555d668cca0d285828683 with working-tree changes identified by hashes below. Reviewer authored none of these production changes.

## Findings fixed and verified

- P2: concurrent first-enrollment operations could silently replace a newly established origin/config pin. `config_origin` and bundle retrieval happened before the lock, then the losing operation proceeded after another origin enrolled. A separate synthetic request-level interleaving reproduced pins B then A. The fix revalidates origin/config after acquiring the update lock and before recovery or installation. Repeating the same independent probe now rejects A and preserves B's pin and exact package. New regressions cover competing first enrollment and config mutation during fetch.
- P2: macOS migration originally left the LaunchAgent plist after bootout, causing subsequent applies to bootout an unloaded job and permitting login reload. The fix validates the known plist, retains its bytes, requires successful bootout and removes it. Two targeted synthetic tests verify successful migration is repeatable and failure preserves the plist/does not infer job absence. Live macOS is not verified. Apple describes per-user LaunchAgents loading at login: https://developer.apple.com/library/archive/documentation/MacOSX/Conceptual/BPSystemStartup/Chapters/CreatingLaunchdJobs.html . Already-unloaded/error states deliberately require host inspection rather than guessing from exit codes.

- P2 (late author flag, independently confirmed): interrupted recovery checked destination snapshots before parent-directory safety. Moving `.agents` to a sibling and replacing it with a symlink let recovery delete a foreign copied discovery link (fresh enrollment, before=None) or rewrite its inode (legacy enrollment), then remove the journal before later preflight refused. A real forced-exit subprocess with mocked package fetch reproduced both outcomes in temporary directories. The fix checks every journal destination parent chain and versions parent before snapshots/restoration. The independent fresh probe now preserves the foreign link inode and journal bytes. Two fresh/legacy regression tests and normal forced-exit recovery passed. Earlier frozen package acceptance must not be reused for this changed updater.

## Review and verification

Read backend package/offer construction, authenticated route boundaries, fixed CLI notices and local headers, shared skill, updater/installer/recovery code and server-install separation. Checked that three fixed files participate in the content identity; normal reads and check/run retrieve metadata only; missing/stale acceptance rejects before staging; candidate validation precedes activation; origin changes and redirects do not authorize a new trust source; old v0.2.0 code rejects format2 before candidate smoke; ordinary server install no longer installs clients.

Ten initial targeted tests independently passed: changed offer between metadata and package; forced-exit recovery; frozen deployed updater rejection; origin/config refusal; failed candidate smoke; macOS success/removal; macOS failure; competing initial enrollment; config change during fetch; candidate self-modification during smoke. The additional independent interleaving probe reproduced and rechecked the origin race outside its added regression test. This was targeted review, not a second full-suite run.

## Limits

No installation/deployment or real user prompting was performed by this reviewer. Synthetic tests do not establish remote adoption. The approval flag is a content binding, not cryptographic proof of a human answer; agents must honor the skill's actual-local-user decision requirement and host permissions. Legacy text renderers can ignore additive metadata and need an approved bootstrap migration; do not claim they already display the new prompt. macOS behavior is mocked and must not be described as a live launchd check. Server/client offer metadata and headers are not delivery or prompt acknowledgements.

The recovery follow-up additionally ran three focused tests (fresh and legacy changed-parent refusals, and normal forced-exit recovery) plus the separate independent subprocess probe. No remaining blockers in the updated hashes below.

## Reviewed file SHA-256

- `src/client_release.rs`: `fafdb1018eb5f5645223b7192b857c27dd3a8741f760c5a7bb6ce9b245ded547`
- `src/api.rs`: `1b249db7cf0452d07589b2f00804ca63a8ccac9d579f71d392f753fdf534aeb6`
- `src/lib.rs`: `6a2b0f0b8a4f4078fe17077dd276d0d7494a304f01bb00210f5dd988f5e3ea24`
- `client/agent_work.py`: `457038d3656f66326ea80d14c254dc2b0ed695c9df7118aa71e77823d12faebb`
- `skill/agent-work/SKILL.md`: `f15663484def0efd8988ff8dc5c6a6a1d776952ba196ea7a4d31fa7b4f82a63b`
- `deploy/client-update.py`: `dfad0793190b5d0d857995703374a807beb0d1efeeb3331bb4b19b1dfc15e2af`
- `deploy/client-enrollment.py`: `2b4541f305fa86334d86aec15ff604bda72ed9a42fc2f294f9eb84b01d036483`
- `deploy/install-client.py`: `d3f0854879f8d5fdd7c7f0aae1447c1c6061220930508c2b82a0e69ab77f265a`
- `deploy/install.py`: `15e8e37343f6bad6c28f67959c9b9c0d7437a62d7fc2669d63c3697d426b6f0a`
- `deploy/rollout.py`: `1305db42ba981b9ace5847ba1e4e2140fbb5f3e9a02912a60ccb1b9d295d8ea6`
- `tests/test_client_update.py`: `ccc9d0a27449baaf5bde1ff63aa697749ee020ea0fde5f5928f82a404ba2f9ee`
- `tests/test_client_offers.py`: `6b0524d61b9e90d461d3e2860aa6afba6c8860639fd385433522396bad981628`
