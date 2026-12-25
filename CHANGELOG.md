# Changelog

All notable changes. Versions follow [Semantic Versioning](https://semver.org); the plugin version in `.claude-plugin/` must match the top entry.

## [0.12.0] - 2026-12-25

### Added
- A worker that gets feedback goes on in its own session instead of a new one reading everything again: `code` for two rounds, then a new worker; `review`, `security` and `break` up to size L, always new at XL. Also with `--delegate` (exit 13 then prints `CONTINUE:` for `ek_thread_send`; give `finish` the `--thread`). `kit.py run --new` forces a new worker. A failure or another vendor starts a new one too.
- The next worker is told about the edits of one that stopped part way, for example when its quota ran out.
- `kit.py report` marks resumed runs, and counts only the tokens and cost of that round.

### Fixed
- A vendor whose failed attempt left edits behind could still be chosen to review them. It now counts as an author.
- A retry of a delegated step goes to a vendor that has not failed yet.

## [0.11.0] - 2026-12-24

### Added
- `kit.py run --delegate` and `kit.py finish`: in EK Code the workers run as subagents through `delegate_task`, so they show in the Subagents graph and can be opened and stopped. Same vendor choice, gates, log and report. Tokens, cost and the model are read from the transcript of the worker's CLI, which also shows that the right vendor did the work. Without the flag nothing changes. In `vendors.json`, `delegate` holds the provider, model and effort, `transcripts` where the CLI keeps its sessions.
- `kit.py plan` mentions it when the session runs in EK Code. New exit code 13: start the printed call.

## [0.10.2] - 2026-12-24

### Changed
- `kit.py start` makes the worktree in `~/.team-core/worktrees/<repo>-<branch>` instead of beside the repo, so it also works for a repo in a folder you cannot write to, such as `/opt`. `--path` still chooses another place, for example when a container only mounts the folder of the repo.

## [0.10.1] - 2026-12-24

### Changed
- `kit.py bring-back` asks first (exit 11) when the main checkout has uncommitted files or unpushed commits: another workflow may be running there. `--approved` counts only for the state the user was shown; anything that changes after that is asked again.

## [0.10.0] - 2026-12-23

### Added
- `kit.py start`: worktree, branch and task folder in one command. After it the other commands need only `--task-dir`.
- `kit.py checks`: lint, tests, verify and mutate in one go, cheapest first. The commands are remembered.
- `kit.py verify` and the step `verify` in `team-code`: runs the repo's own script against the real app. A repo without one goes on, with a note.
- `kit.py bring-back` stages the change in the main checkout, all of it or nothing. `kit.py cleanup` removes the worktree and refuses while work would be lost.
- `guide_eval.py`: asks an AI that has read only the guides what it would do in 30 situations, and compares two versions of the guides.
- `check_skills.py` checks that links in the guides point to files that exist.
- `kit.py report` shows tokens and cost of the lead's own work when the lead is Claude Code: per step it did itself, and one line for the rest. Read from the session's transcript on this machine (numbers, model and time only). `session_prices` in `vendors.json` holds the list prices.

### Changed
- The fingerprint of a change includes the executable bit and links, so records of a task that is under way count as outdated once after the update.
- The guides a `team-code` task reads went from about 5100 to about 2350 words. Scoring, extending, incidents, gate details and special cases are in `docs/` files, read only when needed. Descriptions are unchanged, so triggering is too.

## [0.9.0] - 2026-12-23

### Added
- `kit.py lint`: blocks linter problems on changed lines and only counts older ones. Finds Ruff, Flake8 and ESLint; any other linter through `--cmd`. A repo without a linter goes on, with a note to ask the user. No AI call.
- Every new Python test needs a reason (criterion, actor, past bug or mutant) in its docstring or a comment. `kit.py lint` and `kit.py ready` name the ones without. Other languages: the reviewer checks.
- `answers` on a question step: the number of answered questions `decisions.md` must hold. `test_reasons` on a workflow.

### Changed
- `team-code` asks before it writes the spec, from size S (1 to 3 questions) up. L and XL ask again after the critique. Tests and code do not start without a real answer.
- Green and every review need a passing lint run on the current files.
- A test that only repeats the code is a major finding.
- A second finding of the same kind: the lead proposes a lint rule, the user decides.

## [0.8.1] - 2026-12-23

### Added
- `trigger_eval.py`: a case may have `turns` (earlier messages in the same session) and `files` (sample code in a Git repo). Only the last turn is scored. Eight new cases where the user approves work, or asks a follow-up, mid-conversation.

### Changed
- `team-code` description: also covers a short approval mid-conversation and one-file changes, and asks for a one-line reason when the skill is skipped.
- `team-code` sizes follow the effect of a change, not its topic. Multi-company alone no longer means L; reading or displaying money, permission or company data is sized by scope. The automatic floor is unchanged.
- `code_reviewer`: a major finding names a situation that can happen with the project's real data. Access, data-leak and data-loss findings are never lowered for this.

## [0.8.0] - 2026-12-23

### Added
- `kit.py mutate`: breaks the changed lines on purpose, one at a time, and lists what no test noticed. Python, plus Odoo access rights, record rules and `groups`. `kit.py explain` records why a surviving change does not matter. No AI call.
- An Actors section in the spec from M up: who may do what and who must be refused. A change whose new tests never run as a normal user goes to a person (Odoo).
- Role `test_breaker`: writes new failing tests against finished code. Always at L and XL, at M only when the diff is risky, never at XS and S.
- `test_writer` tests every actor, allowed and refused, and picks at most two special techniques by risk: property-based, differential, metamorphic.
- `sections` on a step; `actor_tests`, `mutations` and `no_mutation` on a stack.

### Fixed
- Odoo 20 keeps access rights in `ir.access.csv`; the security review now starts for it too.

### Changed
- `debugger` prefers codex, so the diagnosis and the fix come from different vendors.
- `architect_reviewer` also runs at L when the change touches the data model, existing data or an integration.
- A test command that times out is stopped together with the processes it started.

## [0.7.0] - 2026-12-23

### Added
- Gates enforced by the engine, without any extra AI call. `kit.py run` exits 12 when a reviewer says FAIL or gives no verdict, when the coder changes a locked test, when a read-only role edits files, or when the questions for the user were not answered.
- `kit.py check`: runs the red and green test commands itself and records the result.
- `kit.py ready`: says whether a change passed every gate on its current files, needs a person, or must not merge. It never merges.
- `verdict` on a role; `needs`, `check` and `fresh` on a step; `floor` and `auto_merge` on a workflow; `floor` on a stack.
- A question step from M up in `team-ops`, `team-ai`, `team-audit`, `team-doc` and `team-harness`. Before this, only `team-code` used the grilling skill.

### Changed
- `grilling` goes through a fixed list of areas, uses a default only for reversible points outside money, permissions, data, scope and what users see, and always shows the defaults.
- `code_reviewer` reads new untracked tests, which `git diff` does not show.

## [0.6.0] - 2026-12-22

### Added
- Limit on rework rounds in `team-code`: 1 for XS, S and M, 2 for L and XL. Past the limit the engine stops and asks; the lead may only finish small, low-risk leftovers itself. Before this, only failed CLI calls were limited.
- `rework` on a workflow (step and maximum per level).

### Changed
- A rework round fixes all findings at once, the coder writes its regression tests, and the second review covers only the new diff.

## [0.5.0] - 2026-12-22

### Added
- `kit.py report` shows, for every run, new input, input read from cache, output, minutes and USD, then the most expensive run, the share per vendor, and what repeated rounds and failed attempts cost. `--lang vi` prints it in Vietnamese; `--details` adds the previous columns.
- The engine saves token usage for all three CLIs. `codex` now runs with `--json`, the only mode that separates cached input.
- `usage_fields` and `price_per_mtok` in `vendors.json`; USD is computed from list prices when the CLI reports no cost.

## [0.4.0] - 2026-12-22

### Changed
- `team-code` has five sizes, XS to XL. The old S is now XS; the new S adds a short spec without a separate test writer; the old L is split into L (spec critique) and XL (plus architecture review). Security review always runs at L and XL.
- `team-ai` has four sizes, XS to L, and runs only the checks for the parts a change touches: guardrail, agent behaviour or answers. A guardrail change no longer needs a golden set or judge calibration. Attacks now run before and after the change, together with legitimate requests that must not be blocked. L adds a security review.
- `team-code` and `team-ai` take the smaller size when unsure, except for money, permissions and sensitive data.
- Score rows recorded before this version keep their old size names.

### Added
- `case_score.py`: scores guardrail and behaviour cases by rules, without a model call; undecided cases go to a person.
- `always_levels` on a workflow step: the levels at which a conditional step always runs.

## [0.3.1] - 2026-12-22

### Changed
- `team-code` starts on its own for new features, business-logic changes and multi-file work, instead of only when the user names the agent team; small view, wording and one-line edits stay direct. It announces the level and reason in one line when it starts unasked.
- `team-ai` starts on its own when the user reports bad AI answers, wants to improve an AI system or asks which model to use.

### Added
- Trigger cases for sizeable features and for small edits that must not start a workflow.

## [0.3.0] - 2026-12-22

### Changed
- Default vendors follow each model's strengths in public benchmarks: `claude` for `coder` and `debugger`; `codex` for `code_reviewer`, `test_writer`, `eval_designer` and `change_reviewer`; `agy` for security, red-team, incident, audit, document and judge-calibration roles.
- `claude` runs at low effort for low and medium levels, and high at high: low scores within 1.5 points of medium on Terminal-Bench 4.1.
- `codex` runs GPT-6.3 Astra with medium reasoning at low and medium effort, and high reasoning at high effort; Astra at low reasoning scores far lower. `claude` is pinned to `claude-opus-5-6` instead of the `opus` alias, so scores of different versions no longer mix.
- Leaderboard: every model configured in `vendors.json` counts as current; only models no longer configured can become `stale`.

### Added
- Reasoning effort is capped at `high`: the engine refuses a `vendors.json` that uses a level listed in `blocked_effort_words` (`policy.json`).

### Fixed
- Unit tests no longer write fake score rows into the directory set by `TEAM_CORE_DATA`.

## [0.2.0] - 2026-12-21

### Changed
- Scores and `leaderboard.json` moved to a data-only `leaderboard` branch, rebuilt by that branch's own workflow; `main` holds code only and can stay protected.
- Task folders outside repos go under `TEAM_CORE_TASKS` (default `~/.team-core/tasks`), never relative to the current directory.

## [0.1.0] - 2026-12-21

### Added
- Daily skills: `diagnose`, `code-review`, `to-spec`, `tdd`, `grilling`, `handoff`, `pr-description`.
- Agent team: `team-code`, `team-ops`, `team-ai`, `team-data`, `team-audit`, `team-doc`, `team-harness` on the `team-core` engine (20 roles, 7 workflows, 6 stacks), blind cross-vendor scoring and CI-built leaderboard.
- `helpdesk` for single-user IT support; knowledge base location is configurable.
- Installable as a Claude Code plugin (`.claude-plugin/`), plus `install.py` for Codex and Antigravity.
- CI: skill frontmatter, plugin manifest, engine config and unit tests on Linux, Windows and macOS.
