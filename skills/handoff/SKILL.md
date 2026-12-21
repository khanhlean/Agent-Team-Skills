---
name: handoff
description: "Write a compact handoff so another session, agent or person can continue the work without re-discovering anything: goal, current state, evidence, what was tried, decisions, next step. Use when the user says handoff, hand over, wrap up, save progress, continue later, context is getting long, or when you are stuck and must stop."
---

# Handoff

Write for a reader who has none of your context and will act on the note immediately.

## Gather

- Goal and definition of done, as agreed with the user.
- What changed: branch, commits, files, systems touched. Run `git status` and `git log` rather than recalling.
- Evidence: commands run and their results (test summary lines, error messages, numbers). Do not paraphrase errors; quote them.
- What was tried and failed, and why it failed: this is what saves the next reader the most time.

## Write

Save it where the user keeps notes (their instructions may say where), otherwise `HANDOFF.md` in the working folder, and show the path.

```markdown
# Handoff: <task> (<date>)

**Goal:** … **Done when:** …
**Status:** completed | in progress | blocked | unverified — one line why.

## State
- Branch / commit: …
- Changed: …
- Environment notes (services running, data seeded, flags): …

## Evidence
- `<command>` → <result>

## Tried
- <approach> → <why it failed / what it ruled out>

## Decisions
- <decision> — <reason> (who decided)

## Hypotheses
- Most likely: … because …

## Next step
One concrete action under 5 minutes to resume.

## Needs a decision
Question, options, proposed default.
```

## Rules

- Separate facts, assumptions and guesses. Mark anything not verified as **unverified**.
- No secrets, tokens or personal data in the note.
- Short beats complete: link to logs and files rather than pasting them.
