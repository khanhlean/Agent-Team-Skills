# Stack: Odoo

General Odoo knowledge. `## all` and `## <role>` are appended by the engine to the role's prompt; `## lead` is shown by `kit.py plan`. Anything specific to one repo (version, test command, container) belongs in that repo's AGENTS.md.

## all
- Odoo: version is in each module's `__manifest__.py` (`version`) and the repo's AGENTS.md; APIs differ between versions, check before using one.
- Models are extended with `_inherit`; overrides must call `super()` and keep its return value.
- Multi-company: records carry `company_id`; separation is enforced by record rules (`ir.rule`) and `check_company`, not by UI filters.
- Access: model rights in `security/ir.model.access.csv`, row-level rights in `ir.rule`, field/menu/view rights via `groups=`.

## test_writer
- Tests live in the module's `tests/` package, are imported in `tests/__init__.py`, use `TransactionCase` (or `HttpCase` for controllers/tours) and `@tagged('post_install', '-at_install')` unless the repo does otherwise.
- Build data with the ORM in `setUpClass`; for multi-company cases create a second company and a user restricted to it, then assert with `with_user(...)`.

## coder
- Prefer ORM over raw SQL; if SQL is needed, use parameters, never string formatting, and flush/invalidate the cache around it.
- A new model needs ACL lines in `ir.model.access.csv` (and record rules if it has `company_id`); new fields shown to users need their view entries.
- Do not edit data files marked `noupdate="1"` expecting the change to reach existing databases: that needs a migration script.

## code_reviewer
- Performance: `search`/`browse`/`read` inside loops, `mapped`/`filtered` on huge recordsets, `@api.depends` incomplete or too wide, stored computed fields on big tables (recompute cost on install/upgrade), missing `index=True` on fields used in domains.
- `sudo()` must be scoped to the smallest call and never wrap logic that uses user input.

## architect_reviewer
- `_inherit` (extend) vs `_inherits` (delegation) vs new model; impact on other modules inheriting the same model and their load order (`depends` in manifest).
- Existing data: new required fields need defaults or a migration (`migrations/<version>/pre|post-*.py`); `noupdate` data is not reloaded.
- Cron and queue jobs: transaction per batch, idempotent, safe to rerun after a crash.

## security_reviewer
- Every new model has `ir.model.access.csv` lines; no `base.group_user` full rights unless the spec says so; `ir.rule` for `company_id` models.
- `sudo()`, `with_user()`, `SUPERUSER_ID`: can a lower-privileged user reach it with their own input and see or change more than their rights allow?
- Controllers: `auth='public'`/`'none'`, `csrf=False`, `type='json'` routes taking record ids from the client without `check_access_rights`/`check_access_rule`.
- RPC: every public method (no leading `_`) on a model is callable over JSON-RPC/XML-RPC by any user with model access.
- QWeb: `t-raw` (old) or `Markup(...)` with user data = XSS; `safe_eval` with user-controlled expressions.

## debugger
- Reproduce in a test database only; useful flags: `--log-level=debug_sql`, `--log-handler=odoo.models:DEBUG`; `odoo shell` only against a test database.

## lead
- Per-task Odoo conf with `addons_path` pointing at the worktree, then `chgrp odoo <conf> && chmod 640 <conf>` (with 600 the container cannot read it and the worker silently falls back to another runtime). If a worker's report says it overrode the runtime (e.g. `ODOO_PYTHON`), treat its test result as unverified.
- Repos with `check.sh --no-update`: give workers that flag in the context for their red/green loop (skips the `-u` cascade, ~45s instead of ~2+ min) unless the change touches views, data, fields or security. Your own run is always the full one. Without `-u`, a module extended by others can show false errors (e.g. a NOT NULL field added by a dependent): compare with the full run before calling them real.
