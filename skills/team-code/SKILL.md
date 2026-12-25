---
name: team-code
description: "Default process for code changes that alter behaviour, even in one file, run through a cross-vendor agent team (spec, critique, tests, code, review) with the current agent as lead. Use it on your own, without being asked and before exploring or editing the code, when the user asks for, or approves mid-conversation with a short reply, a new feature, module, endpoint or integration, a fix or change to business logic, a refactor across several files, or a change to how data, permissions or money work (\"thêm tính năng\", \"viết module\", \"sửa logic\", \"bắt đầu code\", \"implement\", \"build\"). Also when the user says \"qua đội agent\", \"pipeline\", \"S/M/L\" or wants several AIs to check each other. Not for small direct edits: view or layout tweaks, wording or style changes, a typo or other trivial fix, a snippet, or questions about code. If you skip it for a code change, say why in one line."
---

# Team code: workflow `code`

Read `../team-core/SKILL.md` first: it says how to run a workflow. This file adds what is special to code. `kit.py plan code` prints the steps of a size and the stack's notes.

Started without being asked: say so in one line (size and why). If it turns out to be a small direct edit, leave the workflow and just do it.

## Size

`kit.py plan` prints what each size covers. Unsure between two: the smaller one. **High-risk is always L or above**: it changes how money is calculated or recorded, who can access what (letting one company see another's data included), or existing records. Judge the effect, not the topic: only reading or displaying such data is sized by scope, unless users would see sensitive data the owner has not approved (then L). A missing company filter in one place is sized by scope, with a test for the other company. A risk or question that shows up later: move up and run only the steps the new size adds.

## Ask first

- **From S, ask before you write the spec**, with the `grilling` skill: one question at a time, each with a recommended answer. S: 1 to 3 questions. From M: until nothing is open. L and XL: again after the critique. XS: list your defaults in the plan.
- Business decisions belong to the user. Put only real answers in `decisions.md`; the engine refuses tests and code without one.
- S: one ok covers plan, defaults and spec. From M the user approves `spec.md`. After that, run to the end without stops, except for a business question the spec does not answer, exit 1 or exit 11.

## Test and check

- A failing test exists before the code. At XS and S the coder writes it and records its red output.
- Every new test says why it exists: `AC3`, `Actor: ...`, `Bug: ...` or `Mutant: ...`. No test that only repeats the code.
- **Cheap checks first:** `kit.py checks code --cmd "<full test command>" --narrow "<narrow one>"` runs lint, the tests, `verify` and `mutate`, and stops at the first failure. Repeat it (no arguments needed) after every change. No AI review until it passes.
- A change no test noticed: add a test that fails for it. `kit.py explain --mutant <id> --reason` only when it truly makes no difference. Never lower `--max`.
- `NO LINT` or `NO VERIFY`: go on, say so in the report, and ask whether to add one.
- `test_breaker` gets the spec, the diff scope, the test files, `mutation.json`, the narrow test command and how to start the app. Its failing tests are the red tests of the next round.

## Rework

`run` goes on in the session of the worker that did the step before: give it only the findings and the new diff, it still knows the spec and the files. A new one starts by itself after two resumed coder rounds, for reviews at XL, and after a failure or a change of vendor; `--new` forces it. A new one also gets the brief of the first round. Wait for tests, review and security, then fix everything at once (XS to M: one round, L and XL: two): blocker and major findings only, minor ones go in the report. The coder adds a regression test per finding. The second review and `test_breaker` get the findings and the new diff, not the whole change. Same kind of finding a second time: propose a lint rule; the user decides. **Limit reached (exit 11):** [docs/cases.md](docs/cases.md).

## Finish

1. `kit.py ready code --task-dir <T>`.
2. `kit.py bring-back --task-dir <T>` stages the change in the main checkout; run the tests there. Exit 11: work there is not committed or not pushed, maybe another workflow's. Show the user the list and wait for the answer; `--approved` only after a yes. Or push the branch when the user wants a PR. Commit only when the user says so, never with `--no-verify`.
3. Only when those tests pass: `kit.py cleanup --task-dir <T>` removes the worktree. It refuses while work exists only there; `--drop-ignored` only after you looked at the files it names.
4. Report: size, the answer of `ready` with its reasons, test result, verdicts and findings, what is staged, what is left, and the `kit.py report` table.

Before `start` in a repo you do not know, tests already written by QA, UI-heavy work, a worktree some service cannot read: [docs/cases.md](docs/cases.md).
