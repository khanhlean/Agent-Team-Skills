# Agent Team Skills

**Run software, ops, data, AI and documentation work through a team of AI agents from different vendors that check each other's work, with your current agent as the lead.**

Daily engineering skills plus a cross-vendor agent team for [Claude Code](https://code.claude.com), [OpenAI Codex CLI](https://github.com/openai/codex) and Google Antigravity, written to the open [Agent Skills](https://agentskills.io) format. One agent leads and talks to you. The specialist roles (spec critic, test writer, coder, reviewer, security reviewer, auditor, red teamer…) run as **non-interactive CLI calls to a different vendor**, so no model ends up approving its own work.

```
you ──► lead agent (e.g. Claude Code) ──► kit.py ──┬─► codex exec   (coder)
                                                   ├─► agy --print  (code_reviewer, must differ from coder)
                                                   └─► claude -p    (security_reviewer)
                                         ◄── result files + exit codes + cost/time log
```

## Why

- **Cross-vendor review.** A reviewer from another vendor catches blind spots that a same-model reviewer shares. The engine enforces this (`must_differ_from`); it does not rely on the prompt asking nicely.
- **Each kind of work has its own gate.** Code is checked by tests, ops changes by a runbook with rollback, data by reconciliation, AI systems by an eval on a holdout set. One generic "review" step does not cover all of these.
- **Blind scoring and a shared leaderboard.** `kit.py blind` runs the same task through several vendors, anonymises the outputs as `A.md`, `B.md`… and has every other vendor judge them. Scores from every machine are aggregated by CI into `leaderboard.json`. Vendor choice is then based on data, not habit.
- **Deterministic orchestration.** Every worker call is a print/exec run with an exit code and a result file. Nothing scrapes a terminal or guesses whether a call is still running, and no worker commits.
- **Zero dependencies.** The engine is one Python file that uses only the standard library.

## Install

**Claude Code** (2.1.275 or later). This installs the plugin, which updates itself:

```
/plugin install agent-team-skills --marketplace khanhlean/Agent-Team-Skills
```

On older versions, or from a terminal:

```bash
claude plugin marketplace add khanhlean/Agent-Team-Skills
claude plugin install agent-team-skills@khanhlean
```

**Codex CLI, Antigravity, or a manual copy.** This copies the skills into every agent it finds on the machine:

```bash
git clone https://github.com/khanhlean/Agent-Team-Skills.git
cd Agent-Team-Skills
python3 install.py            # dry run: shows which agents were found and what will be copied
python3 install.py --apply    # copy into ~/.claude/skills, ~/.codex/skills, ~/.gemini/config/skills
```

On Windows, use `python` instead of `python3`. To install only some skills: `python3 install.py --apply --only diagnose,code-review,tdd`.
Choose one method per agent. If you install both the plugin and the copied skills, every skill appears twice.

The agent team (`team-*`) needs at least one AI CLI on `PATH`, and works best with two or three; see [Compatibility](#compatibility). The daily skills need nothing extra.

## Skills

### Daily: work with any single agent

| Skill | Use it when |
|---|---|
| [`diagnose`](skills/diagnose/SKILL.md) | Something is broken, flaky or slow. Reproduce, hypothesise, isolate, prove the root cause, lock it with a regression test |
| [`code-review`](skills/code-review/SKILL.md) | Review a diff, branch or PR against its spec and the repo's own conventions; findings come ranked and each one has a failure scenario |
| [`to-spec`](skills/to-spec/SKILL.md) | Turn a vague request into a short spec with numbered, testable acceptance criteria |
| [`grilling`](skills/grilling/SKILL.md) | Stress-test a plan: one question at a time, each with a recommended answer; defaults are shown, not hidden |
| [`tdd`](skills/tdd/SKILL.md) | Build or fix test-first: red → green → refactor |
| [`handoff`](skills/handoff/SKILL.md) | Stop now and let another session, agent or person continue without re-discovering anything |
| [`pr-description`](skills/pr-description/SKILL.md) | Write a PR title and body from the real diff and test evidence |
| [`helpdesk`](skills/helpdesk/SKILL.md) | Single-user IT support in plain language, using past fixes from your knowledge base |

### Team: cross-vendor agent workflows

| Skill | What it does | Gate |
|---|---|---|
| [`team-code`](skills/team-code/SKILL.md) | Feature / bug through diagnose → grill → spec → critique → tests → code → lint → verify → mutation → break → review → security, sized XS to XL | Tests (TDD), proven by mutation testing |
| [`team-ops`](skills/team-ops/SKILL.md) | Infra change or live incident: evidence → diagnosis → runbook with rollback → review → approval → execute → verify | Real verify signal, user approval |
| [`team-ai`](skills/team-ai/SKILL.md) | Change a prompt, RAG pipeline, guardrail or model, driven by evals for the parts it touches only: attacks and over-blocking for guardrails, scenarios for agent behaviour, golden set with holdout for answers; sized XS to L | Before/after numbers |
| [`team-data`](skills/team-data/SKILL.md) | Reports, SQL views, dashboards, KPIs | Reconciliation against source of truth |
| [`team-audit`](skills/team-audit/SKILL.md) | Read-only security / backup / access / health review with a remediation plan | Lead-verified findings |
| [`team-doc`](skills/team-doc/SKILL.md) | Proposals, architecture docs, SOPs, handovers | Reader-view critique, sourced facts |
| [`team-harness`](skills/team-harness/SKILL.md) | Measure and improve how reliably agents trigger skills and follow rules | Trigger-rate eval |
| [`team-core`](skills/team-core/SKILL.md) | Shared engine: 21 roles, 7 workflows, 6 stacks, vendor routing, logging, blind scoring | — |

**Stacks** add framework knowledge to every role's prompt and are detected from the working directory: `odoo`, `linux`, `windows`, `sql`, `rag`, `agent`. To add one, drop in `stacks/<name>.json` and `stacks/<name>.md`; no code change is needed.

## Try it

```
> diagnose: the nightly export job fails with "UnicodeDecodeError" since yesterday
> review my branch against main
> run this through the agent team: add rate limiting to the /login endpoint
```

The last one loads `team-code`. The lead runs `kit.py start` (own worktree and task folder), shows you the plan and waits for your "ok", then drives each step. `kit.py checks` runs everything that needs no AI, `bring-back` stages the result in your checkout and `cleanup` removes the worktree. The final report ends with tokens, time and cost per run, the lead's own share included when the lead is Claude Code (`kit.py report`), so you can see which step or repeated round the money went to.

`kit.py ready` then says whether every gate passed on the current files (recorded red and green runs, unchanged tests, deliberate faults caught by the tests, review verdicts, answered questions). It never merges.

Check the engine without calling any AI:

```bash
python3 skills/team-core/scripts/kit.py validate
python3 skills/team-core/scripts/kit.py plan code --level L --lead claude
python3 -m unittest discover -s skills/team-core/scripts
```

### Configuration

Most of it is optional. Put these in your `AGENTS.md`/`CLAUDE.md` or your environment:

| Setting | Where | Default |
|---|---|---|
| Helpdesk knowledge base | A line `Helpdesk knowledge base: <folder, wiki or MCP notes path>` in `AGENTS.md`/`CLAUDE.md` | Asks once; offers `helpdesk-notes.md` |
| Score history location | `TEAM_CORE_DATA=<dir>`: a worktree of the `leaderboard` branch | Inside the installed skill, which is overwritten on update |
| Machine label for scores | `TEAM_CORE_MACHINE=<name>` (hashed before writing) | Hostname + MAC, hashed |
| Per-task logs | `TEAM_CORE_STATE=<dir>` | `~/.team-core/state` |
| Task folders outside repos | `TEAM_CORE_TASKS=<dir>` | `~/.team-core/tasks` |
| Worktree of a task | `kit.py start --path <dir>` | `~/.team-core/worktrees/<repo>-<branch>` |
| CLI flags and models | `skills/team-core/vendors.json` | Models used at the last test |

## Compatibility

| Component | Version tested | Notes |
|---|---|---|
| Python | 3.10 and 3.13 on Linux, 3.13 on Windows in CI; 3.14 locally | Standard library only. 3.10+ supported |
| OS | Linux, Windows (CI); macOS not tested | Developed on Linux; Windows paths supported in `vendors.json` |
| Claude Code | 2.1.353 | Lead and worker (`claude -p --output-format json`) |
| OpenAI Codex CLI | 0.179.0-alpha.5.1 | Worker (`codex exec`) |
| Google Antigravity CLI (`agy`) | 1.6.1 | Worker (`agy --print`). It has no permission flags, so its access is limited only by the role prompt plus the lead's diff review |

All three CLIs were last tested together on **2026-12-21**. You need **at least one** of them. With a single vendor, the engine falls back to a fresh-context call of the same vendor and labels the result `diversity: same-vendor` in the report. You get independent context, but not independent blind spots.

When a CLI changes its flags or model names, edit only [`skills/team-core/vendors.json`](skills/team-core/vendors.json). Model ids there are the ones used at the last test. Replace them with any model your account can access.

## How it works

```
skills/team-core/
  roles/<role>.md        expert lens: access level, allowed vendors, preferred vendor + why, must_differ_from
  workflows/<name>.json  ordered steps, size levels (S/M/L; code: XS to XL; ai: XS to L), conditions (paths, diff regex, ask_user), levels that always run a conditional step, user gates
  stacks/<name>.json|md  framework knowledge, auto-detected from the workdir
  vendors.json           CLI adapters: binary lookup, argv template, access flags, effort mapping
  policy.json            retries, timeout, scoring rules
  scripts/kit.py         engine: validate | plan | run | log | report | score | blind | panel | agree | aggregate
  scripts/case_score.py  rule-based scoring of guardrail and behaviour cases, no model call
  data/                  empty fallback; real scores live on the `leaderboard` branch (see below)
```

- **Two layers of decision.** The workflow decides *which steps run*, from the level and the conditions. The engine decides *which vendor runs each step*: preferred vendor first, then fallback if a CLI is missing or fails, always respecting `must_differ_from`. The lead may override the vendor with a written reason, but it cannot break the independence rule.
- **Visible workers in EK Code.** `kit.py run --delegate` hands the prepared call to the lead's `delegate_task` tool, so each worker is a subagent the user can open and stop; `kit.py finish` then applies the same gates. See [docs/delegate.md](skills/team-core/docs/delegate.md).
- **Blind by construction.** `kit.py run` refuses to send a judge any context that names a vendor or model.
- **Exit codes:** `0` ok · `1` step failed after the allowed retries · `2` config/argument error · `10` skipped (condition false) · `11` needs user approval.

### Scores and leaderboard

Scores live on a separate **`leaderboard` branch** (data only), so machines and CI can push there while `main` stays protected. After a judged step, `kit.py score` appends one row to `scores/<machine>.jsonl` in `$TEAM_CORE_DATA`. A row holds the role, vendor, model, outcome and 1–5 scores, plus a hash of the task (never its content). The machine id is a short hash. When scores are pushed to that branch, its CI runs `kit.py aggregate` and commits `leaderboard.json`:

- value = 60% objective outcome + 40% judge score, scaled to 5
- weights halve every 60 days; a newer model of the same vendor marks older rows `stale`, unless the older model is still configured in `vendors.json`
- a row is `confirmed` once it has 10 samples from at least 2 machines; self-judged rows are dropped

Set up once per machine (installed skills are overwritten on update, so scores must live outside them):

```bash
git clone https://github.com/khanhlean/Agent-Team-Skills.git ~/Agent-Team-Skills   # skip if already cloned
git -C ~/Agent-Team-Skills worktree add ~/.team-core/data leaderboard
export TEAM_CORE_DATA=~/.team-core/data   # add to your shell profile
export TEAM_CORE_MACHINE=my-laptop        # optional; hashed before it is written
```

After scoring: `cd ~/.team-core/data && git pull --rebase && git add scores && git commit -m "scores" && git push`. On a fork, scores go to your fork's `leaderboard` branch.

## Extending

| Want | Edit |
|---|---|
| A new role or a prompt change | `skills/team-core/roles/<role>.md` |
| A new CLI, or new flags/model | `skills/team-core/vendors.json` |
| A new process | `skills/team-core/workflows/<name>.json` plus a thin `skills/team-<name>/SKILL.md` |
| Framework knowledge | `skills/team-core/stacks/<name>.json` + `.md` |

After any change, run `python3 scripts/check_skills.py`, `kit.py validate` and the unit tests. CI runs all three on Linux and Windows.

## Safety notes

- Workers with `write-code` access run with permission prompts bypassed inside the task's git worktree. Run them on a branch/worktree, never on a checkout other people or services use. Review the diff before you merge.
- Agents never commit, push or merge. The lead brings changes back, and you decide.
- `team-ops` and `team-audit` touch real systems only through the lead, and only after you approve the runbook.

## License

[MIT](LICENSE)
