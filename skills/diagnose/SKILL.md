---
name: diagnose
description: "Find the root cause of a bug, crash, flaky test or performance regression with a disciplined loop: reproduce, measure, hypothesise, isolate, prove, then lock it with a regression test. Use when the user says debug, diagnose, why is this failing, it broke, it's slow, error 500, flaky, or pastes a stack trace. For a live production incident affecting many users, use team-ops."
---

# Diagnose

A bug is understood when you can turn it on and off at will. Until then, every fix is a guess.

## 1. Reproduce

- Get the exact symptom: error text, stack trace, input, environment, version, since when, how often.
- Build the **smallest reliable reproduction**: one command, one test, one request. Write it down as a script or failing test.
- Cannot reproduce: collect more evidence (logs around the timestamp, config, data that triggered it) before touching code. Intermittent: run it N times and record the failure rate; that number is your baseline.
- Performance: measure first (timing, profiler, query plan). Record the baseline number and the target.

## 2. Bound the search

- What changed? `git log`/`git bisect` between the last good and first bad version, dependency upgrades, config, data, infrastructure.
- Where does good become bad? Read the stack trace bottom-up to the first frame in *our* code. Add logging or assertions at boundaries and halve the space.

## 3. Hypothesise and test, one at a time

Keep a short log:

| # | Hypothesis | Prediction if true | Test | Result |
|---|---|---|---|---|

- Each hypothesis must predict something you can check cheaply. Rank by likelihood × cheapness.
- Change one variable per experiment. Revert experiments that did not confirm.
- Evidence beats intuition: a hypothesis is confirmed only when the prediction came true and the reproduction flips.

## 4. Prove the root cause

State it in one sentence: *"X happens because Y, when Z."* Then check it explains **every** symptom, including the ones that looked unrelated. If it does not, you found a cause, not the root cause.

## 5. Fix and lock

1. Turn the reproduction into a regression test; see it fail (use the `tdd` skill).
2. Apply the smallest fix that addresses the root cause, not the symptom.
3. Test green; run the related suite. For performance: re-measure against the baseline.
4. Search for the same pattern elsewhere in the codebase.

## Stop rules

- Same error after two real fix attempts, or three failed experiments in a row without new information: stop and hand over (goal, evidence, hypotheses tried, what is ruled out, next experiment).
- Never "fix" by catching and ignoring the exception, skipping the test, or editing the expected value.

## Report

Symptom → root cause (one sentence) → fix → proof (test name, before/after numbers) → prevention (test, alert, guard) → related spots checked.
