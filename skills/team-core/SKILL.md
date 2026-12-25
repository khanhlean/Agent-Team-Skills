---
name: team-core
description: "Shared role library and engine for running work through other AI CLIs (agy, codex, claude). Use when a workflow skill (e.g. team-code) says to run a workflow, when the user asks to have one role (security_reviewer, debugger, architect_reviewer...) look at something, or before writing a spec for a large or unclear task (several modules, unclear order or handoffs): call role planner, or on its own during a live incident (server, service, job, deploy or backup broken; \"sự cố\", \"sập\", \"lỗi 500\") when the root cause is still unclear after a first look, or impact is high and a restart/rollback is about to be proposed: call role incident_responder. Also to compare several AIs on the same task without bias (\"chấm ẩn danh\", \"chấm chéo\", \"AI nào làm tốt hơn\"): kit.py blind, role blind_judge. Also to grade eval answers with several vendors and route disagreements to a human (nhiều AI chấm, đồng thuận, hiệu chuẩn judge): kit.py panel and kit.py agree, role eval_judge."
---

# team-core

You are the **lead**: you talk with the user, decide what goes into each context, run the engine, read result files and report. Workers never talk to the user.

Engine: `python scripts/kit.py` in this skill's folder (`python3` on Linux). It picks the vendor, enforces the gates, logs every run. `--dry-run` shows a call without making it.

## Running a workflow

1. `kit.py start <workflow> --level <L> --repo <R> --name <branch> --lead <you>` creates the worktree and the task folder and remembers them. After it, every command needs only `--task-dir <T>`. No code to change: skip `start`, use an absolute `--task-dir` under `~/.team-core/tasks/<workflow>/`, and pass `--level`, `--workdir`, `--lead` each time.
2. `kit.py plan <workflow> --task-dir <T>`: follow its `Lead notes` (stack guessed wrong: `--stack <x>`, and repeat it on every `run`); show the user the level, a one-line reason and the steps; wait for "ok". Unsure between two levels: the higher one, unless the workflow's skill says otherwise.
3. Take the steps in order. You never add or drop one on your own.
   - `lead` step: do it yourself. `gate: user`: stop until the user approves.
   - `role` step: write a context file, then `kit.py run <workflow> <step> --task-dir <T> --context <file>`. In the background when it is long; wait for the exit. In EK Code (you have a `delegate_task` tool): add `--delegate` to every `run`, see [docs/delegate.md](docs/delegate.md), so the user sees each worker.
   - Did a role step yourself (only roles with `inline: true`): `kit.py log --workflow <wf> --step <s> --task-dir <T> --vendor <you> --reason "..."`. Skipping one: the same with `--status skip`.
4. End: paste `kit.py report --task-dir <T> --lang <vi|en>` unchanged into the final report (`vi` when the user writes Vietnamese), also after an early stop. When repeated rounds or failed attempts took more than a third of the cost, add one line on the cause and how to avoid it.

| Exit | Meaning | Do |
|---|---|---|
| 0 | ok | read the `RESULT:` file |
| 1 | failed after all attempts | stop, hand over to the user |
| 2 | wrong argument or config | fix the call |
| 10 | the step does not apply | go on |
| 11 | a person decides | ask the printed question; on yes, rerun with `--approved` |
| 12 | a gate failed | fix the printed reason. **Never work around it** |
| 13 | `--delegate`: the worker is yours to start | pass the printed call to `delegate_task` (`DELEGATE:`) or `ek_thread_send` (`CONTINUE:`), then `kit.py finish` |

The engine refuses, among others: a FAIL verdict, a changed locked test, a read-only role that edited files, questions without real answers from the user, checks older than the files. `kit.py ready <workflow>` puts it all together: 0 every gate passed, 11 a person decides, 12 do not merge. 0 is not permission to merge; that is the user's to give.

## Context file

Facts only: spec path, files and line ranges, the diff scope, repo conventions (test base class, a sample test, traps from AGENTS.md), the narrow test command.

A resumed worker (the step ran before in this task) needs only what is new. `--dry-run` shows whether it will be resumed. A new one also gets the brief of the first round from the engine.

Never an opinion: no suspected cause, no proposed fix. The critic and architect get none of your reasoning, the test writer no expected implementation, the coder no guess at the fix, reviewers the spec, the diff and your real test result. Never name the vendor or model that did the work.

## One role, no workflow

`kit.py run --role <role> --effort <low|medium|high> --workdir <W> --task-dir <T> --context <file> --lead <you>`.

## Always

- Run the tests yourself, through the engine; a worker's "pass" is not a result.
- Workers have weak or no sandbox: never give one a production config, database or credentials, tell them no SSH, no production and no commits, and check the diff.
- `diversity: same-vendor` in the report: say that the check was not independent of the model's blind spots.
- Do not edit the worktree while a role or `mutate` runs.

## Read only when needed

| When | File |
|---|---|
| A live system is broken, or before proposing a restart, rollback or data fix | [docs/incident.md](docs/incident.md) |
| Comparing AIs, scores, leaderboard, judge panels | [docs/scoring.md](docs/scoring.md) |
| You run in EK Code and have `delegate_task` | [docs/delegate.md](docs/delegate.md) |
| Adding or changing a role, stack, vendor or workflow | [docs/extending.md](docs/extending.md) |
| A gate's reason is unclear, or what the gates cannot see | [docs/gates.md](docs/gates.md) |
