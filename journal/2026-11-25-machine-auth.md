# Machine authentication correction — 2026-11-25

User directed: “Next time DO NOT ANYHOW make design choice. Make this into Auth per machine.” They then explicitly rejected preserving the mistaken per-session credentials. Implement one credential per machine and keep chats as separate non-secret ownership IDs. No compatibility auth or per-chat credential provisioning remains.

Backend tokens bind machines; X-Agent-Session selects ownership. Machine membership is checked before registered-session reads/writes/cached replay. New chats register with the existing machine token; CLI creates a stable UUID from machine/provider/native ID, or a fresh UUID when native ID is absent. Session selection is a flag/process environment value, outside the machine config. Ticket database schema stays version 2 with existing data intact.

When asked about sudo, the user pointed out that agent-memory runs without it and explicitly selected “Use a user service like agent-memory.” The earlier root/system deployment was our implementation choice. Replace it with a user unit, home-directory binary/config/state and systemctl --user. A tracked one-time sudo cleanup will verify/copy the existing database and remove the old system installation; subsequent setup, updates and restarts need no sudo. The user offered to run that cleanup command.

Backend/CLI/skill/provisioning/examples now follow machine authentication. Client --update replaces code atomically without touching machine config. The tracked user-service installer and cleanup command are implemented and reviewed. Office SSH alias sai-latitude-5550 works; its checkout contains uncommitted deployment/status/journal evidence which must remain intact.

Observed validation: Rust 30, CLI 27, client installer 7, user installer 17, cleanup/helper 10 and real release-server CLI 4 tests passed; release build, formatting and Clippy passed. Independent auth/CLI review found no actionable issue. No live credential rotation or service switch has happened yet. Current operational evidence and helper validation belong in docs/status.md.
