# Extending team-core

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

## Step and workflow fields

`levels`, `always_levels`, `when` (which sizes and diffs), `needs` and `sections` (files a lead step must leave, and headings that must be filled), `answers` (answered questions `decisions.md` must hold), `check` (`red`, `lint`, `green`, `verify`, `mutation`), `fresh` (the review must match the final files), `resume` (a repeated run goes on in the last worker's session: `max` rounds per session, `new_levels` that always start new; needs `session` in `vendors.json`); on the workflow: `rework`, `floor`, `auto_merge`, `test_reasons`.

## What lives where (to extend, edit only that file)

| Want | Edit |
|---|---|
| New role / change a role's prompt or rules | `roles/<role>.md` (frontmatter + prompt body) |
| CLI changed flags or model, add a vendor | `vendors.json` (`cmd` and `effort`, and the same model in `delegate` for EK Code) |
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
