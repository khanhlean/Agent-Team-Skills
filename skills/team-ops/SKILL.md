---
name: team-ops
description: Run an ops/infra change or an incident end to end through workflow ops (evidence, diagnosis, mitigation, runbook with rollback, cross-vendor review, user approval, execute, verify, record), with the current agent as lead and the only one touching systems. Use when the user wants to change a running server, service, network, VPN, firewall, backup or permissions ("đổi hạ tầng", "nâng cấp server", "migrate", "deploy tay"), or to handle a live incident fully ("sự cố", "sập", "lỗi 500") rather than only get a second opinion. Not for end-user helpdesk (printer, one PC) or code changes (team-code).
---

# Team ops: workflow `ops`

This skill is the ops process. Roles, vendor choice, CLI calls and logging come from the **team-core** skill (sibling folder `../team-core/`): read its `SKILL.md` first and follow it. Steps, levels and conditions are in `../team-core/workflows/ops.json`; show them with `kit.py plan ops --level <S|M|L> --lead <you> --stack <linux|windows|...>`.

## Two modes, one workflow

- **Change** (planned): `diagnose` and `mitigate` are skipped (log them as skipped: "change, not an incident").
- **Incident**: ask the `diagnose` question; run `mitigate` before any root-cause fix. Restore service first, fix the cause after. `record` then includes a blameless post-mortem.
- Pick the level from what is touched, not from how small the command is: one `systemctl restart` on production is L.

## Process rules specific to ops

- Only you touch systems (SSH, RDP, consoles). Workers read evidence and the runbook in the task folder; never give them credentials, production configs with secrets, or a way in.
- Read-only first: a restart or reboot destroys state and often the log you need.
- Every step that changes something follows the user's authorization rules (L2–L4 in their instructions). `gate: user` steps wait for an explicit "ok"; approval of one change does not cover the next.
- Stop and report instead of improvising when reality differs from the runbook.

## Workspace

- Task folder (`--task-dir`): `ops/<system>/<YYYY-MM-DD>-<task>/` in the repo that holds that system's scripts or docs; if there is none, ``${TEAM_CORE_TASKS:-~/.team-core/tasks}`/ops/<system>/<YYYY-MM-DD>-<task>/`. Always an absolute path: never create task folders relative to the current directory (often the user's home). Never put secrets in it.
- `--workdir` = the evidence folder (task folder) or the repo with the scripts being changed. Stack detection rarely works on an evidence folder: pass `--stack` explicitly to `plan` and every `run`.
- Files: `evidence.md`, `runbook.md`, `execution.md`, plus worker results. Redact passwords, tokens and personal data from logs before writing them.

## Report

Mode, level, what changed (or root cause and fix), verify result with the real signal, review verdicts and what you did with each finding, rollback status, what was recorded (handoff notes, lessons learned, post-mortem), backlog items, and the `kit.py report` table (time and cost).
