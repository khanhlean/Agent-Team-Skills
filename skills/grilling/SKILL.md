---
name: grilling
description: "Interview the user one question at a time to stress-test a plan, spec or decision before work starts, each question with a recommended answer. Use when the user says grill me, challenge my plan, poke holes, stress-test this, or when a workflow step (e.g. team-code's grill step) needs open business questions settled."
---

# Grilling

Goal: turn a fuzzy plan into decisions the user has explicitly made, so nobody guesses later.

## Before the first question

1. Read what already exists: the request, the draft spec, the codebase, related docs. Never ask what you can find out yourself.
2. List the open points. Rank them by how much a wrong guess would cost (rework, data loss, a wrong promise to a customer) — most expensive first.
3. Drop points that have a safe conventional default; note the default instead of asking.

## Asking

- **One question per message.** Wait for the answer before the next one. A wall of questions gets skimmed.
- Every question carries a **recommended answer** and one line of why, so the user can reply "ok".
- Offer 2–4 concrete options when the space is discrete. Avoid yes/no questions that hide a choice.
- When an answer conflicts with an earlier one, or with something in the code, say so and ask which wins.
- When an answer opens a new branch, push it onto the list; re-rank.
- Challenge weak reasoning with evidence. Do not agree just to move on.

## Stopping

Stop when every remaining point either has an answer or a stated default the user accepted, or when the user says stop.

## Output

Write the outcome where the work will read it (the spec, or `decisions.md` in the task folder):

| # | Question | Decision | Why / source |
|---|---|---|---|

Then list the defaults you assumed without asking, so the user can veto any of them in one pass.
