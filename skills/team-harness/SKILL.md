---
name: team-harness
description: Use when AI agents do not use the skills or follow the rules the way they should and the fix must be proven with numbers - a skill is not triggered unless reminded, the wrong skill is picked, lessons are not written to the knowledge base, a skill fails to load. Measures before and after through workflow harness (cases, baseline, harness_engineer diagnosis, approved change, re-measure). Triggers include "AI không tự dùng skill", "phải nhắc mới dùng", "skill không nạp", "đo tỷ lệ kích hoạt", "harness". Not for improving an AI product's answers (team-ai).
---

# Team harness: workflow `harness`

This skill improves the layer around the AI (skills, hooks, instructions) and proves it with a before/after measurement. Roles, vendor choice and logging come from **team-core** (`../team-core/`): read its `SKILL.md` first. Steps are in `../team-core/workflows/harness.json`; show them with `kit.py plan harness --level <S|M|L> --lead <you> --stack none`.

## Process rules specific to harness

- **Measure before changing.** Skill triggering: `python3 ../team-core/scripts/trigger_eval.py --out <task>/baseline --repeat 2`. It runs `claude -p` on each case in an empty temp folder with read-only tools plus Skill, no MCP servers, no saved session, and stops at the first skill call. Cases live in `../team-core/evals/skill_trigger.jsonl` (dev and holdout). Each real run costs money: say the estimate before running and report the total.
- **Load before trigger.** Run `python3 scripts/check_skills.py` (repo root) first; an outcome `not_loaded` means a broken or unsynced skill, fixed before anything else.
- **Strongest layer first.** Prefer a hook or check that enforces the behaviour, then a sharper description, then instruction wording. Hooks and settings are configuration changes: the user approves each one.
- **Holdout is for the re-check.** Do not tune a description to the holdout prompts' wording; report holdout first.
- **Known limits** of the measurement go in the report: first turn only, safe-mode tools, few cases per skill, nondeterminism (use `--repeat` ≥ 2 before concluding).

## Workspace

- Task folder ``${TEAM_CORE_TASKS:-~/.team-core/tasks}`/harness/<YYYY-MM-DD>-<behaviour>/` (absolute path, never relative to the current directory): `harness_spec.md`, `baseline/`, `after/`, worker results.
- Changes are made in the AI-Setup repo on a branch, checked by CI (`skills` and `team-core` workflows), then synced to the machines measured.

## Report

Behaviour and metric, before/after per skill (holdout first), false triggers, cases that flipped, cost of measuring, what changed and at which layer, what was recorded, and the `kit.py report` table.
