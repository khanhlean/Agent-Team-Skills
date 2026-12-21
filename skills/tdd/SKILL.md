---
name: tdd
description: "Test-driven development: write a failing test, make it pass with the smallest change, then refactor. Use when the user asks to build a feature or fix a bug test-first, mentions red-green-refactor, TDD, regression test, or when a workflow step (e.g. team-code) requires a failing test before the fix."
---

# TDD

A behaviour is not done until a test proved it was missing and now proves it exists.

## Loop

1. **Pick one behaviour.** The smallest observable slice: one input, one expected output or side effect. Name the test after the behaviour, not the function (`rejects_expired_token`, not `test_validate_2`).
2. **Red.** Write the test. Run it. It must fail, and fail *for the right reason* (the assertion, not an import error or a typo). Keep the failing output: it is evidence.
3. **Green.** Write the least code that passes. Hard-coding is allowed here; the next test will force the generalisation.
4. **Refactor.** With the bar green, remove duplication and improve names. Run the tests after each change. No new behaviour in this step.
5. Repeat until the spec's acceptance criteria are all covered by tests.

## Bugs

Reproduce the bug as a failing test first. Only then fix. The test stays as a regression guard.

## What to test

- Test through the public interface (API, CLI, model method, HTTP endpoint), not private helpers. Tests that mirror internals break on every refactor.
- Prefer integration-style tests at a seam that is fast and deterministic; mock only what is slow, paid, or non-deterministic (network, clock, third-party APIs).
- One reason to fail per test. Arrange / Act / Assert, visibly.
- Cover the edges the spec implies: empty, boundary, invalid input, permission denied.

## Never

- Edit an assertion to match wrong output, skip or delete a failing test, or catch-and-ignore an exception to go green. If you are stuck after two real fix attempts, stop and report: what fails, what you tried, your hypothesis.
- Claim green without running the suite. Report the exact command and its summary line.

## Report

Behaviours added (test names) · red output (one line each) · final test command and result · anything left untested and why.
