---
name: team-audit
description: Assess the current state of running systems without changing anything, through workflow audit (scope and focus, read-only evidence, independent auditor findings, lead verification, report with a remediation plan handed to team-ops/team-code), with the current agent as lead. Use when the user wants a security, backup/DR, access, health or license review of servers, a branch or a company ("audit", "rà soát", "kiểm tra bảo mật", "backup có restore được không", "ai đang có quyền gì"), periodically or after an incident. Fixing what it finds is team-ops or team-code.
---

# Team audit: workflow `audit`

This skill is the assessment process. Roles, vendor choice, CLI calls and logging come from the **team-core** skill (sibling folder `../team-core/`): read its `SKILL.md` first and follow it. Steps, levels and conditions are in `../team-core/workflows/audit.json`; show them with `kit.py plan audit --level <S|M|L> --lead <you> --stack <linux|windows|...>`.

## Process rules specific to audit

- **Read-only, all the way.** An audit changes nothing, not even "a quick fix while I am here". Every remediation becomes an item for team-ops (systems) or team-code (code), approved separately.
- **Focus** goes in `audit_scope.md`: `security` (default), `backup`, `access`, `health`, `license`, or several. The stack's `## auditor` notes list the read-only commands per focus.
- **Backup is not done until a restore was tested.** If there is no evidence of a recent restore test, that is a finding, not a pass.
- **Only you collect evidence** (SSH, RDP, consoles, read-only accounts). Redact passwords, tokens and personal data before writing evidence where the auditor reads.
- **Company separation:** one audit per company; never put evidence of one company where another company's agent or knowledge base can read it.

## Workspace

- Task folder ``${TEAM_CORE_TASKS:-~/.team-core/tasks}`/audit/<company>/<YYYY-MM-DD>-<scope>/` (absolute path, never relative to the current directory): `audit_scope.md`, `evidence/`, worker results, `report.md`.
- `--workdir` = the task folder (evidence). Pass `--stack` explicitly; detection rarely works on an evidence folder.

## Report

Scope and focus, findings table (severity, evidence, Confirmed / Possible / False positive), what is in good shape, remediation plan (item, priority, suggested deadline, team-ops or team-code), next audit date, what was recorded (infrastructure note, lessons learned), and the `kit.py report` table.
