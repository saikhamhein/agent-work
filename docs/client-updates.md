# User-approved client releases

The central service offers one complete Agent Work client package from its reviewed server build. It contains the CLI, updater and shared agent skill. There is no Agent Work client hook. Agents explain these components and the exact release hash, then ask their local user **Update now or Later?** Installation waits for that answer. Silence, previous enrollment, scheduled tasks and approval of another release are not consent.

Server and client are separate roles even on the same machine. A local `server.toml` or legacy server-mode flag never suppresses a client offer or grants installation permission. Server deployment uses separate health credentials and preserves the session's default client connection, including when it targets a different server. Before changing a checkout, use the [client preservation workflow](deployment.md#preserve-clients-before-source-changes) if installed artifacts are linked into it.

This replaces v0.2.0's daily automatic installation. Publishing or deploying software makes an offer available; it does not authorize installation on a client. Unattended agents report the offer and leave installed software unchanged. See [current rollout state](status.md).

## Check and choose

Normal `context`, `status` and `summary` responses include offer metadata. The updated text CLI renders a fixed notice; JSON output retains the metadata. These reads never fetch or execute candidate code. Old text clients may ignore the new fields: a server response alone does not prove that an agent displayed a prompt.

With an existing mode-0600 machine config and a reviewed current checkout:

```sh
python3 deploy/client-update.py check
```

For an already migrated client, use `agent-work-update check`. `check`, `run`, no arguments and `--check-only` fetch only small authenticated metadata. They do not stage or execute candidate code. They can fail explicitly when local state or service access cannot be verified.

Explain the exact hash and ask Update now or Later. Only after the actual local user chooses Update now:

```sh
# First installation or migration from v0.2.0:
python3 deploy/client-update.py enroll --approved-release ACCEPTED_HASH
# Subsequent updates:
agent-work-update apply --approved-release ACCEPTED_HASH
```

`ACCEPTED_HASH` is the complete 64-character content hash accepted by the user. Do not substitute the latest hash automatically. The updater checks the metadata offer and complete package against that identity; if they differ, stop and ask about the new offer. The flag binds the operation to accepted content; it cannot independently prove human consent or override host permissions.

The installer wrapper also requires consent: `python3 deploy/install-client.py --approved-release ACCEPTED_HASH`. Legacy `--update` and `--enable-auto-update` flags grant no approval and create no scheduler. There is no local-source fallback around the consent gate.

For a custom config, pass `--config /absolute/path/client.json` consistently. `AGENT_WORK_CONFIG` is supported by the updater. Enrollment pins the config path and service origin; neither is silently changed. Credentials, machine configuration, local project instructions and session IDs are preserved.

If the user chooses Later:

```sh
agent-work-update later --release OFFERED_HASH
```

This leaves installed software unchanged and defers the same origin/release reminder for 12 hours. A different release is a new offer. The deferral survives a failed service check; its expiry never grants installation permission. Old clients can respect Later in their current conversation until they migrate.

## Trust, validation and activation

Python 3.9+ on Linux or macOS is required. The existing Agent Work machine bearer credential authenticates the service. GitHub authentication is no longer needed by client update commands. Enrollment accepts HTTPS or literal loopback HTTP (`127.0.0.1`/`::1`), rejects redirects and proxies, and pins the origin. TLS authenticates the source; content hashes identify bytes and detect changes, but are not independent signatures.

`GET /v1/client-release` serves protocol 2 with exactly `agent_work.py`, `client-update.py` and `SKILL.md`. Response size is capped at 2 MiB. Each UTF-8 file has a SHA-256; the release hash binds sorted filenames and their hashes. Unexpected files, inconsistent hashes and unsupported formats are rejected. See the [API contract](api-contract.md#client-software-offers-protocol-2).

Only after accepted-content validation does the updater stage a complete generation, compile Python syntax and run the candidate CLI/updater with `--help`. All three components follow one `current` symlink under `~/.local/share/agent-work/client-bundles`; the updater itself is part of the managed generation. Existing versions are retained. Managed paths and retained generation contents are checked; local modifications are refused rather than overwritten.

Migration uses a transition journal to recover recognized partial changes; intervening edits stop recovery. Pre-activation download, validation and smoke failures retain the active installation. Recovery and enrollment are mutating operations and require the accepted release; check-only never performs recovery. Use `agent-work-update status` for installed content, enrollment and transition state. Its `last_result` is the last committed activation receipt, not a log of every failed attempt; failed checks do not write state. Retained generations are recovery evidence, not permission to reactivate an old unattended updater. Rollback to a legacy updater is not an automatic recovery path.

## Legacy clients and schedulers

The v0.2.0 updater only understands GitHub bundle format 1. New release archives use format 2 and include the updater; the frozen deployed updater must reject these before staging/executing candidate code. An old timer can continue checking and failing until the local user accepts migration. No old updater can bootstrap itself into consent without that local decision.

Approved migration stops the existing Linux `agent-work-client-update.timer` and service, or the macOS `com.agent-work.client-update` launchd job. Failure to stop it prevents activation. On macOS, the recognized legacy plist is backed up and removed after successful unload, preventing login reload. An already-unloaded job or interruption between unload and removal requires host inspection; the updater does not guess whether an error means the job is absent. The new implementation never creates a replacement timer. Normal user sessions discover offers through board reads. Already loaded skill instructions may remain in an agent's context until reloaded or a new session starts.

## Release and evidence

Build, review and publish a stable server release through the project's normal release process. The server embeds the three exact client files at compile time, so rebuild after any of them changes. Server deployment publishes the offer; client activation remains a separate local decision. Server installers and rollout helpers never activate clients.

A deterministic GitHub archive is available for release provenance and legacy rejection testing:

```sh
python3 deploy/build-client-release.py --version v0.3.0 --output-dir /tmp/agent-work-release
```

Never replace an existing release's contents. The format-2 archive does not authorize a client to install itself. Source tests, offer rendering and synthetic acceptance fixtures do not establish remote adoption or that a real agent asked a real user. No delivery/prompt acknowledgement telemetry is claimed. Record actual machine checks separately in the current handoff.
