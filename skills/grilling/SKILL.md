---
name: grilling
description: "Interview the user one question at a time to stress-test a plan, spec or decision before work starts, each question with a recommended answer. Use when the user says grill me, challenge my plan, poke holes, stress-test this, or when a workflow step (e.g. team-code's grill step) needs open business questions settled."
---

# Grilling

Goal: turn a fuzzy plan into decisions the user has explicitly made, so nobody guesses later.

## Before the first question

1. Read what already exists: the request, the draft spec, the codebase, related docs. Never ask what you can find out yourself.
2. List the open points. Rank them by how much a wrong guess would cost (rework, data loss, a wrong promise to a customer) — most expensive first.
3. Go through every area below. Each one ends as **known** (say where you read it), **asked**, or **default**. An area you did not think about is the one that bites.
   - Goal, and who uses the result
   - What is out of scope
   - Who may do or see what, role by role, including who must be refused
   - Existing data and behaviour that will change
   - What happens when it goes wrong: bad input, a missing record, a failure half-way
   - How the user will judge that it is right
   - Rollout: who is affected, when, how to undo
4. Use a default only when it is easy to reverse and does not touch money, permissions, existing data, scope or what users see. Everything else is a question, even when you are fairly sure: "I would guess X" is a reason to ask with X as the recommendation, not to skip it.

## Asking

- **One question per message.** Wait for the answer before the next one. A wall of questions gets skimmed.
- Every question carries a **recommended answer** and one line of why, so the user can reply "ok".
- Offer 2–4 concrete options when the space is discrete. Avoid yes/no questions that hide a choice.
- When an answer conflicts with an earlier one, or with something in the code, say so and ask which wins.
- When an answer opens a new branch, push it onto the list; re-rank.
- Challenge weak reasoning with evidence. Do not agree just to move on.

## Stopping

Stop when every remaining point either has an answer or a stated default the user accepted, or when the user says stop. Never stop because you have asked "enough": the list decides, not a number. A workflow may set a range (`team-code` size S: 1 to 3 questions): ask the most expensive ones, and if more than that are open, say the task is bigger than its size. Nothing to ask is possible, but then the user still sees the defaults and confirms them; where the workflow needs an answer, ask about the assumption that would cost most if wrong.

## Output

Write `decisions.md` in the task folder (in a team workflow the engine refuses to go on without it), and carry the decisions into the spec:

```markdown
## Asked
| # | Question | Recommended | User's answer (their words) |
|---|---|---|---|

## Defaults
- <area>: <default chosen> (why it is safe)

## After critique
(only when a workflow asks again after a review of the spec: the same table, or "None: <why>")
```

Record only answers the user really gave. Show the Defaults list to the user so they can veto any of them in one pass.
