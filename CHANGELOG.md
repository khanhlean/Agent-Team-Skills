# Changelog

All notable changes. Versions follow [Semantic Versioning](https://semver.org); the plugin version in `.claude-plugin/` must match the top entry.

## [0.1.0] - 2026-12-21

### Added
- Daily skills: `diagnose`, `code-review`, `to-spec`, `tdd`, `grilling`, `handoff`, `pr-description`.
- Agent team: `team-code`, `team-ops`, `team-ai`, `team-data`, `team-audit`, `team-doc`, `team-harness` on the `team-core` engine (20 roles, 7 workflows, 6 stacks), blind cross-vendor scoring and CI-built leaderboard.
- `helpdesk` for single-user IT support; knowledge base location is configurable.
- Installable as a Claude Code plugin (`.claude-plugin/`), plus `install.py` for Codex and Antigravity.
- CI: skill frontmatter, plugin manifest, engine config and unit tests on Linux, Windows and macOS.
