#!/usr/bin/env python3
"""install.py - copy the skills in this repo into every AI agent found on this machine.

  python install.py                 # dry run: show what would be copied
  python install.py --apply         # copy
  python install.py --apply --agent claude --only team-code,team-core,grilling,tdd

Skills are copied, not symlinked, so they work on every OS and survive deleting the clone.
A skill folder that already exists in the target is replaced. Standard library only (Python 3.8+).
"""
import argparse
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
TARGETS = {
    # agent: (folder that proves the agent is installed, skills folder)
    "claude": ("~/.claude", "~/.claude/skills"),
    "codex": ("~/.codex", "~/.codex/skills"),
    "antigravity": ("~/.gemini", "~/.gemini/config/skills"),
}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="copy for real (default: dry run)")
    ap.add_argument("--agent", choices=sorted(TARGETS), action="append", help="limit to these agents (repeatable)")
    ap.add_argument("--only", help="comma-separated skill names (default: all)")
    a = ap.parse_args(argv)

    skills = sorted(p.parent for p in (HERE / "skills").glob("*/SKILL.md"))
    if a.only:
        want = {s.strip() for s in a.only.split(",") if s.strip()}
        missing = want - {s.name for s in skills}
        if missing:
            print("ERROR: unknown skill(s): %s" % ", ".join(sorted(missing)))
            return 2
        skills = [s for s in skills if s.name in want]

    found = 0
    for agent in a.agent or sorted(TARGETS):
        detect, dest = (Path(p).expanduser() for p in TARGETS[agent])
        if not detect.is_dir():
            print("skip  %-12s not installed (%s missing)" % (agent, detect))
            continue
        found += 1
        for s in skills:
            target = dest / s.name
            print("%s %-12s %s -> %s" % ("copy " if a.apply else "would", agent, s.name, target))
            if a.apply:
                if target.exists():
                    shutil.rmtree(target)
                shutil.copytree(s, target, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    if not found:
        print("No supported agent found. Install Claude Code, Codex CLI or Antigravity first.")
        return 1
    if not a.apply:
        print("\nDry run. Re-run with --apply to copy.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
