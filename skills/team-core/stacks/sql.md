# Stack: SQL and reporting

General knowledge for writing and reconciling report queries (SQL Server, PostgreSQL). Anything specific to one database (schema, sensitive tables, read-only accounts) belongs in the repo's AGENTS.md or the project's data notes.

## all
- Reports read production data: read-only account limited to the tables needed, no locks (`READ UNCOMMITTED`/`NOLOCK` on SQL Server, accepting dirty reads; say so where totals must be exact), heavy jobs outside working hours.
- Grain first: state what one row means before aggregating. Most wrong totals come from a 1-n join that multiplies rows.
- Dates: inclusive start, exclusive end (`>= start AND < next_day`), not `BETWEEN` on datetime; know the timezone and the period-closing rule.

## coder
- Views and queries: explicit column lists (no `SELECT *` in views), schema-qualified names, CTEs over nested subqueries for readability, comments on business rules (status filters, exclusions) with the definition id from the spec.
- Money: `DECIMAL`, never float; round once at the presentation layer, not per row.
- Parameters, never string-built SQL; no dynamic SQL unless the spec needs it.

## code_reviewer
- Join fan-out (1-n joins before `SUM`), lost rows (inner join where a left join is needed), `NULL` in `SUM`/`AVG`/comparisons, `COUNT(col)` vs `COUNT(*)`, status filters matching the definition (draft, cancelled, reversed).
- Performance: filters that disable indexes (functions on columns, implicit conversions), missing date filter on large tables, the execution plan for anything run on a schedule.

## data_reconciler
- Control totals from the most authoritative table (ledger or posted documents), not from another report or view built on the same logic.
- Usual traps: credit notes and returns, cancelled-then-reissued documents, multi-currency (rate date), multi-company, documents dated at period boundaries, rounding differences that add up.

## security_reviewer
- Report accounts with write rights or `db_owner`; `GRANT` to public roles; dynamic SQL from parameters; sensitive columns (salary, cost price, personal data) exposed to a broader audience than the source system allows.

## lead
- Run every worker-written query yourself, on the read-only account, and keep the result next to the query in the task folder. Mask sensitive values before putting results where workers read.
