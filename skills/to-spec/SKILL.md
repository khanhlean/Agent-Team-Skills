---
name: to-spec
description: "Turn a vague request, ticket or conversation into a short, testable spec with numbered acceptance criteria, scope, non-goals and open questions, before any code is written. Use when the user says write a spec, plan this feature, turn this into requirements, PRD, acceptance criteria, or when a task is too unclear to start."
---

# To spec

A spec is good when two different engineers would build roughly the same thing from it, and a tester could check it without asking the author.

## Steps

1. **Collect** what exists: the request, linked tickets, chat history, the relevant code and data model. Note facts vs. assumptions.
2. **Find the decisions.** List what is unclear or could go two ways. Settle the expensive ones with the user using the `grilling` skill (one question at a time, each with a recommendation). Cheap ones: pick a sensible default and record it.
3. **Write** `spec.md` (or where the user keeps specs) with the template below. Keep it as short as the task allows: a small change may be ten lines.
4. **Self-check**: every acceptance criterion is observable and testable; every non-goal is something someone might reasonably assume is in scope; no solution detail is there unless it is a constraint.
5. **Hand back** for approval. The approved spec is the contract for implementation and review.

## Template

```markdown
# <Title>

## Problem
Who is affected, what hurts today, and how we know (evidence, numbers).

## Goal
One sentence: the outcome, not the implementation.

## Scope
- In: …
- Non-goals: …

## Acceptance criteria
1. Given <context>, when <action>, then <observable result>.
2. …
(Cover the main path, edge cases, errors, permissions.)

## Constraints
Performance, compatibility, security, data migration, deadlines.

## Decisions
| Decision | Choice | Why |

## Open questions
Each with an owner and a proposed default.
```

## Rules

- Acceptance criteria describe behaviour from the outside (user, API, data), never internal function names.
- Numbers instead of adjectives: "under 300 ms at p95", not "fast".
- Do not start implementation from a spec with open blocker questions.
