# Special cases in team-code

## Rework limit reached (exit 11)
- Small rest (about 30 lines), known cause, not high-risk: fix it yourself, record it with `kit.py log ... --step code`, and have another vendor review that diff.
- Otherwise stop and ask the user: fix the spec, split the task, or one more round. Use `--approved` on the code step only after they agree to that round.
- Do not call the test writer again unless a test itself is wrong. Repeat the security review only if it had a finding or the fix touches what it covers.

## Tests already written by QA
They are the gate. Cherry-pick them into the worktree, confirm they are red with `kit.py check code red`, log the `tests` step as skipped with that reason. Test-only tasks (covering existing code) expect green.

## UI
- A label, a colour, spacing: no workflow, do it directly.
- Several screens or a new layout: run `coder` with `--vendor agy --reason "multi-screen UI"`. This is an assumption to check against `kit.py report`; agy has no permission flags, so review its diff closely.

## Workspace
- Read the repo's `AGENTS.md` or `CLAUDE.md` before `kit.py start`: test command, test environment, a container that only mounts some paths (`--path`), the branch to start from (`--from`).
- Never work in a checkout other people or services use.
- Framework setup (for example an Odoo conf and fast test flags) is in the lead notes `kit.py plan` prints. Remove a per-task conf at the end.
- Workers do not run the full suite. Give them the narrow command.
- `bring-back` warns about changed line endings: workers drop CR in CRLF files. Put them back unless the change was meant.

## Model names and flags
They change. When a call fails on them, fix `../../team-core/vendors.json` (see `agy models` and each CLI's `--help`).
