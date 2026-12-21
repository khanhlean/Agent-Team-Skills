# Agent Team Skills

**Run software, ops, data, AI and documentation work through a team of AI agents from different vendors that check each other's work, with your current agent as the lead.**

Skills for [Claude Code](https://code.claude.com), [OpenAI Codex CLI](https://github.com/openai/codex) and Google Antigravity, written to the open [Agent Skills](https://agentskills.io) format. One agent leads and talks to you. The specialist roles (spec critic, test writer, coder, reviewer, security reviewer, auditor, red teamer…) run as **non-interactive CLI calls to a different vendor**, so no model ends up approving its own work.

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

## Skills

| Skill | What it does | Gate |
|---|---|---|
| [`team-code`](skills/team-code/SKILL.md) | Feature / bug through diagnose → spec → critique → grill → tests → code → review → security, sized S/M/L | Tests (TDD) |
| [`team-ops`](skills/team-ops/SKILL.md) | Infra change or live incident: evidence → diagnosis → runbook with rollback → review → approval → execute → verify | Real verify signal, user approval |
| [`team-ai`](skills/team-ai/SKILL.md) | Change a prompt, RAG pipeline, guardrail or model, driven by evals: golden set, dev/holdout split, baseline, red-team, multi-judge agreement | Holdout numbers |
| [`team-data`](skills/team-data/SKILL.md) | Reports, SQL views, dashboards, KPIs | Reconciliation against source of truth |
| [`team-audit`](skills/team-audit/SKILL.md) | Read-only security / backup / access / health review with a remediation plan | Lead-verified findings |
| [`team-doc`](skills/team-doc/SKILL.md) | Proposals, architecture docs, SOPs, handovers | Reader-view critique, sourced facts |
| [`team-harness`](skills/team-harness/SKILL.md) | Measure and improve how reliably agents trigger skills and follow rules | Trigger-rate eval |
| [`team-core`](skills/team-core/SKILL.md) | Shared engine: 20 roles, 7 workflows, 6 stacks, vendor routing, logging, blind scoring | — |
| [`grilling`](skills/grilling/SKILL.md) | One question at a time, each with a recommended answer, until the plan has no open decisions | — |
| [`tdd`](skills/tdd/SKILL.md) | Red → green → refactor, regression test first for bugs | — |
| [`helpdesk`](skills/helpdesk/SKILL.md) | Single-user IT support in plain language (printer, account, Wi-Fi), escalates to `team-ops` | — |

**Stacks** add framework knowledge to every role's prompt and are detected from the working directory: `odoo`, `linux`, `windows`, `sql`, `rag`, `agent`. To add one, drop in `stacks/<name>.json` and `stacks/<name>.md`; no code change is needed.

## Quick start

```bash
git clone https://github.com/khanhlean/Agent-Team-Skills.git
cd Agent-Team-Skills
python3 install.py            # dry run: shows which agents were found and what will be copied
python3 install.py --apply    # copy skills into ~/.claude/skills, ~/.codex/skills, ~/.gemini/config/skills
```

Use `python` instead of `python3` on Windows. To install only some skills, or only for one agent:
`python3 install.py --apply --agent claude --only team-core,team-code,grilling,tdd`.

Then, in Claude Code (or Codex / Antigravity):

```
> Run this through the agent team: add rate limiting to the /login endpoint
```

The lead loads `team-code` and runs `kit.py plan code --level M`. It shows you the steps, waits for your "ok", and then drives each one.

Check the engine without calling any AI:

```bash
python3 skills/team-core/scripts/kit.py validate
python3 skills/team-core/scripts/kit.py plan code --level L --lead claude
python3 -m unittest discover -s skills/team-core/scripts
```

## Compatibility

| Component | Version tested | Notes |
|---|---|---|
| Python | 3.9 and 3.13 in CI; 3.14 locally | Standard library only. Written to run on 3.8+ |
| OS | Linux, Windows, macOS (CI) | Developed on Linux; Windows paths supported in `vendors.json` |
| Claude Code | 2.1.353 | Lead and worker (`claude -p --output-format json`) |
| OpenAI Codex CLI | 0.179.0-alpha.5.1 | Worker (`codex exec`) |
| Google Antigravity CLI (`agy`) | 1.6.1 | Worker (`agy --print`). It has no permission flags, so its access is limited only by the role prompt plus the lead's diff review |

All three CLIs were last tested together on **2026-12-21**. You need **at least one** of them. With a single vendor, the engine falls back to a fresh-context call of the same vendor and labels the result `diversity: same-vendor` in the report. You get independent context, but not independent blind spots.

When a CLI changes its flags or model names, edit only [`skills/team-core/vendors.json`](skills/team-core/vendors.json). Model ids there are the ones used at the last test. Replace them with any model your account can access.

## How it works

```
skills/team-core/
  roles/<role>.md        expert lens: access level, allowed vendors, preferred vendor + why, must_differ_from
  workflows/<name>.json  ordered steps, S/M/L levels, conditions (paths, diff regex, ask_user), user gates
  stacks/<name>.json|md  framework knowledge, auto-detected from the workdir
  vendors.json           CLI adapters: binary lookup, argv template, access flags, effort mapping
  policy.json            retries, timeout, scoring rules
  scripts/kit.py         engine: validate | plan | run | log | report | score | blind | panel | agree | aggregate
  data/                  scores/<machine>.jsonl (hashes only, no task content) → leaderboard.json (built by CI)
```

- **Two layers of decision.** The workflow decides *which steps run*, from the level and the conditions. The engine decides *which vendor runs each step*: preferred vendor first, then fallback if a CLI is missing or fails, always respecting `must_differ_from`. The lead may override the vendor with a written reason, but it cannot break the independence rule.
- **Blind by construction.** `kit.py run` refuses to send a judge any context that names a vendor or model.
- **Exit codes:** `0` ok · `1` step failed after the allowed retries · `2` config/argument error · `10` skipped (condition false) · `11` needs user approval.

### Scores and leaderboard

After a judged step, `kit.py score` appends one row to `data/scores/<machine>.jsonl`. A row holds the role, vendor, model, outcome and 1–5 scores, plus a hash of the task (never its content). The machine id is a short hash. On push, CI runs `kit.py aggregate` and commits `data/leaderboard.json`:

- value = 60% objective outcome + 40% judge score, scaled to 5
- weights halve every 60 days; a newer model of the same vendor marks older rows `stale`
- a row is `confirmed` once it has 10 samples from at least 2 machines; self-judged rows are dropped

When you install with `install.py`, the skill folder is overwritten on the next install. To keep score history, point the engine at a durable folder, for example your clone of this repo:

```bash
export TEAM_CORE_DATA=~/Agent-Team-Skills/skills/team-core/data
export TEAM_CORE_MACHINE=my-laptop   # optional; hashed before it is written
```

## Extending

| Want | Edit |
|---|---|
| A new role or a prompt change | `skills/team-core/roles/<role>.md` |
| A new CLI, or new flags/model | `skills/team-core/vendors.json` |
| A new process | `skills/team-core/workflows/<name>.json` plus a thin `skills/team-<name>/SKILL.md` |
| Framework knowledge | `skills/team-core/stacks/<name>.json` + `.md` |

After any change, run `python3 scripts/check_skills.py`, `kit.py validate` and the unit tests. CI runs all three on Linux, Windows and macOS.

## Safety notes

- Workers with `write-code` access run with permission prompts bypassed inside the task's git worktree. Run them on a branch/worktree, never on a checkout other people or services use. Review the diff before you merge.
- Agents never commit, push or merge. The lead brings changes back, and you decide.
- `team-ops` and `team-audit` touch real systems only through the lead, and only after you approve the runbook.

## License

[MIT](LICENSE)
