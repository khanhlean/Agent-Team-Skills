---
name: team-core
description: "Shared role library and engine for running work through other AI CLIs (agy, codex, claude). Use when a workflow skill (e.g. team-code) says to run a workflow, when the user asks to have one role (security_reviewer, debugger, architect_reviewer...) look at something, or before writing a spec for a large or unclear task (several modules, unclear order or handoffs): call role planner, or on its own during a live incident (server, service, job, deploy or backup broken; \"sự cố\", \"sập\", \"lỗi 500\") when the root cause is still unclear after a first look, or impact is high and a restart/rollback is about to be proposed: call role incident_responder. Also to compare several AIs on the same task without bias (\"chấm ẩn danh\", \"chấm chéo\", \"AI nào làm tốt hơn\"): kit.py blind, role blind_judge. Also to grade eval answers with several vendors and route disagreements to a human (nhiều AI chấm, đồng thuận, hiệu chuẩn judge): kit.py panel and kit.py agree, role eval_judge."
---

# team-core

You are the **lead**. You talk with the user, decide what goes into each context, run `scripts/kit.py`, read result files, run tests yourself and report. Workers never talk to the user.

Paths below are relative to this skill's folder. Run the engine with `python scripts/kit.py ...` (`python3` on Linux).

## Workflows and their skills

| Skill | Workflow | Gate (how correctness is checked) |
|---|---|---|
| team-code | `code` | Tests (TDD) |
| team-ops | `ops` | Runbook with rollback, user approval, real verify signal |
| team-ai | `ai` | Eval on a golden set, holdout numbers |
| team-data | `data` | Reconciliation against the source of truth |
| team-audit | `audit` | Read-only findings verified by the lead; changes nothing |
| team-doc | `doc` | Reader-view critique, sourced facts, user approval |

A new team only when the gate differs from all of these. End-user support (printer, one PC) is the separate `helpdesk` skill, not a team.

## What lives where (to extend, edit only that file)

| Want | Edit |
|---|---|
| New role / change a role's prompt or rules | `roles/<role>.md` (frontmatter + prompt body) |
| CLI changed flags or model, add a vendor | `vendors.json` |
| New process (ops, audit...) | `workflows/<name>.json`, plus a thin skill `skills/team-<name>/` that runs it (naming: `team-code` runs `workflows/code.json`) |
| Framework knowledge (Odoo, Django...) | `stacks/<name>.json` (`detect` globs, extra `when` per role) + `stacks/<name>.md` (`## all`, `## <role>`, `## lead`) |
| Retry count, timeout | `policy.json` |

Extend by stack first. Add a new role only when it needs different access, a different output shape, or a different vendor rule (e.g. `incident_responder`: timeline + root cause, not a review). Domain knowledge (Docker, nginx, Postgres...) is a stack, not a new role: `security_reviewer` + `stacks/docker` beats a `docker-security` role.

After any edit: `python scripts/kit.py validate` and `python -m unittest discover -s scripts`. CI runs both.

Three layers of knowledge, never mixed: **role** = the expert's lens (framework-neutral), **stack** = knowledge of a framework (the engine detects every matching stack from the workdir, e.g. `odoo,linux`, ignoring venv/node_modules/hidden folders, and adds `## all` + `## <role>` to the prompt, and its extra `when` patterns to steps that already have diff conditions), **repo AGENTS.md** = knowledge of one repo (you put it in the context).

Role frontmatter: `access` (read-only | write-tests | write-code), `vendors` (allowed, in fallback order), `prefer`, `prefer_why` (one line: why this vendor; update from `kit.py report` data), `must_differ_from` (role ids whose vendor, from this task's log, is excluded; `lead` = your own vendor), `inline: true` (you may do it yourself), `verdict: true` (must end with a `VERDICT:` line that the engine reads).

## Two layers of decision

1. **Which steps run**: the workflow decides (level + `when`). You never add or drop a step on your own. A step with `when.ask_user`: if its question applies, ask the user; if it does not, log it as skipped with the reason.
2. **Which vendor runs a step**: the engine picks (`prefer`, then fallback when the CLI is missing or fails), enforcing `must_differ_from`. You may override with `--vendor X --reason "..."`; the engine still refuses a vendor that breaks the rule. When no other vendor is usable (CLI missing or failing) and `policy.json` has `same_vendor_fallback: true`, the engine falls back to the blocked vendor through a fresh CLI call (clean context, like a subagent), tried after every other vendor, logged `diversity: same-vendor`; `kit.py report` warns. Say it in your report: the check was independent of your context but not of the model's blind spots. A same-vendor reviewer gets the same facts-only context; never pass it your reasoning.

## Shared scores and leaderboard

Every machine reads one settled table, `leaderboard.json` in `$TEAM_CORE_DATA`. Never read `scores/` to choose a vendor: it is raw history, only CI aggregates it.

- **Blind first.** A role with `must_differ_from` is a judge: never tell it who wrote the work. `kit.py run` refuses a context that names a vendor or model (`policy.json` `scoring.blind_terms` + vendor ids). Strip the names, do not work around the check.
- **Record** after a judged step, when the result can be checked (tests, the user's verdict): `kit.py score --workflow <wf> --step <s> --role <judged role> --stack <x|none> --level <L> --subject-vendor <who did the work> --subject-model <exact model> --judge-vendor <who judged> --judge-model <model> --task-file <spec> --outcome pass|fail|error --scores correctness=N,completeness=N,format=N [--seconds S --cost-usd C]`. Scores 1–5. `outcome` is the objective result (tests pass, command works); `error` = infrastructure failure, not counted. A row holds no task content, only a hash. Then commit and push `scores/<machine>.jsonl` in `$TEAM_CORE_DATA` (a worktree of the repo's `leaderboard` branch; one file per machine, no conflicts): `git pull --rebase`, add, commit, push. Never commit scores to `main`.
- **Rules** (`policy.json` `scoring`): value = 60% outcome + 40% judge, ×5; weight halves every 60 days; `confirmed` needs 10 samples from 2 machines; a newer model of the same vendor makes older rows `stale`; self-judged rows are dropped.
- **Cross-scoring several AIs on one task** (`kit.py blind`): run the same task through each vendor (e.g. `kit.py run --role coder --vendor X --reason "blind"`, one task dir each, copy each output to a file), check each objectively (tests), then `kit.py blind --task-dir <new T> --workflow <wf> --step <s> --role <role that produced them> --stack <x|none> --level <L> --task-file <spec> --candidate <vendor>:<model>=<file>:pass|fail|error ... [--judges claude,agy]`. The engine shuffles them into `blind/A.md, B.md...`, keeps the map in its state dir, has every usable vendor (role `blind_judge`) score every candidate except its own vendor's, writes the score rows, and only then prints the map. Do not read the candidates and form your own ranking before it runs: you are not a judge. A candidate that names a vendor or model is refused: strip the name.
- **CI** (workflow `leaderboard` on the `leaderboard` branch) rebuilds `leaderboard.json` when scores are pushed there. `main` holds code only and is protected. `kit.py plan` prints `leaderboard goi y` per step when a row is confirmed. It is a hint: change a role's `prefer`/`prefer_why` only with the user's approval.

## Where task folders go

Task folders that do not belong in a repo live under `${TEAM_CORE_TASKS:-~/.team-core/tasks}/<workflow>/...`. Always pass an absolute `--task-dir`; never create task folders relative to the current directory, which is often the user's home.

## Running a workflow

1. `kit.py plan <workflow> --level <L> --lead <your vendor> --workdir <W>`: follow the printed `Lead notes` of the detected stack (use `--stack <x>[,<y>]|none` if detection is wrong, and pass the same `--stack` to every `run`); show the user the level, one-line reason and the step list; wait for "ok". When unsure between levels, pick the higher one, unless the workflow's own skill says otherwise (team-code and team-ai do).
2. For each step in order:
   - `lead` step: do it yourself. A `gate: user` step stops until the user approves.
   - `role` step: write a context file (facts only, below), then
     `kit.py run <workflow> <step> --level <L> --workdir <W> --task-dir <T> --context <file> --lead <you> [--base <ref>]`
     Run it in the background for long steps and wait for exit.
     Exit 0: read the `RESULT:` file. 10: skipped (level or diff condition), go on. 11: ask the user the printed question (a condition, or the rework limit); on yes re-run with `--approved`. 1: stop and hand over to the user. 2: config/argument error, fix it. 12: a gate failed; the printed reason says which (see Gates). Never work around it.
   - Doing a role step yourself (`inline: true` only): do it, then `kit.py log --task-dir <T> --workflow <wf> --step <s> --level <L> --vendor <you> --lead <you> --reason "..."`. The engine checks the rule here too.
   - Skipping a step for a reason the engine cannot see (e.g. tests already provided by QA): `kit.py log ... --status skip --reason "..."`. Skipping lint also needs `--workdir <W> --base <ref>` and covers only the files as they are then.
3. Steps whose `when` looks at the diff need `--base <ref>`; run them after the code exists.
4. End: `kit.py report --task-dir <T> --lang <vi|en>` (`vi` when the user writes Vietnamese) prints tokens, time and cost per run. Paste its output unchanged at the end of your final report, every time, also when the run stopped early: the user follows cost-effectiveness with it. If repeated rounds or failed attempts take more than about a third of the cost, add one line on the cause and how to avoid it next time (e.g. a clearer spec, a smaller size). `--details` adds reason, effort and diversity.

`--dry-run` prints the vendor order and exact commands without calling anything.

## Gates the engine enforces

These cost no AI call. They exist because a lead that grades itself, or a worker that ignores its prompt, used to pass unnoticed.

| Gate | What happens |
|---|---|
| Verdict | Roles with `verdict: true` end with `VERDICT: PASS`, `CONDITIONS` or `FAIL`. FAIL or no line: exit 12 |
| Questions | A lead step with `needs` blocks the steps after it until the files exist. `decisions.md` comes from the grilling skill: write only answers the user really gave. `answers: n` on a step: at least n answered questions |
| Lint | `kit.py lint <wf> --level <L> --workdir <W> --task-dir <T> --base <ref> [--cmd "<linter> {files}"]`: blocks problems on changed lines and new Python tests without a reason; older problems are only counted. Green and every review need it on the current files |
| Red and green | `kit.py check <wf> <step> --level <L> --workdir <W> --task-dir <T> --base <ref> --cmd "<test command>"` runs the tests and records the result. Your own word does not count. Green output that does not show how many tests ran goes to a person: use a command that prints the count |
| Test lock | Test files are locked at the red check or before the coder runs. Adding lines is fine; changing, deleting or skipping is not. Running the test writer again unlocks them. When you write the code yourself, run the red check first at every size |
| Access | A read-only role that changes the worktree, or a test writer that changes production code, exits 12. A role that judges by writing tests (`test_breaker`) may only add new ones. Do not edit the worktree while a role or `mutate` runs |
| Mutation | `kit.py mutate <wf> ... --base <ref> --cmd "<narrow test command>"` breaks the changed lines on purpose, one at a time (10 by default), and lists what no test noticed. Each needs a test that fails for it, or `kit.py explain --mutant <id> --reason`. In permission or money code a person still decides, as for timeouts, links and languages it cannot change. One run per worktree at a time; after an interrupted run the next command puts the file back, or stops if somebody edited it since. No AI call: it costs one test run per change. Python, plus files a stack has rules for |
| Actors | A `sections` entry on a step: the file needs that section (spec.md: Actors). With a stack that has `actor_tests`, a change whose new tests never run as a normal user goes to a person |
| Size | `floor` in the workflow and the stack: a diff that touches those things needs at least that size |

`kit.py ready <wf> --level <L> --workdir <W> --task-dir <T> --base <ref>` puts them together: 0 = every gate passed on the current files, 11 = passed but a person decides (sizes outside `auto_merge`, same-vendor review, a skipped check, a diff bigger than its size), 12 = do not merge, with the reasons. It never merges. An answer of 0 is not permission to merge: that is the user's rule to give.

What it cannot see: a missing check that nobody wrote down as an actor or an AC, a wrong reason given with `explain`, added lines that quietly disable a test, and a `decisions.md` that was made up.

## One role, no workflow

`kit.py run --role <role> --effort low|medium|high --workdir <W> --task-dir <T> --context <file> --lead <you>`. The user chose the role; you only shape the context. Same exit codes.

## Incident: when to call incident_responder yourself

You decide; no need to ask the user first (it is read-only). Call it when a live system (server, service, job, deploy, backup) is broken or degraded AND one of:
- after your own first pass the root cause is still unclear (2 hypotheses rejected, or none fits all the evidence);
- impact is high (production down, data at risk, many users or branches affected) and you are about to propose a restart, rollback or data fix: get the independent read first;
- the user asks for a second opinion.
Do not call it for a known cause with a known fix, or for a bug in code (that is `debugger`). To run the whole incident or an infra change (mitigation, runbook, review, approval, verify, post-mortem), use the **team-ops** skill (workflow `ops`).

How: collect evidence read-only first (the stack's `## incident_responder` notes list the usual commands), put logs, config and a timeline of facts in the context, never your hypothesis. `kit.py run --role incident_responder --effort high --workdir <repo or evidence folder> --task-dir <T> --context <file> --lead <you>`. Compare its root cause with yours; where they differ, collect the evidence it asks for under "Cần lấy thêm" (evidence needed; the role prompts currently use this Vietnamese heading) before acting. Recovery steps still follow the user's authorization rules: it proposes, the user approves.

## Context file (facts only)

The engine builds the prompt as role body + `## Task` (working directory, output file) + your context. Put in the context:
- What to look at: spec path, files and line ranges, short code excerpts, `git diff <base>` scope.
- Repo conventions it needs: test base class, a sample test file, known traps (from AGENTS.md or earlier steps).
- The narrow test command for its own red/green loop, if any.

Never put opinions in it: no suspected cause, no proposed fix, no "I think". Per role, also leave out: the critic and architect get no lead reasoning; the test writer gets no expected implementation; the coder gets no guess at the fix; reviewers get the spec, the diff and your real test result, never the coder's or test writer's reasoning.

## Always

- Verify yourself: run the test command after tests and after code; never trust a worker's "pass" alone.
- Workers run with weak or no sandbox (see `access_note` in `vendors.json`): limits are the working directory, role rules (no SSH, no production, no commit) and your diff check. Never give a worker a production config, database or credentials.
- The task folder (prompts, results) stays out of what you bring back to the main checkout. The engine log (`kit_log.jsonl`) and CLI stdout live outside it, in `~/.team-core/state/<hash>/` (`AI_SETUP_STATE` overrides; `task_dir.txt` names the task), so a judge reading the task folder cannot see which vendor did which step. Use `kit.py report` to read them.
