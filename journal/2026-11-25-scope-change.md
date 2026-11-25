# Scope replacement — 2026-11-25

The user clarified:

> My idea for this ticket is to inform other agents that some one is working on it.
>
> remove anything that is not supporting this scenerio. we may add it later but at this moment we dont need those bloats

Source: user direction in coordinating Codex chat `01a210a4-9ca2-77c2-874f-45b0a16fd997`, sai-rog, 2026-11-25; recorded in the implementation handoff.

Current requirements replace the orchestration brief. The board now records equal sessions, tickets, paths, ownership, progress/blockers, advisory staleness, explicit takeover, and events. Agent startup remains independent.

The architecture/review/verification/pilot reports for the superseded product are removed from current documentation; Git history retains them. Their test counts are not evidence for the reduced product. Provisioning/configuration no longer assigns privileged roles.

No deployment, real credential/config changes, or active-session pilot was performed during this cleanup. Current verification and remaining work belong in [status](../docs/status.md).

Cleanup validation: temporary helper checks passed for role-free single/three-session provisioning, credential uniqueness/hash matching, private file modes, no secret output, refusal to overwrite, and rejection of malformed/legacy-role specs and unsafe URLs. Ten local links and whitespace checks passed. Broad implementation suites were left to their owners; integrated verification is pending.
