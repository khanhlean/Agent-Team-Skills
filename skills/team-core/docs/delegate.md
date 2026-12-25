# Workers as subagents in EK Code

A worker started by `kit.py run` is a plain command to EK Code: no card in the Subagents graph, no thread, no stop button. With `--delegate` the engine does everything except starting it, and you start it with `delegate_task`.

1. `kit.py run <workflow> <step> --task-dir <T> --context <file> --delegate`. All gates before a run apply. Exit 13 prints one line `DELEGATE: {...}`, or `CONTINUE: {...}` when the last worker of the step goes on in its thread.
2. Call `delegate_task` with exactly that JSON; for `CONTINUE`, `ek_thread_send`. Do not change the vendor, model or effort: the engine chose them so that nobody reviews their own work. Never use `target.auto`: it picks the vendor again. Two accounts for the same `driverKind` in `orchestrator_capabilities`: ask the user once which this repo may use. If only one, add its `providerInstanceId` to `target` every time, also for the main account: without it EK Code takes your thread's account, then the main one, then the other. If both, leave it out.
3. End your turn. EK Code wakes you when the worker has ended. Do not poll.
4. `kit.py finish --task-dir <T> --step <step> --ref <taskId> --thread <childThreadId>`: without `--thread` the next round starts a new worker. It checks the result, verdict, tests and edited files, and logs the run. The exit codes mean the same as for `run`.

- The worker was stopped or failed, or `delegate_task` refused the call: `kit.py finish ... --failed "<why>"`, then rerun: the next attempt goes to a new worker on the next vendor, which is told about unfinished edits. If the tool does not work here at all, leave `--delegate` out. After the last attempt `run` asks first (exit 11).
- Until `finish`, the engine refuses `checks`, `check`, `lint`, `verify`, `mutate`, `ready`, `bring-back`, `cleanup` and a second run of that step, also from another task folder on the same worktree. Independent steps may run beside it (review and security); a role that must differ from it waits.
- A single role: the same, with `--step <role>` in `finish`.
- `blind` and `panel` still start the CLIs themselves.

What changes compared with a CLI run:

- Tokens, cost and the model come from the transcript the worker's own CLI keeps on this machine, found by the call id in the task (`transcripts` in `vendors.json`). Pass the task on unchanged. Only numbers and the model name are read.
- The same transcript shows which AI did the work. Another vendor than the engine asked for: `finish` refuses (exit 12). No transcript, for example a worker on another machine: no tokens, and `ready` leaves it to a person. The effort is not checked.
- The worker has your thread's permission mode. Claude's tool limit for read-only roles does not apply; edits in the worktree are still caught by `finish`, edits elsewhere are not.
- The minutes in the report run until `finish`, so they include waiting. The time limit in `policy.json` does not apply: the user or you stop the worker.
