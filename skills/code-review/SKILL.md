---
name: code-review
description: "Review a diff, branch or pull request for correctness, security, design and fit with the spec and the repo's own conventions, and return prioritised, actionable findings. Use when the user asks to review code, a PR, a branch, changes since a commit, or 'check my work' before merging."
---

# Code review

The goal is fewer bugs in production and code the next person can change safely, not a list of opinions.

## Gather context first

1. Get the exact diff: `git diff <base>...HEAD` (ask for the base if unclear; default to the merge-base with the main branch).
2. Read what the change is supposed to do: the issue, spec, PR description or commit messages. No stated intent → summarise what you think it does and say so.
3. Read the repo's rules: `AGENTS.md`, `CLAUDE.md`, `CONTRIBUTING.md`, linters, existing patterns near the change. Review against *this* repo's conventions, not your preferences.
4. Open the surrounding code, not only the changed lines. Many bugs sit in what the diff did not touch: callers, other branches of a condition, migrations.

## Check, in this order

1. **Spec fit**: does it do what was asked, all of it, and nothing extra that was not asked?
2. **Correctness**: edge cases (empty, null, boundaries, concurrency, time zones, retries), error handling, data migrations, backwards compatibility.
3. **Security**: input validation, injection (SQL, shell, template), authz on every new entry point, secrets in code or logs, unsafe deserialisation.
4. **Tests**: does a test fail without this change? Are the edge cases above covered? Are tests testing behaviour, not implementation?
5. **Design**: does the change put logic in the right place; is it simpler than it could be; does it duplicate something that exists?
6. **Readability**: names, dead code, comments that explain *why*.

Run the tests and linters if you can; say whether you did.

## Findings

Each finding: `file:line` · severity · what is wrong · a concrete failure scenario (input → wrong result) · suggested fix.

Severity:
- **Blocker**: wrong result, data loss, security hole, broken build.
- **Should fix**: likely bug or maintenance trap.
- **Nit**: style or taste. Keep these few; label them so they can be ignored.

Verify every blocker before reporting it: re-read the code path, or write a quick test. Drop findings you cannot back with a scenario. Say plainly what is good, briefly.

## Verdict

One line: **approve**, **approve with fixes** (list), or **request changes** (blockers). Then the findings, most severe first.
