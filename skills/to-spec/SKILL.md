---
name: to-spec
description: "Turn a vague request, ticket or conversation into a short, testable spec with numbered acceptance criteria, scope, non-goals and open questions, before any code is written. Use when the user says write a spec, plan this feature, turn this into requirements, PRD, acceptance criteria, or when a task is too unclear to start."
---

# To spec

Good when two engineers would build roughly the same thing from it, and a tester could check it without asking the author.

1. **Collect** the request, tickets, code and data model. Keep facts apart from assumptions.
2. **Settle** the expensive open points with the user first, using the `grilling` skill. Record a default for the cheap ones.
3. **Write** `spec.md`, as short as the task allows; ten lines can be enough.
4. **Check**: every criterion can be observed and tested from the outside (user, API, data); numbers, not adjectives; every non-goal is something a reader might assume is in; no solution detail unless it is a constraint.
5. **Hand back** for approval. No code while a blocking question is open.

```markdown
# <Title>
## Problem
Who, what hurts, how we know.
## Goal
One sentence: the outcome.
## Scope
- In: …
- Non-goals: …
## Actors
| Action | Who may | Who is refused | Whose records |
## Acceptance criteria
1. Given <context>, when <action>, then <observable result>. (main path, edges, errors, permissions)
## Constraints
Performance, compatibility, security, migration, deadline: only what applies.
## Decisions
| Decision | Choice | Why |
## Open questions
Each with an owner and a proposed default.
```
