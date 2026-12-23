---
name: team-code
description: "Default process for code changes that alter behaviour, even in one file, run through a cross-vendor agent team (questions, spec, tests, code, review) with the current agent as lead. Use it on your own, without being asked and before exploring or editing the code, when the user asks for, or approves mid-conversation with a short reply, a new feature, module, endpoint or integration, a fix or change to business logic, a refactor across several files, or a change to how data, permissions or money work (\"thêm tính năng\", \"viết module\", \"sửa logic\", \"bắt đầu code\", \"implement\", \"build\"). Also when the user says \"qua đội agent\", \"pipeline\", \"S/M/L\" or wants several AIs to check each other. Not for small direct edits: view or layout tweaks, wording or style changes, a typo or other trivial fix, a snippet, or questions about code. If you skip it for a code change, say why in one line."
---

# Team code: workflow `code`

This skill is the coding process. Roles, vendor choice, CLI calls and logging come from the **team-core** skill (sibling folder `../team-core/`): read its `SKILL.md` first and follow it. Steps, levels and conditions are in `../team-core/workflows/code.json`; show them with `kit.py plan code --level <XS|S|M|L|XL> --lead <you>`.

Why non-interactive: a print/exec call ends with an exit code and a result file, so there is no screen-scraping or status guessing. Nothing is committed by any agent.

## Process rules specific to coding

- When you start this workflow without being asked, say so in one line (level and why) so the user can stop it. Pick the level from `code.json`; if the task turns out to be a small direct edit, leave the workflow and just do it.
- Business decisions always belong to the user. From size S the `grill` step comes **before** the spec: the `grilling` skill, one question at a time, each with a recommended answer (S: 1 to 3 questions; from M until nothing is open). The engine refuses tests and code until `decisions.md` holds a real answer. In XS, list the defaults you chose in the plan so the user can object. The approved `spec.md` is the only gate; after it, phase B (tests -> code -> review) runs without stops, except a business question the spec does not answer or the engine's stop (exit 1, or 11 at the rework limit).
- **Size:** when unsure between two sizes, take the smaller one, except that a high-risk change is always L or above. High-risk means it changes how money is calculated or recorded, who can access what (including letting one company see or change another's data), or existing records. Multi-company alone is not a reason for L: a small fix such as a missing company filter in one place is sized by scope, with a test for the other company. Only reading or displaying such data (including filtering or summing recorded amounts) is sized by scope, unless users would see sensitive data the project owner has not approved: then L. Judge the effect, not the topic. If a risk or a business question shows up on the way, move up: run only the steps the new size adds, keep what is done. The approval gate exists from M up; in XS and S, one "ok" on the plan (S: with its short spec) is enough.
- **Rework rounds** cost as much as the first round, so keep them few and small. The engine allows 1 for XS, S and M, and 2 for L and XL (`rework` in `code.json`); after that `kit.py run` exits 11.
  - Wait for the full suite, the review and the security review (when it runs), then fix everything in one round. Only blocker and major findings or red tests start a round; put minor ones in the report.
  - The coder adds a regression test for each finding; do not call the test writer again, unless a test itself is wrong.
  - The second review gets the findings and the diff since the first review, not the whole change. Repeat the security review only if it had a finding or the fix touches what it covers.
  - Limit reached: if what is left is small (about 30 lines), its cause is known and it is not high-risk (see Size), fix it yourself, record it with `kit.py log ... --step code`, and have another vendor review that diff. Otherwise stop and ask the user: fix the spec, split the task, or one more round. Use `--approved` on the code step only after they agree to that round.
- Tiny UI tweaks (a label, a colour, spacing) do not need this workflow: do them directly. UI-heavy work (several screens, a new layout): run `coder` with `--vendor agy --reason "multi-screen UI"`; this is an assumption to check against `kit.py report` data, and agy has no permission flags, so review its diff closely.
- **Cheap checks first:** `kit.py lint`, green, `kit.py mutate`, then the AI steps; the engine refuses green and reviews without a lint run on the current files. Lint finds Ruff, Flake8 or ESLint by itself; for others give `--cmd "<linter> {files}"`. `NO LINT`: go on, and ask in the report whether to add one. Do not call `test_breaker` or a reviewer while tests are red or surviving changes are open.
- **Surviving changes** from `mutate`: add the missing test yourself in a new test (existing lines stay locked), run green and mutate again. Use `explain` only when the change truly makes no difference, and say why in terms of behaviour. Never lower `--max` to get past it.
- **Every new test has a reason** in its docstring: `AC3`, `Actor: ...`, `Bug: ...` or `Mutant: ...`. Lint names the ones without.
- **Same kind of finding a second time** (in this task or an earlier one): propose a lint rule for it to the user. Never add a rule on your own.
- **test_breaker** gets the spec, the diff scope, the test files, `mutation.json` and the narrow test command (plus how to start the app, if it can run here). When it reports FAIL, its tests are the red tests of the next rework round, together with the findings that are already known. Then call it again, telling it this is the second round. It counts toward the same rework limit.
- TDD at every level: a failing test exists before the fix. In XS and S the coder writes the test first and records its red output; the reviewer checks it. Test-only tasks (covering existing code) expect green.
- Tests already written by QA (a commit to cherry-pick): they are the gate. Cherry-pick them into the worktree, confirm they are red, log the `tests` step as skipped with that reason.

## Workspace

- One git worktree + branch per task, from the repo's main dev branch. Never work in a checkout other people or services use. `--workdir` = the worktree.
- Task folder (`--task-dir`): `plans/<project>/<task>/` inside the worktree. Keep it out of what you bring back.
- Read the repo's `AGENTS.md`/`CLAUDE.md` before creating the worktree: test command, test-environment rules (e.g. a container that only mounts some paths).
- Framework-specific setup (e.g. Odoo conf and fast test flags) is in the stack's `## lead` notes, printed by `kit.py plan ... --workdir <W>`; the engine detects the stack from the workdir.
- Workers do not run the full suite; you do, through `kit.py check code red|green` so the result is recorded (a full run can take minutes). Give them the narrow test command in the context.

## Bring back and report

- Check line endings: `git diff <base> | cat -A | grep '^[-+]'` must not flip `^M` on lines the worker did not mean to change (workers drop CR in CRLF files).
- In the worktree `git add -A <paths>` (workers create files at any step), then `git diff --cached --binary <base>` -> in the main checkout `git apply --check` -> `git apply`; confirm with `diff -rq` between the two module folders, run the test command there, `git add` the changed paths. Do not commit unless the user says so.
- Once the main checkout is green, remove the worktree, its branch and the per-task conf (`git worktree remove --force`, `git branch -D`, `rm`).
- Close the item in the module's PLAN/README if the repo uses them.
- Report: level, the `kit.py ready` answer with its reasons, the `kit.py report` output unchanged (tokens, time and cost per run), test result, review and security verdicts with findings, what is staged, what is left. The user wants time and cost at the end of every run.

## Limits (known, 2026-12-18)

- Never use `--no-verify` on any commit, even a throwaway gate commit in the worktree.
- Model names and CLI flags change: when a call fails on them, fix `../team-core/vendors.json` (check `agy models` and the CLIs' `--help`), not this file.
