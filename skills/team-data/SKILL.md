---
name: team-data
description: Build or change a report, SQL view, dashboard, KPI or data job through workflow data, checked by reconciliation against the source of truth instead of unit tests (metric definitions approved by the business owner, independent control totals and record samples, review), with the current agent as lead and the only one touching real data. Use when the user asks for a report, dashboard, KPI, SQL view, export or data job, or says numbers are wrong ("báo cáo", "dashboard", "số không khớp", "đối soát", "KPI", "view SQL"). Code changes with ordinary tests go to team-code.
---

# Team data: workflow `data`

This skill is the reporting/data process. Roles, vendor choice, CLI calls and logging come from the **team-core** skill (sibling folder `../team-core/`): read its `SKILL.md` first and follow it. Steps, levels and conditions are in `../team-core/workflows/data.json`; show them with `kit.py plan data --level <S|M|L> --lead <you> --workdir <W>` (stack `sql` is detected from `.sql` files; pass `--stack sql` otherwise).

## Why reconciliation, not unit tests

A query can pass every test on sample data and still double revenue through one 1-n join on real data. A number is accepted only when an independent check on the source of truth agrees within the approved tolerance.

## Process rules specific to data

- **Definitions before SQL.** The approved `data_spec.md` (formula, period, exclusions, source of truth, tolerance) is the gate. A question about what a number means is a business question: ask the user, never pick for them.
- **Workers never touch real data.** Give them the schema, the definitions and fake or masked sample rows. You run every query on the read-only account and keep results in the task folder.
- **Never tune a query to match.** A mismatch is explained by a definition (write it down) or fixed in the logic; adjusting until totals agree hides the bug.
- **Red data** (salary, cost price, customer data, personal data): mask before any worker sees it; reports showing it need the `security` step and the audience the source system allows.
- Read rules of the company's systems (read-only account, no locks, heavy jobs outside hours) are in Work Guidelines and the project's notes; follow them.

## Workspace

- Repo of the report or app, one git worktree per task (like team-code); task folder `plans/<project>/<task>/` with `data_spec.md`, `checks/reconcile.sql`, query results.
- Deploy follows the repo's own rules (e.g. test environment first, production only when the user says so).

## Report

Level, definitions used, reconciliation table (check, pass/fail, difference, explanation), known limits (dirty reads, data quality), review and security verdicts, what was deployed where, what was recorded, and the `kit.py report` table.
