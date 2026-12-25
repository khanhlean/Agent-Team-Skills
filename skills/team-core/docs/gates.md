# The gates

These cost no AI call. They exist because a lead that grades itself, or a worker that ignores its prompt, used to pass unnoticed.

| Gate | What happens |
|---|---|
| Verdict | Roles with `verdict: true` end with `VERDICT: PASS`, `CONDITIONS` or `FAIL`. FAIL or no line: exit 12 |
| Questions | A lead step with `needs` blocks the steps after it until the files exist. `decisions.md` comes from the grilling skill: write only answers the user really gave. `answers: n` on a step: at least n answered questions |
| Lint | `kit.py lint <wf> --level <L> --workdir <W> --task-dir <T> --base <ref> [--cmd "<linter> {files}"]`: blocks problems on changed lines and new Python tests without a reason; older problems are only counted. Green and every review need it on the current files. A skip with a reason (also of `verify`) covers only the files of that moment |
| Red and green | `kit.py check <wf> <step> --level <L> --workdir <W> --task-dir <T> --base <ref> --cmd "<test command>"` runs the tests and records the result. Your own word does not count. Green output that does not show how many tests ran goes to a person: use a command that prints the count |
| Verify | `kit.py verify <wf> --task-dir <T>` runs `scripts/verify.py`, `verify.py`, `scripts/verify.sh` or `verify.sh` from the repo root (or `--cmd`). The script starts the real app in isolation, checks the spec and exits 0 only when nothing new is wrong. Its last output line goes into the answer of `ready`. No script: noted, not blocking |
| Test lock | Test files are locked at the red check or before the coder runs. Adding lines is fine; changing, deleting or skipping is not. Running the test writer again unlocks them. When you write the code yourself, run the red check first at every size |
| Access | A read-only role that changes the worktree, or a test writer that changes production code, exits 12. A role that judges by writing tests (`test_breaker`) may only add new ones. Do not edit the worktree while a role or `mutate` runs |
| Mutation | `kit.py mutate <wf> ... --base <ref> --cmd "<narrow test command>"` breaks the changed lines on purpose, one at a time (10 by default), and lists what no test noticed. Each needs a test that fails for it, or `kit.py explain --mutant <id> --reason`. In permission or money code a person still decides, as for timeouts, links and languages it cannot change. One run per worktree at a time; after an interrupted run the next command puts the file back, or stops if somebody edited it since. No AI call: it costs one test run per change. Python, plus files a stack has rules for |
| Actors | A `sections` entry on a step: the file needs that section (spec.md: Actors). With a stack that has `actor_tests`, a change whose new tests never run as a normal user goes to a person |
| Size | `floor` in the workflow and the stack: a diff that touches those things needs at least that size |

`kit.py ready <wf> --level <L> --workdir <W> --task-dir <T> --base <ref>` puts them together: 0 = every gate passed on the current files, 11 = passed but a person decides (sizes outside `auto_merge`, same-vendor review, a skipped check, a diff bigger than its size), 12 = do not merge, with the reasons. It never merges. An answer of 0 is not permission to merge: that is the user's rule to give.

What it cannot see: with `--delegate`, the effort a worker ran with, and edits outside the worktree; a missing check that nobody wrote down as an actor or an AC, a wrong reason given with `explain`, added lines that quietly disable a test, and a `decisions.md` that was made up.
