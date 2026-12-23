---
name: grilling
description: "Interview the user one question at a time to stress-test a plan, spec or decision before work starts, each question with a recommended answer. Use when the user says grill me, challenge my plan, poke holes, stress-test this, or when a workflow step (e.g. team-code's grill step) needs open business questions settled."
---

# Grilling

Turn a fuzzy plan into decisions the user has explicitly made.

## Before the first question

1. Read the request, the code, the docs. Never ask what you can find out.
2. Go through every area; each ends as **known** (say where), **asked** or **default**: goal and who uses it; out of scope; who may do or see what, and who must be refused; existing data and behaviour that changes; what happens when it goes wrong; how the user will judge it; rollout and undo.
3. Rank the open points by the cost of a wrong guess, most expensive first.
4. A default only when it is easy to reverse and touches no money, permissions, existing data, scope or what users see. "I would guess X" is a reason to ask with X as the recommendation.

## Asking

- **One question per message**, with a recommended answer and one line of why, so the user can reply "ok".
- 2 to 4 concrete options when there are any. No yes/no question that hides a choice.
- An answer that conflicts with an earlier one or with the code: say so, ask which wins. One that opens a new point: add it, rank again.
- Challenge weak reasoning with evidence.

## Stopping

Stop when every point has an answer or a default the user accepted, or the user says stop. The list decides, not a number. A workflow may set a range (`team-code` size S: 1 to 3 questions): ask the most expensive ones; if more are open, the task is bigger than its size. Nothing open but an answer is needed: ask about the assumption that would cost most if wrong.

## Output

`decisions.md` in the task folder, only answers the user really gave. Show the defaults so the user can veto them in one pass.

```markdown
## Asked
| # | Question | Recommended | User's answer (their words) |
|---|---|---|---|

## Defaults
- <area>: <default> (why it is safe)

## After critique
(only when a workflow asks again after a review of the spec: the same table, or "None: <why>")
```
