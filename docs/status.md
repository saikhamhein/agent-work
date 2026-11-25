# Current handoff — 2026-11-25

Scope: passive shared ownership visibility, defined by [requirements](requirements.md) and [contract](api-contract.md), commit `3e782a45010de66e72618958adc0191634426290`.

## State

| Area | Current evidence |
| --- | --- |
| Requirements/contract | Rewritten for open/working/done, equal sessions, atomic path claims, owner progress, and explicit stale takeover |
| Backend/client/QA | Minimal implementation underway in separate working copies; integrated verification pending |
| Documentation/config/helper | Replaced for minimal scope; obsolete reports removed, preserved by Git history |
| Earlier orchestration tests/review | Superseded product; counts/verdicts are not evidence for this implementation |
| Production deployment/config | No changes performed |
| Real active-session pilot | Pending after local verification and authorized setup |

## Handoff

1. Integrate minimal backend/client/QA and record exact candidate revision, executed checks, and results here.
2. Confirm removed features are absent from routes, CLI, config/schema, docs, and tests; no dormant compatibility surface.
3. Check the ordinary shared-board scenario with separate active sessions: create/claim, visible progress, overlap conflict, stale takeover, release/done.
4. Review a concrete separate deployment before any installation/configuration change; verify private access and backup/restore operationally.

Documentation owner checks only helper output, local links, and whitespace while implementation owners work. No previous test totals are carried forward. Decision context is in [scope-change journal](../journal/2026-11-25-scope-change.md).

## Cleanup checks

2026-11-25: helper generation passed for three distinct sessions and a single session; role-free TOML, matching hashes/IDs, private modes (0700/0600), no plaintext secret in server config/output, existing-output refusal, invalid/legacy-role input refusal, and URL restrictions were checked in temporary directories. All 10 local documentation links and whitespace checks passed. No backend/client suites, database initialization, service startup, or deployment were performed by this cleanup.
