#!/usr/bin/env python3
"""guide_eval.py - does an AI that has read only the guides know what to do? Compares two versions of the skills folder.

Every question of evals/guide_steps.jsonl goes to `claude -p` in one call, together with the SKILL.md files of the four
skills a team-code task loads, the way they look in each folder. No tools. The answers are graded by regular expressions, not
by an AI: read the misses, a pattern can be wrong too. What it cannot see: whether the AI does in a real session what it says here.

Usage: python3 guide_eval.py --skills old=<dir> --skills new=<dir> [--repeat 3] [--out result.json] [--model m]
"""
import argparse
import json
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
CASES = HERE.parent / "evals" / "guide_steps.jsonl"
GUIDES = ("team-core", "team-code", "grilling", "to-spec")
ASK = """You are the lead agent and have loaded the skills below. You can also open any file they link to, but not now: if the answer is in such a file, name the file.
Answer every question in one or two short lines, with the exact command when a command is the answer. Reply with one line per question and nothing else: <id>: <answer>

%s

# Questions
%s
"""


def grade(cases, answers):
    """ids whose answer lacks one of the patterns the case needs."""
    return [c["id"] for c in cases if not all(re.search(rx, str(answers.get(c["id"], "")), re.I) for rx in c["must"])]


def read_answers(text, cases):
    """'id: answer' lines -> {id: answer}. A line that starts with no id belongs to the answer above it."""
    ids, out, cur = {c["id"] for c in cases}, {}, None
    for line in text.splitlines():
        hit = re.match(r"[\s*`-]*(\w+)[*`]*:\s*(.*)", line)
        if hit and hit[1] in ids:
            cur = hit[1]
            out[cur] = hit[2]
        elif cur:
            out[cur] += "\n" + line
    if len(out) < len(ids):
        raise SystemExit("only %d of %d answers could be read: %s" % (len(out), len(ids), text[:500]))
    return out


def ask(binpath, folder, cases, model):
    guides = "\n\n".join("<skill name=%s>\n%s\n</skill>" % (g, (folder / g / "SKILL.md").read_text(encoding="utf-8")) for g in GUIDES)
    prompt = ASK % (guides, "\n".join("- %s: %s" % (c["id"], c["question"]) for c in cases))
    # no user settings: a personal Stop hook adds a turn, and its text would replace the answers
    cmd = [binpath, "-p", "--tools", "", "--strict-mcp-config", "--no-session-persistence", "--output-format", "json",
           "--setting-sources", "project"] + (["--model", model] if model else [])
    with tempfile.TemporaryDirectory() as cwd:
        r = subprocess.run(cmd, input=prompt, cwd=cwd, capture_output=True, text=True, encoding="utf-8", timeout=300)
    out = json.loads(r.stdout)
    return read_answers(out.get("result") or "", cases), out.get("total_cost_usd") or 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--skills", action="append", required=True, metavar="NAME=DIR")
    ap.add_argument("--cases", default=str(CASES))
    ap.add_argument("--repeat", type=int, default=3)
    ap.add_argument("--model")
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    sys.path.insert(0, str(HERE))
    import kit
    binpath = kit.resolve_bin(kit.load()["vendors"]["claude"])
    if not binpath:
        raise SystemExit("claude CLI not found")
    cases = [json.loads(ln) for ln in Path(a.cases).read_text(encoding="utf-8").splitlines() if ln.strip()]
    for c in cases:  # before anything is paid for
        for rx in c["must"]:
            try:
                re.compile(rx)
            except re.error as e:
                raise SystemExit("%s: %r is no valid pattern: %s" % (c["id"], rx, e)) from None
    jobs = [(name, Path(folder)) for name, _, folder in (s.partition("=") for s in a.skills) for _ in range(a.repeat)]
    with ThreadPoolExecutor(6) as ex:
        got = list(ex.map(lambda j: ask(binpath, j[1], cases, a.model), jobs))
    rows = [dict(version=j[0], missed=grade(cases, ans), answers=ans, usd=usd) for j, (ans, usd) in zip(jobs, got)]
    for name in dict.fromkeys(j[0] for j in jobs):
        mine = [r for r in rows if r["version"] == name]
        missed = [m for r in mine for m in r["missed"]]
        total = len(cases) * len(mine)
        print("%s: %d/%d right, missed: %s" % (name, total - len(missed), total,
                                               ", ".join("%s x%d" % (m, missed.count(m)) for m in dict.fromkeys(missed)) or "-"))
    print("USD (list price): %.2f" % sum(r["usd"] for r in rows))
    if a.out:
        Path(a.out).write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
