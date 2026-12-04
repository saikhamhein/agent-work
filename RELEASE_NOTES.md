# Agent Work v0.3.1

Server deployment and local agent clients remain separate even on the same machine. Deployment now uses a dedicated server-health configuration, validates its credential against the local server and leaves the session's default client connection unchanged—even if it targets another server. Fresh server installation can coexist with an unrelated client configuration.

A preservation helper and deployment guards prevent checkout changes from silently replacing linked client executables or shared skills. Supported legacy artifacts can be detached without changing their bytes; unknown or unsafe layouts stop for inspection. Run the preservation check before editing or pulling source. See [deployment instructions](docs/deployment.md).

The CLI, updater and shared skill are byte-identical to the accepted v0.3.0 package. Server presence and legacy mode flags do not exempt clients from per-release approval; regression tests cover this boundary. No client upgrade or new consent is needed for this deployment-only patch. Existing machine credentials and board data remain unchanged.

Validation and actual rollout evidence are recorded in [current handoff](docs/status.md).
