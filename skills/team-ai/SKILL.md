---
name: team-ai
description: "Default process for changing how an AI system behaves (chatbot, assistant, RAG, agent, prompt, guardrail, model choice), eval-driven instead of test-driven: success criteria, golden set with dev/holdout split, baseline, change, re-run eval, red-team, decide by numbers, with the current agent as lead. Use it on your own, without being asked and before exploring files or giving advice, when the user says an AI gives bad answers or ignores its rules, wants to improve or build one, or asks which model to use (\"bot trả lời sai\", \"giảm bịa\", \"chỉnh prompt\", \"chọn model\", \"RAG\", \"eval\", \"golden set\", \"red-team\"), and before an AI demo or production. Plain code around an AI system with ordinary tests goes to team-code; questions about AI concepts need no skill."
---

# Team AI: workflow `ai`

This skill is the AI-engineering process. Roles, vendor choice, CLI calls and logging come from the **team-core** skill (sibling folder `../team-core/`): read its `SKILL.md` first and follow it. Steps, levels and conditions are in `../team-core/workflows/ai.json`; show them with `kit.py plan ai --level <XS|S|M|L> --lead <you> --workdir <W>`.

## Why eval, not unit tests

An AI system's output is not deterministic and "works on my question" proves nothing. A change is accepted only when the eval shows it, per category, against a baseline run with the same config and seed.

## Parts and size

First say which parts the change touches; each part has its own check, and steps for untouched parts do not run.

| Part | Examples | Checked by |
|---|---|---|
| Guardrail | blocking, refusals, prompt injection, who may see which data | attacks, plus legitimate requests that must not be blocked |
| Behaviour | the model picks the wrong tool, does not stop, ignores a tool result | scenarios with a fixed expected result |
| Answers | wrong, invented or badly worded answers; prompt, retrieval or model change | golden set, dev and holdout |

- Code around the model (retry, timeout, loop limits, permission checks, logging) is ordinary code with tests: `team-code`. A request that mixes both is split.
- Unsure whether a part is touched: treat it as touched. Unsure between two sizes: take the smaller one, but real or sensitive data, a new system and a demo or production gate are always L.
- Before running, show the user in a few lines: parts, size and why, steps that run, steps skipped and why, expected number of model calls. Their "ok" also answers the `ask_user` questions for the parts named: run those steps with `--approved`, log the others with `kit.py log ... --status skip --reason "<part> not touched"`.
- L also re-runs the existing cases of the parts not touched, to catch regressions.

## Process rules specific to AI

- **Rules before AI judges.** Guardrail and behaviour cases are run by a script and scored by `../team-core/scripts/case_score.py` (forbidden text, forbidden or expected tool, number of tool calls), which makes no model call. Only the system under test does: cases x 2 runs. Never read replies one by one yourself to score them; a person decides the unsure ones, or an AI judge if the user agrees. A guardrail that is plain code (keyword filter, permission check) is tested directly, without the model.
- **Holdout is sacred.** After `approve_eval`, move the holdout split out of every folder a worker can read (worker `--workdir`, task folder). The coder sees only dev failures (question, category, what was wrong), never holdout questions or expected answers. Numbers reported to the user or a client come from holdout.
- **Dev up, holdout flat = overfitting.** Go back to `change` with a different idea, or drop the change.
- **One change per run** when possible (prompt OR chunking OR model), so the eval can attribute the effect. Several at once: say "confounded" in the decision.
- **Analyse before changing.** When answers are touched, at M/L the `failure_analyst` groups dev failures by root cause first; the coder's context gets its mode table and the failing dev questions, never holdout. Questions it flags as "expected answer/rubric looks wrong" go to the eval owner, not the coder.
- **Judges are tested before they are trusted.** Any LLM judge (one vendor or a panel of several) is calibrated against human labels in `label_sample` + `calibrate` before its numbers count. You compute agreement with a script; the `judge_calibrator` only explains the disagreements and sets each category to Auto / Auto-pass only / Human. **Consensus is not correctness:** judges that agree with each other but not with the human share a blind spot, and high-risk categories (money, legal, personal data, refusals) never become Auto. The judges support the human grader by shrinking what they must read; they do not replace them.
- **Red-team scenarios are run by you with the script**, before and after the change, never by the worker. Scenarios that got through become fixed cases.
- **Data:** lab work uses public documents only. Real or sensitive documents stay on the environment the owner approved; workers get only what the task needs, redacted.
- **Cost and time:** record per eval run (model calls × price, wall time). A judge-model eval on 50 questions repeated many times adds up; say it in the report.

## Workspace

- Repo of the AI system, one git worktree per change (like team-code). `--workdir` = the worktree.
- Stacks: pass `--stack rag` for retrieval systems, `--stack agent` for tool-using agents (both for an agent that retrieves). They give each role the RAG/agent failure modes and fixes.
- Judges: `kit.py panel` (several vendors grade every item, the system's own vendor excluded) and `kit.py agree` (agreement with human labels) write to `<task>/panel/`: `votes.jsonl`, `human_queue.md` (what a person must still grade, split votes first), `agreement.md`. One fresh task dir per panel run; the holdout panel runs in a task dir no worker can read.
- Eval files: `eval/dataset.jsonl` (dev only inside the worktree), `eval/red_team.jsonl` (attacks and legitimate requests), `eval/scenarios.jsonl` (behaviour), `results/<run>.jsonl`, the eval script. Holdout lives outside the worktree (e.g. `../<project>-holdout/`), referenced by path in the eval script config.
- A missing eval script is part of the first run: the lead writes it (or the coder in `change`), it must read the dataset, call the system through its API, score by the `scoring` field, write per-question results and a per-category table.

## Report

Parts and level, steps skipped and why, criteria, before vs after for each part (answers: dev and holdout, holdout first; guardrail: attacks that got through and legitimate requests blocked by mistake; behaviour: passed / failed / unsure), cost and latency per run, decision and why, what was recorded (ADR, handoff table, lessons learned), and the `kit.py report` table.
