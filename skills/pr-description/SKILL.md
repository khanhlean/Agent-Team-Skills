---
name: pr-description
description: "Write a pull request title and description from the actual diff and commits: why, what changed, how it was tested, risk and rollout, review guide. Use when the user asks to write or improve a PR description, open a PR, or summarise a branch for reviewers."
---

# PR description

Reviewers decide in the first three lines whether they understand the change. Write for them.

## Gather from the source, not memory

- `git log --oneline <base>..HEAD` and `git diff --stat <base>...HEAD`, then read the diff.
- The linked issue or spec, and the repo's PR template (`.github/pull_request_template.md`) if any. A template wins over the format below; fill every section.
- Test evidence: run the tests or take the latest real result. Never claim tests passed without a result.

## Title

Imperative, under ~70 characters, says the outcome: `Fix duplicate invoices when payment retries`, not `Update payment.py`. Follow the repo's convention (e.g. Conventional Commits) if it has one.

## Body

```markdown
## Why
The problem or goal in 1–3 sentences. Link the issue (Closes #123).

## What changed
- Behaviour-level bullets, most important first. Mention anything deleted or renamed.

## How to test
Steps or commands a reviewer can run, with expected results.
Evidence: `<command>` → <summary line>.

## Risk and rollout
Migrations, config or env changes, backwards compatibility, feature flags, rollback plan.

## Review guide
Where to start reading; what deserves the closest look; what is mechanical and can be skimmed.
```

## Rules

- Describe behaviour, not a file-by-file list; the diff already shows files.
- Screenshots or before/after numbers for UI or performance changes.
- Call out anything unverified or deliberately left out, with a follow-up issue if one exists.
- Keep it as long as the change needs: a one-line fix gets a short body.
