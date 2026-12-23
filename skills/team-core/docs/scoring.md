# Scores, leaderboard, blind comparison

Every machine reads one settled table, `leaderboard.json` in `$TEAM_CORE_DATA`. Never read `scores/` to choose a vendor: it is raw history, only CI aggregates it.

- **Blind first.** A role with `must_differ_from` is a judge: never tell it who wrote the work. `kit.py run` refuses a context that names a vendor or model (`policy.json` `scoring.blind_terms` + vendor ids). Strip the names, do not work around the check.
- **Record** after a judged step, when the result can be checked (tests, the user's verdict): `kit.py score --workflow <wf> --step <s> --role <judged role> --stack <x|none> --level <L> --subject-vendor <who did the work> --subject-model <exact model> --judge-vendor <who judged> --judge-model <model> --task-file <spec> --outcome pass|fail|error --scores correctness=N,completeness=N,format=N [--seconds S --cost-usd C]`. Scores 1–5. `outcome` is the objective result (tests pass, command works); `error` = infrastructure failure, not counted. A row holds no task content, only a hash. Then commit and push `scores/<machine>.jsonl` in `$TEAM_CORE_DATA` (a worktree of the repo's `leaderboard` branch; one file per machine, no conflicts): `git pull --rebase`, add, commit, push. Never commit scores to `main`.
- **Rules** (`policy.json` `scoring`): value = 60% outcome + 40% judge, ×5; weight halves every 60 days; `confirmed` needs 10 samples from 2 machines; a newer model of the same vendor makes older rows `stale`; self-judged rows are dropped.
- **Cross-scoring several AIs on one task** (`kit.py blind`): run the same task through each vendor (e.g. `kit.py run --role coder --vendor X --reason "blind"`, one task dir each, copy each output to a file), check each objectively (tests), then `kit.py blind --task-dir <new T> --workflow <wf> --step <s> --role <role that produced them> --stack <x|none> --level <L> --task-file <spec> --candidate <vendor>:<model>=<file>:pass|fail|error ... [--judges claude,agy]`. The engine shuffles them into `blind/A.md, B.md...`, keeps the map in its state dir, has every usable vendor (role `blind_judge`) score every candidate except its own vendor's, writes the score rows, and only then prints the map. Do not read the candidates and form your own ranking before it runs: you are not a judge. A candidate that names a vendor or model is refused: strip the name.
- **CI** (workflow `leaderboard` on the `leaderboard` branch) rebuilds `leaderboard.json` when scores are pushed there. `main` holds code only and is protected. `kit.py plan` prints `leaderboard goi y` per step when a row is confirmed. It is a hint: change a role's `prefer`/`prefer_why` only with the user's approval.

## Judge panel

Several vendors grade each eval answer pass or fail; disagreements go to a person.

- `kit.py panel --task-dir <T> --results <jsonl> --rubric <file> [--modes <json>] [--system-vendor <v>]`: judges come from vendors other than the system under test. Writes `panel/votes.jsonl` and `panel/human_queue.md`.
- `kit.py agree --task-dir <T> --labels <jsonl>`: compares the judges with the human labels. Only then may a category leave mode `human`.
