#!/usr/bin/env python3
"""trigger_eval.py - measure how often the AI triggers the right skill on its own for a realistic request.

Each case: a prompt as a user would type it + a list of accepted skills (empty = no skill should be called).
Runs `claude -p` headless in a temporary directory with only read-only tools + Skill, no MCP servers loaded
(cannot send mail or touch external systems) and no session persistence; the process is stopped as soon as
the first Skill call appears, or after --max-calls other tool calls. Only the FIRST skill called counts.

Outcomes: hit | miss (no skill called) | wrong (another skill called) | not_loaded (expected skill is not in
the list Claude Code loaded: broken frontmatter, not synced) | false_trigger | correct_none | error.

Limitations (state them in reports): Bash/Edit/MCP are removed for safety, so the context is narrower than a
real session; the model may lean slightly towards Skill because it cannot do the work itself. Before/after
comparisons under the same configuration are still fair.

Usage: python3 trigger_eval.py --out <dir> [--cases f.jsonl] [--repeat 1] [--jobs 4] [--only id1,id2] [--model m]
"""
import argparse
import json
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_CASES = HERE.parent / "evals" / "skill_trigger.jsonl"
SAFE_TOOLS = "Skill,Read,Grep,Glob"


def parse_stream(lines):
    """stream-json from claude -p -> loaded skills, tool calls (name, skill), skills called, cost."""
    out = {"loaded": None, "calls": [], "skills": [], "cost_usd": None}
    for line in lines:
        try:
            e = json.loads(line)
        except (ValueError, TypeError):
            continue
        if e.get("type") == "system" and e.get("subtype") == "init":
            out["loaded"] = list(e.get("skills") or [])
        elif e.get("type") == "assistant":
            for c in (e.get("message") or {}).get("content") or []:
                if c.get("type") == "tool_use":
                    skill = (c.get("input") or {}).get("skill") if c.get("name") == "Skill" else None
                    out["calls"].append((c.get("name"), skill))
                    if skill:
                        out["skills"].append(skill)
        elif e.get("type") == "result":
            out["cost_usd"] = e.get("total_cost_usd")
    return out


def score(expect, skills, loaded=None):
    first = skills[0] if skills else None
    if not expect:
        return "correct_none" if first is None else "false_trigger"
    if first in expect:
        return "hit"
    if loaded is not None and not any(x in loaded for x in expect):
        return "not_loaded"
    return "miss" if first is None else "wrong"


def summarize(rows):
    by, pos, hits, neg, false = {}, 0, 0, 0, 0
    for r in rows:
        if r["expect"]:
            b = by.setdefault(r["expect"][0], {"n": 0, "hit": 0, "miss": 0, "wrong": 0, "not_loaded": 0, "errors": 0})
            if r["outcome"] == "error":
                b["errors"] += 1
                continue
            b["n"] += 1
            b[r["outcome"]] += 1
            pos += 1
            hits += r["outcome"] == "hit"
        elif r["outcome"] != "error":
            neg += 1
            false += r["outcome"] == "false_trigger"
    return {"by_skill": by, "overall": {"positives": pos, "trigger_rate": hits / pos if pos else None,
                                        "negatives": neg, "false_trigger_rate": false / neg if neg else None}}


def read_cases(path):
    return [json.loads(l) for l in Path(path).read_text(encoding="utf-8").splitlines() if l.strip()]


def check_cases(rows):
    ids = set()
    for r in rows:
        if not r.get("id") or not str(r.get("prompt", "")).strip() or not isinstance(r.get("expect"), list):
            raise ValueError("invalid case (needs id, prompt, and expect as a list): %s" % json.dumps(r, ensure_ascii=False)[:80])
        if r["id"] in ids:
            raise ValueError("duplicate id: %s" % r["id"])
        ids.add(r["id"])
    return rows


def claude_bin():
    sys.path.insert(0, str(HERE))
    import kit
    cfg = kit.load()
    b = kit.resolve_bin(cfg["vendors"]["claude"])
    if not b:
        raise SystemExit("claude CLI not found")
    return b


def run_case(binpath, case, run, a):
    cmd = [binpath, "-p", case["prompt"], "--output-format", "stream-json", "--verbose", "--tools", a.tools,
           "--strict-mcp-config", "--no-session-persistence"]
    if a.model:
        cmd += ["--model", a.model]
    lines, start, err = [], time.time(), None
    with tempfile.TemporaryDirectory() as cwd:
        try:
            p = subprocess.Popen(cmd, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                 stderr=subprocess.DEVNULL, text=True, encoding="utf-8")
            for line in p.stdout:
                lines.append(line)
                parsed = parse_stream([line])
                if parsed["skills"] or len(parse_stream(lines)["calls"]) >= a.max_calls:
                    break  # decision made: stop to save tokens
                if time.time() - start > a.timeout:
                    err = "timeout"
                    break
            p.kill()
            p.wait(timeout=10)
        except OSError as e:
            err = str(e)
    parsed = parse_stream(lines)
    if parsed["loaded"] is None and not err:
        err = "no init event"
    outcome = "error" if err else score(case["expect"], parsed["skills"], parsed["loaded"])
    first_tool = parsed["calls"][0][0] if parsed["calls"] else None
    return {"id": case["id"], "run": run, "split": case.get("split", "dev"), "expect": case["expect"],
            "skills": parsed["skills"], "first_tool": first_tool, "outcome": outcome, "error": err,
            "expected_loaded": None if parsed["loaded"] is None else [x for x in case["expect"] if x in parsed["loaded"]],
            "cost_usd": parsed["cost_usd"], "seconds": round(time.time() - start)}


def print_table(rows):
    for split in sorted({r["split"] for r in rows}):
        s = summarize([r for r in rows if r["split"] == split])
        o = s["overall"]
        print("\n## %s: trigger %s (%d cases), false trigger %s (%d cases)" % (
            split, "-" if o["trigger_rate"] is None else "%d%%" % round(100 * o["trigger_rate"]), o["positives"],
            "-" if o["false_trigger_rate"] is None else "%d%%" % round(100 * o["false_trigger_rate"]), o["negatives"]))
        print("| Expected skill | Cases | hit | miss | wrong | not_loaded | errors |")
        print("|---|---|---|---|---|---|---|")
        for k, b in sorted(s["by_skill"].items()):
            print("| %s | %d | %d | %d | %d | %d | %d |" % (k, b["n"], b["hit"], b["miss"], b["wrong"], b["not_loaded"], b["errors"]))
    bad = [r for r in rows if r["outcome"] not in ("hit", "correct_none")]
    if bad:
        print("\n| Case | run | expected | called | first tool | result |")
        print("|---|---|---|---|---|---|")
        for r in bad:
            print("| %s | %d | %s | %s | %s | %s |" % (r["id"], r["run"], ",".join(r["expect"]) or "(none)",
                                                   ",".join(r["skills"]) or "-", r["first_tool"] or "-", r["error"] or r["outcome"]))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cases", default=str(DEFAULT_CASES))
    ap.add_argument("--out", required=True, help="directory for results.jsonl and summary.json")
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--only", help="run only these ids, e.g. ops-1,doc-2")
    ap.add_argument("--model")
    ap.add_argument("--tools", default=SAFE_TOOLS)
    ap.add_argument("--max-calls", type=int, default=3)
    ap.add_argument("--timeout", type=int, default=180)
    a = ap.parse_args(argv)
    cases = check_cases(read_cases(a.cases))
    if a.only:
        keep = set(a.only.split(","))
        cases = [c for c in cases if c["id"] in keep]
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    binpath = claude_bin()
    jobs = [(c, r) for r in range(1, a.repeat + 1) for c in cases]
    print("Running %d calls (%d cases x %d), %d in parallel..." % (len(jobs), len(cases), a.repeat, a.jobs), flush=True)
    with ThreadPoolExecutor(max_workers=a.jobs) as ex:
        rows = list(ex.map(lambda j: run_case(binpath, j[0], j[1], a), jobs))
    (out / "results.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    summary = {"cases": a.cases, "repeat": a.repeat, "model": a.model, "tools": a.tools,
               "by_split": {s: summarize([r for r in rows if r["split"] == s]) for s in sorted({r["split"] for r in rows})}}
    (out / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print_table(rows)
    cost = [r["cost_usd"] for r in rows if r["cost_usd"] is not None]
    print("\nReported cost: $%.2f over %d/%d runs (runs stopped early report no cost)." % (sum(cost), len(cost), len(rows)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
