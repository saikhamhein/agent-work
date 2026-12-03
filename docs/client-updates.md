# Published client release updates

Client updates are opt-in, per machine. Normal `agent-work` commands never fetch code or invoke the updater. The separate `agent-work-update` program selects only the latest **published, non-draft, non-prerelease** GitHub release from the fixed private repository `saikhamhein/agent-work` on github.com. It never follows `main`, a branch commit, an arbitrary download URL, or a remote installation script.

Release v0.2.0 is published. On 2026-12-03, sai-rog and sai-Latitude-5550 were enrolled, fetched the published release successfully and activated daily Linux user timers. Their existing configuration bytes and permissions were preserved. Other machines require one-time enrollment below. See [rollout evidence](status.md).

## Enroll once on each machine

Requirements: Linux or macOS, Python 3.9+, and the GitHub CLI (`gh`) with existing access to the private repository under the same ordinary user. The updater uses that existing authentication; it creates no token file. Configure authentication separately using your normal GitHub workflow. A scheduler must be able to access that authentication without an interactive prompt.

From a reviewed checkout, as the ordinary user:

```sh
python3 deploy/install-client.py --update --enable-auto-update --check-only
python3 deploy/install-client.py --update --enable-auto-update
```

`--update` is required to convert an existing direct installation. Fresh installs can omit it. Preflight refuses foreign symlinks, incomplete direct installations and conflicting scheduler files. Existing skill discovery links at `~/.agents/skills/agent-work` and `~/.claude/skills/agent-work` keep their target. Conversion retains the old CLI and skill as a local bundle and restores original files if enrollment raises an error. A durable enrollment journal permits recovery after a forced process exit: rerun the same enrollment command. Recovery first verifies that every destination still matches its recorded original or intended state; it refuses intervening edits instead of overwriting them. Check-only reports interrupted enrollment without recovering or writing files.

The installer enables a daily systemd **user** timer on Linux, or a launchd user job with a 24-hour interval on macOS. The user service/session must be available; this does not enable systemd lingering or install a system daemon. Scheduler activation failure is reported separately after files are enrolled. Re-enrollment refreshes updater/scheduler files while retaining the selected client bundle. The updater program itself changes only through explicit enrollment from a reviewed checkout.

For a nondefault existing machine config, append `--auto-update-config /absolute/path/client.json` to enrollment. Scheduled jobs use that path; shell environment variables from an interactive session are not assumed. A manually invoked updater honors `--config PATH`, then `AGENT_WORK_CONFIG`, then `~/.config/agent-work/client.json`.

Machine config bytes and permissions, credentials, session IDs and session files are never rewritten. Neither enrollment nor client updates migrate or update the server.

## Check, update, recover

```sh
agent-work-update --check-only
agent-work-update
agent-work-update --rollback
```

Check-only downloads and validates an eligible bundle and checks service compatibility, but does not activate or retain a candidate version. It can create a lock file and temporary download files, which are cleaned up afterward. It does not execute normal CLI commands or register a session.

Before activation, an existing configured service must return authenticated `GET /v1/health` with `status: ok` and an integer `api_version` within the manifest range. HTTP redirects are refused and plaintext HTTP is restricted to loopback. Missing `gh`, missing repository access, network/service failures, malformed bundles, and incompatible APIs leave the installed version active. A missing machine config, including a missing explicitly selected custom config, defers activation until the intended service can be verified. Configure the machine separately before updating.

The CLI and shared skill live together under `~/.local/share/agent-work/client-bundles/versions/VERSION`. Both entry points follow one atomically replaced `current` symlink. `previous` records the prior bundle. Old versions remain on disk; there is no automatic garbage collection. A process already using the old CLI can finish while later invocations see the new bundle. Two separate reads spanning the activation boundary can naturally see different versions.

`--rollback` atomically selects the retained previous bundle without fetching a release or contacting the server. It also records a release hold: subsequent daily checks skip the rejected version and every older version, until a strictly newer published release appears. This prevents the next timer run from immediately undoing the rollback. Automatic updates also refuse semantic version downgrades. Initial `local-HASH` enrollment bundles have no release version ordering; the first eligible published release replaces them.

For Linux diagnostics and scheduler recovery:

```sh
systemctl --user status agent-work-client-update.timer
journalctl --user -u agent-work-client-update.service
systemctl --user daemon-reload
systemctl --user enable --now agent-work-client-update.timer
```

For macOS diagnostics/recovery, inspect `~/Library/LaunchAgents/com.agent-work.client-update.plist`; load it with `launchctl bootstrap gui/$(id -u) "$HOME/Library/LaunchAgents/com.agent-work.client-update.plist"` if it is not loaded. Re-enrollment of an already loaded macOS job may require `launchctl bootout gui/$(id -u)/com.agent-work.client-update` followed by that bootstrap command.

To disable scheduling without removing the current installation, use `systemctl --user disable --now agent-work-client-update.timer` on Linux or `launchctl bootout gui/$(id -u)/com.agent-work.client-update` on macOS. A manual `agent-work-update` still works.

## Build and publish later

The operator must run the repository's checks and review the exact release content before publishing. Publication is the authorization boundary for enrolled machines. Build a local deterministic asset from the checked checkout:

```sh
python3 deploy/build-client-release.py --version v1.2.3 --output-dir /tmp/agent-work-release
```

The version must be a stable three-component semantic version, optionally prefixed with `v`; prerelease/build suffixes and leading zeroes are refused. The asset is `agent-work-client-v1.2.3.zip`. It contains exactly `agent_work.py`, `SKILL.md`, and `manifest.json`. The manifest records format 1, the exact release tag, supported server API range `1..1`, and each payload file's SHA-256. ZIP ordering, timestamps and permissions are deterministic; the builder refuses to overwrite an output file.

After checks and release review, an authorized operator can create a draft and upload the asset, review it, then publish it. These commands are documentation only; this implementation does not execute them:

```sh
gh release create v1.2.3 /tmp/agent-work-release/agent-work-client-v1.2.3.zip \
  --repo github.com/saikhamhein/agent-work --draft --verify-tag --title v1.2.3 --notes-file RELEASE_NOTES.md
gh release edit v1.2.3 --repo github.com/saikhamhein/agent-work --draft=false --latest
```

Create and verify the intended tag separately before the draft command. Never replace the contents of an existing release version. The updater refuses a locally retained version whose manifest differs from a newly downloaded candidate.

The implementation uses [`gh release view`](https://cli.github.com/manual/gh_release_view) with explicit repository and JSON fields, then [`gh release download`](https://cli.github.com/manual/gh_release_download) with the exact tag and named asset. GitHub's latest-release selection is checked again for published/stable flags. The release asset size declared in metadata and the downloaded archive size are capped at 4 MiB, with 2 MiB per extracted file; unknown/duplicate archive paths, directories, symlinks, encryption, traversal and hash mismatches are rejected. Only after those checks does the candidate run locally with `--help` under Python, with output suppressed. No bundle-supplied installer or optional script runs.

GitHub repository/release authorization is the trust root. Manifest hashes check consistency; they are **not independent signatures**. Protect publisher access accordingly. Current validation supports API 1 only; changing the updater protocol/API range requires reviewed updater enrollment work. Tests cover generated macOS configuration, but actual launchd enrollment has not been exercised on this Linux host.
