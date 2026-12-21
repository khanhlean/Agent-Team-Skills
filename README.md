# leaderboard branch

Data only, no code. Score rows written by `kit.py score` / `kit.py blind` (`scores/<machine>.jsonl`, one file per machine, hashes only, no task content) and the table CI builds from them (`leaderboard.json`).

Kept off `main` so machines and CI can push here directly while `main` stays protected (PR + green CI).

Setup on a machine (once):

```bash
git -C ~/Agent-Team-Skills fetch origin leaderboard
git -C ~/Agent-Team-Skills worktree add ~/.team-core/data leaderboard
export TEAM_CORE_DATA=~/.team-core/data   # add to your shell profile
```

After scoring: `git -C ~/.team-core/data pull --rebase && git -C ~/.team-core/data add scores && git -C ~/.team-core/data commit -m "scores: <machine>" && git -C ~/.team-core/data push`.
