# One shared skill — 2026-11-25

The user required compatibility with Claude, Codex and DeepSeek and asked to keep it simple. Checked the official skill documentation for all three; DeepSeek here means the installed DeepSeek Harness (`dsh`). All accept a folder containing `SKILL.md` with YAML name/description and Markdown instructions.

Kept one source at `skill/agent-work/SKILL.md`. Removed Codex-specific config lookup instructions; every agent uses its assigned private config path or `AGENT_WORK_CONFIG` and the same CLI. Existing installation links already suffice: `.agents/skills` is shared by Codex and DeepSeek Harness; Claude Code uses `.claude/skills`. Clarified installer help and documented these paths with primary-source links. No extra wrappers, skill copies, plugins or services were added.

Validation passed: Codex skill-creator validator, Claude Code strict skill-directory validation using an identical temporary copy, and actual installed DeepSeek filesystem-provider discovery/body loading through a temporary shared-root symlink. Claude's validator intentionally skips symlinks, so its content check used a copy; its documented session loader follows symlinks. No user skill directories or services changed. Full deployed agent usage remains pending installation.
