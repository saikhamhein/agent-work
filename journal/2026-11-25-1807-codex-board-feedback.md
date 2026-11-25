# Worktrees, quiet watchers, and named resources

User feedback on 2026-11-25 identifies four gaps: linked worktrees fail project resolution, unmapped errors say only “Object not found”, quiet watchers become stale after 30 minutes, and board ownership has no representation when a ticket has no paths.

Resolution uses Git's common repository and main worktree record; existing explicit worktree mappings win. Mapping from any linked worktree registers the shared root. Clones stay distinct. Lookup only proceeds to the shared mapping after not_found, preserving service/auth errors. Unmapped CLI/API errors explain mapping or --project.

Resources are immutable, sorted unique names, matched exactly and case-sensitively within a project. Claim checks paths and resources in the existing immediate transaction; conflicts identify the holding task/owner/resource. This represents cooperative hardware ownership without calling boardrun or changing hardware. Staleness, takeover, release and completion retain the existing ownership rules for both hold types.

stale_after_seconds is a positive integer, defaults to 1800, and can be set at creation, claim or owner checkpoint. Takeover evaluates the stored window and preserves it. Owner activity still refreshes last-seen; reads do not. Existing schema-2 JSON task bodies receive missing defaults without database migration or changes to historical retry snapshots.

Validation: 33 Rust tests, 29 Python client tests, 5 real temporary-server CLI tests, formatting and Clippy passed. The integrated check uses an actual .claude/worktrees/watching/nested checkout without --project and a pathless board:imx95 ticket with a two-hour stale window. The new fixture's SQLite connection is explicitly closed; the final real-server suite has no ResourceWarning. Base revision: 40e5fb912d9962ed22714ed9dcf106066fc5d5d3, matching fetched origin/main. Changes remain uncommitted and undeployed; deployment needs a separate authorized update of server/client/skill. [Current handoff](../docs/status.md).
