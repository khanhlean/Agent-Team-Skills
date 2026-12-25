#!/usr/bin/env python3
"""kit.py - the team-core engine: validates config, picks vendors, calls a CLI per role, logs, reports.

  python kit.py validate
  python kit.py start code --level M --repo R --name N [--from REF] [--lead claude]   (worktree + branch + task folder; after it the commands
                below need only --task-dir T: level, workdir, base and lead are remembered)
  python kit.py checks code --task-dir T [--cmd "<full tests>" --narrow "<narrow tests>"]   (lint, green, verify, mutate; stops at the first failure)
  python kit.py bring-back --task-dir T [--approved]   (stages the change in the main checkout; 11: other work there, ask the user)   |   cleanup --task-dir T   (removes the worktree)
  python kit.py plan code --level M [--lead claude] [--workdir W | --stack odoo[,linux]|none]
  python kit.py run code review --level M --workdir W --task-dir T --context C --lead claude
                [--base REF] [--vendor X --reason "..."] [--stack X[,Y]|none] [--approved] [--new] [--dry-run]
  (a step with 'resume' goes on in the session of its last worker; --new starts a new one)
  (stack: auto-detected via stacks/<x>.json 'detect' in the workdir; notes in stacks/<x>.md are appended to the prompt)
  python kit.py run --role security_reviewer --effort high --workdir W --task-dir T --context C --lead claude
  python kit.py run ... --delegate   (prints a call for the lead's own delegate tool instead of starting a CLI; then:)
  python kit.py finish --task-dir T --step review --ref <task id> --thread <child thread id>   |   --failed "why"   (the checks and the log entry of that run)
  python kit.py log --task-dir T --workflow code --step code --vendor claude --lead claude
                [--status ok|skip] --reason "..."
  python kit.py check code green --level M --workdir W --task-dir T --base REF --cmd "<test command>"   (red|green, run by the engine)
  python kit.py lint code --level M --workdir W --task-dir T --base REF [--cmd "<linter> {files}"]
                (blocks problems on changed lines and new tests without a reason; without --cmd it finds Ruff, Flake8 or ESLint)
  python kit.py verify code --level M --workdir W --task-dir T --base REF [--cmd "..."]   (runs the repo's verify script on the real app)
  python kit.py mutate code --level M --workdir W --task-dir T --base REF --cmd "<narrow test command>" [--max 10]
                (breaks the changed lines on purpose, one at a time; lists what no test noticed)
  python kit.py explain --task-dir T --mutant m3 --reason "..."   (why a surviving change does not matter)
  python kit.py ready code --level M --workdir W --task-dir T --base REF   (may this change merge? never merges itself)
  python kit.py report --task-dir T
  python kit.py score --workflow code --step review --role code_reviewer --stack odoo --level M
                --subject-vendor codex --subject-model gpt-x --judge-vendor agy --judge-model gemini-x
                --task-file spec.md --outcome pass|fail|error --scores correctness=4,completeness=3,format=5
                [--seconds 180 --cost-usd 0.4] [--not-blind]
  python kit.py blind --task-dir T --workflow code --step code --role coder --stack odoo --level M --task-file spec.md
                --candidate codex:gpt-x=out1.md:pass --candidate agy:gem-x=out2.md:fail [--judges claude,agy] [--effort medium]
  python kit.py aggregate [--check]   (CI: builds data/leaderboard.json from data/scores/*.jsonl)

Environment:
  TEAM_CORE_DATA     scores/leaderboard directory (default: <kit>/data)
  TEAM_CORE_MACHINE  machine id seed for score rows (fallback: AI_SETUP_MACHINE, then hostname+MAC)
  TEAM_CORE_TASKS    where 'start' puts task folders (default: ~/.team-core/tasks)
  TEAM_CORE_STATE    per-task log/state root (default: ~/.team-core/state; legacy AI_SETUP_STATE also read)

Exit: 0 ok | 1 step failed after the allowed attempts | 2 config/argument error | 10 skipped (condition not met) | 11 needs user approval |
12 a gate failed or is missing (FAIL verdict, wrong red/green, locked test changed, read-only role edited files, questions not answered) |
13 pass the printed call to the delegate tool, then 'finish'.
Standard library only (Python 3.8+).
"""
import argparse
import ast
import base64
import contextlib
import datetime
import fnmatch
import functools
import glob
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import socket
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutation  # noqa: E402
import session_usage  # noqa: E402
import static_checks  # noqa: E402
import worker_usage  # noqa: E402

KIT = Path(__file__).resolve().parent.parent
ACCESS = ("read-only", "write-tests", "write-code")
EFFORTS = ("low", "medium", "high")
WHEN_KEYS = {"paths", "diff_regex", "ask_user"}
TOKEN_KEYS = ("new", "cached", "out")
EXIT_FAIL, EXIT_USAGE, EXIT_SKIP, EXIT_ASK, EXIT_BLOCKED, EXIT_DELEGATE = 1, 2, 10, 11, 12, 13
CHECKS = ("red", "lint", "green", "verify", "mutation")
VERIFY_SCRIPTS = ("scripts/verify.py", "verify.py", "scripts/verify.sh", "verify.sh")
MAX_MUTANTS = 10
# not code: 'kit.py mutate' leaves these alone. Any other file it cannot change goes to a person, who has to look at its tests
NOT_CODE = {".md", ".rst", ".txt", ".json", ".jsonl", ".yml", ".yaml", ".toml", ".ini", ".cfg", ".conf", ".csv", ".tsv", ".xml", ".html", ".htm", ".css",
            ".scss", ".sass", ".less", ".svg", ".png", ".jpg", ".jpeg", ".gif", ".ico", ".webp", ".pdf", ".docx", ".xlsx", ".po", ".pot", ".mo", ".lock", ".sum",
            ".woff", ".woff2", ".ttf", ".eot", ".map", ".mp3", ".mp4", ".zip", ".gz", ".typed"}
NOT_CODE_NAMES = {"LICENSE", "LICENCE", "NOTICE", "README", "AUTHORS", "CHANGELOG", "CODEOWNERS", "COPYRIGHT", "VERSION"}
TEST_GLOBS = ("tests/*", "*/tests/*", "test/*", "*/test/*", "test_*.py", "*/test_*.py", "*_test.*", "*.test.*", "*.spec.*",
              "eval/*", "*/eval/*", "checks/*", "*/checks/*")
SKIP_MARK = re.compile(r"@[\w.]*(?:skip\w*|xfail|expectedFailure)\b|\b(?:skip|xfail)\(|\bskipTest\(|\bSkipTest\b|\b(?:xit|xtest|xdescribe)\(")
NO_TESTS = re.compile(r"\bRan 0 tests\b|\bno tests ran\b|\bcollected 0 items\b|\bof 0 tests\b", re.I)
SOME_TESTS = re.compile(r"\bRan [1-9]\d* tests?\b|\b[1-9]\d* (?:passed|passing)\b|\bof [1-9]\d* tests\b|^# pass [1-9]|^ok\s+\S+\s+[\d.]+s", re.M)
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"  # git's id for "no files": the base of a repo without a commit
CACHE_DIRS = {"__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache"}

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


class KitError(Exception):
    pass


# ---------- load ----------

def parse_frontmatter(text):
    """Minimal frontmatter (no PyYAML needed): one 'key: value' per line; [a, b] is a list; true/false is a bool."""
    text = text.replace("\r\n", "\n")
    if not text.startswith("---\n"):
        raise KitError("missing frontmatter")
    end = text.find("\n---", 3)
    if end < 0:
        raise KitError("frontmatter not closed")
    meta = {}
    for line in text[4:end].splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, sep, val = line.partition(":")
        if not sep:
            raise KitError("invalid frontmatter line: %r" % line)
        val = val.strip()
        if val.startswith("[") and val.endswith("]"):
            val = [v.strip() for v in val[1:-1].split(",") if v.strip()]
        elif val in ("true", "false"):
            val = val == "true"
        else:
            val = val.strip("'\"")
        meta[key.strip()] = val
    body = text[end + 4:].split("\n", 1)[1] if "\n" in text[end + 4:] else ""
    return meta, body


def read_json(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))


def parse_sections(text):
    """'## name' -> content, name lowercased."""
    out, cur = {}, None
    for line in text.replace("\r\n", "\n").splitlines(True):
        if line.startswith("## "):
            cur = line[3:].strip().lower()
            out[cur] = ""
        elif cur is not None:
            out[cur] += line
    return {k: v.strip() for k, v in out.items()}


def load(kit=KIT):
    kit = Path(kit)
    roles = {}
    for p in sorted((kit / "roles").glob("*.md")):
        try:
            meta, body = parse_frontmatter(p.read_text(encoding="utf-8"))
        except KitError as e:
            raise KitError("%s: %s" % (p.name, e))
        roles[p.stem] = dict(meta, body=body)
    vendors = {k: v for k, v in read_json(kit / "vendors.json").items() if not k.startswith("_")}
    workflows = {p.stem: read_json(p) for p in sorted((kit / "workflows").glob("*.json"))}
    stacks = {}
    for p in sorted((kit / "stacks").glob("*.json")) if (kit / "stacks").is_dir() else []:
        md = p.with_suffix(".md")
        stacks[p.stem] = dict(read_json(p), notes=parse_sections(md.read_text(encoding="utf-8")) if md.is_file() else None)
    return {"roles": roles, "vendors": vendors, "policy": read_json(kit / "policy.json"), "workflows": workflows,
            "stacks": stacks, "kit": kit}


def as_list(v):
    if v in (None, "", False):
        return []
    return v if isinstance(v, list) else [v]


# ---------- validate ----------

def bad_regex(where, cond):
    errs = []
    for rx in cond.get("diff_regex") or []:
        try:
            re.compile(rx)
        except re.error as e:
            errs.append(where + "invalid diff_regex %r: %s" % (rx, e))
    return errs


def validate(cfg):
    errs = []
    roles, vendors = cfg["roles"], cfg["vendors"]
    for name, r in roles.items():
        w = "role %s: " % name
        if r.get("name") != name:
            errs.append(w + "name must match the file name")
        if not r.get("description"):
            errs.append(w + "missing description")
        if r.get("access") not in ACCESS:
            errs.append(w + "access must be one of %s" % (ACCESS,))
        vs = r.get("vendors") if isinstance(r.get("vendors"), list) else []
        if not vs:
            errs.append(w + "vendors must be a non-empty list")
        errs += [w + "unknown vendor: %s" % v for v in vs if v not in vendors]
        if r.get("prefer") not in vs:
            errs.append(w + "prefer must be one of vendors")
        for d in as_list(r.get("must_differ_from")):
            if d != "lead" and d not in roles:
                errs.append(w + "must_differ_from points to unknown role: %s" % d)
        if as_list(r.get("must_differ_from")) and len(vs) < 2:
            errs.append(w + "must_differ_from requires >= 2 vendors")
        if not r["body"].strip():
            errs.append(w + "empty body")
        if r.get("verdict") and "VERDICT:" not in r["body"]:
            errs.append(w + "verdict: true, but the body does not ask for a VERDICT: line")
    for name, v in vendors.items():
        w = "vendor %s: " % name
        cmd = v.get("cmd") or []
        if not as_list(v.get("bin")):
            errs.append(w + "missing bin")
        if not any("{prompt}" in c for c in cmd):
            errs.append(w + "cmd missing {prompt}")
        if "{access}" not in cmd:
            errs.append(w + "cmd missing the {access} element")
        acc = v.get("access") or {}
        if "*" not in acc:
            errs += [w + "access missing %s" % a for a in ACCESS if a not in acc]
        eff = v.get("effort") or {}
        errs += [w + "effort missing %s" % e for e in EFFORTS if e not in eff]
        fields, price = v.get("usage_fields"), v.get("price_per_mtok")
        if fields is not None and (set(fields) != set(TOKEN_KEYS) or not all(isinstance(x, list) and x for x in fields.values())):
            errs.append(w + "usage_fields needs a non-empty list for each of %s" % ", ".join(TOKEN_KEYS))
        if price is not None and not all(isinstance(price.get(k), (int, float)) for k in TOKEN_KEYS):
            errs.append(w + "price_per_mtok needs a number for each of %s" % ", ".join(TOKEN_KEYS))
        if not all(isinstance(p.get(k), (int, float)) for p in (v.get("session_prices") or {}).values() for k in ("in", "cached", "out")):
            errs.append(w + "session_prices needs the numbers in, cached and out for every model")
        ses = v.get("session")
        if ses is not None:
            argv = ses.get("resume") if isinstance(ses, dict) and isinstance(ses.get("resume"), list) else []
            if not isinstance(ses, dict) or not ses.get("field") or not all(any(x in str(c) for c in argv) for x in ("{session}", "{prompt}")) \
                    or not isinstance(ses.get("running", []), list) or not set(ses.get("running", [])) <= {"usd", "tokens"}:
                errs.append(w + "session needs field, resume with {session} and {prompt}, and running from usd, tokens")
            cmd = cmd + argv
        words = cfg["policy"].get("blocked_effort_words") or []
        texts = [str(c) for c in cmd] + [str(x) for e in eff.values() for x in e.values()]
        if v.get("delegate") is not None:
            try:
                for e in set(EFFORTS) & set(eff):
                    target = delegate_target(name, v, e)
                    texts += [target["model"]] + [str(x) for x in target["options"].values()]
            except (KitError, KeyError, AttributeError, TypeError, ValueError, IndexError):
                errs.append(w + "delegate needs driverKind, model and options; their {vars} come from every effort level")
        where = v.get("transcripts")
        if where is not None and not (isinstance(where, dict) and isinstance(where.get("format"), str) and where["format"] in worker_usage.READERS and isinstance(where.get("paths"), list)
                                      and where["paths"] and all(isinstance(x, str) for x in where["paths"])):
            errs.append(w + "transcripts needs a format (%s) and a list of paths" % ", ".join(sorted(worker_usage.READERS)))
        errs += [w + "effort above the cap in policy.json: %r" % t for t in dict.fromkeys(texts)
                 if {x.lower() for x in words} & set(re.findall(r"[a-z]+", t.lower()))]
    pol = cfg["policy"]
    for k in ("max_failures_per_step", "timeout_minutes"):
        if not isinstance(pol.get(k), int) or pol[k] < 1:
            errs.append("policy: %s must be an integer >= 1" % k)
    for wname, wf in cfg["workflows"].items():
        w = "workflow %s: " % wname
        if wf.get("name") != wname:
            errs.append(w + "name must match the file name")
        levels = wf.get("levels") or {}
        if not levels:
            errs.append(w + "missing levels")
        errs += [w + "effort missing level %s" % lv for lv in levels if (wf.get("effort") or {}).get(lv) not in EFFORTS]
        ids = set()
        for s in wf.get("steps") or []:
            sid = s.get("id")
            ws = w + "step %s: " % sid
            if not sid or sid in ids:
                errs.append(ws + "empty or duplicate id")
            ids.add(sid)
            if ("role" in s) == ("lead" in s):
                errs.append(ws + "must have exactly one of 'role' or 'lead'")
            if "role" in s:
                if s["role"] not in roles:
                    errs.append(ws + "unknown role: %s" % s["role"])
                if not s.get("output"):
                    errs.append(ws + "role step must have output")
            errs += [ws + "unknown level: %s" % lv for lv in (s.get("levels") or []) + (s.get("always_levels") or [])
                     if lv not in levels]
            if "check" in s and (s["check"] not in CHECKS or "lead" not in s):
                errs.append(ws + "check must be one of %s, on a lead step" % (CHECKS,))
            if "needs" in s and ("lead" not in s or not isinstance(s["needs"], list) or not s["needs"]):
                errs.append(ws + "needs must be a non-empty list of files, on a lead step")
            if "sections" in s and not (isinstance(s["sections"], dict) and set(s["sections"]) <= set(s.get("needs") or [])):
                errs.append(ws + "sections must map files listed in needs to section names")
            if "answers" in s and (type(s["answers"]) is not int or s["answers"] < 1 or "decisions.md" not in (s.get("needs") or [])):
                errs.append(ws + "answers must be an integer >= 1, on a step that needs decisions.md")
            rule = s.get("resume")
            if rule is not None and not (isinstance(rule, dict) and "role" in s and set(rule) <= {"max", "new_levels"}
                                         and isinstance(rule.get("new_levels", []), list) and set(rule.get("new_levels", [])) <= set(levels)
                                         and type(rule.get("max", 1)) is int and rule.get("max", 1) >= 1):
                errs.append(ws + "resume takes max (an integer >= 1) and new_levels (levels of the workflow), on a role step")
            when = s.get("when") or {}
            errs += [ws + "when has unknown key: %s" % k for k in set(when) - WHEN_KEYS]
            for rx in when.get("diff_regex") or []:
                try:
                    re.compile(rx)
                except re.error as e:
                    errs.append(ws + "invalid diff_regex %r: %s" % (rx, e))
        if not ids:
            errs.append(w + "no steps")
        errs += [w + "auto_merge has unknown level: %s" % lv for lv in wf.get("auto_merge") or [] if lv not in levels]
        if wf.get("floor") is not None:
            if wf["floor"].get("level") not in levels:
                errs.append(w + "floor.level must be a level of the workflow")
            errs += bad_regex(w + "floor: ", wf["floor"])
        rework = wf.get("rework")
        if rework is not None:
            roles_of = {s.get("id"): s.get("role") for s in wf.get("steps") or []}
            if not roles_of.get(rework.get("step")):
                errs.append(w + "rework.step must be a role step")
            top = rework.get("max") or {}
            if set(top) != set(levels) or not all(isinstance(n, int) and n >= 0 for n in top.values()):
                errs.append(w + "rework.max needs an integer >= 0 for every level")
    for sname, s in cfg.get("stacks", {}).items():
        w = "stack %s: " % sname
        if s.get("name") != sname:
            errs.append(w + "name must match the file name")
        if not as_list(s.get("detect")):
            errs.append(w + "missing detect (glob for a marker file in the workdir)")
        if s["notes"] is None:
            errs.append(w + "missing %s.md" % sname)
        else:
            errs += [w + "section '## %s' is not all, lead or a role name" % h for h in s["notes"]
                     if h not in ("all", "lead") and h not in roles]
        errs += bad_regex(w + "floor: ", s.get("floor") or {})
        errs += bad_regex(w + "actor_tests: ", {"diff_regex": as_list(s.get("actor_tests"))})
        for m in s.get("mutations") or []:
            if not (as_list(m.get("paths")) and m.get("regex") and isinstance(m.get("replace"), str)):
                errs.append(w + "each mutation needs paths, regex and replace")
            else:
                errs += bad_regex(w + "mutations: ", {"diff_regex": [m["regex"]]})
        for rname, cond in (s.get("when") or {}).items():
            if rname not in roles:
                errs.append(w + "when points to unknown role: %s" % rname)
            errs += [w + "when.%s has unknown key: %s" % (rname, k) for k in set(cond) - {"paths", "diff_regex"}]
            for rx in cond.get("diff_regex") or []:
                try:
                    re.compile(rx)
                except re.error as e:
                    errs.append(w + "invalid diff_regex %r: %s" % (rx, e))
    return errs


# ---------- stack ----------

def pick_stack(cfg, workdir, name):
    """--stack none: off; --stack X[,Y]: explicit; omitted: every stack whose detect glob matches in workdir. Returns a list."""
    if name == "none":
        return []
    if name:
        names = [n.strip() for n in name.split(",") if n.strip()]
        for n in names:
            if n not in cfg["stacks"]:
                raise KitError("no stack %s (available: %s)" % (n, ", ".join(cfg["stacks"]) or "-"))
        return names
    if not workdir:
        return []
    return [n for n, s in sorted(cfg["stacks"].items())
            if any(detect_hit(workdir, pat) for pat in as_list(s.get("detect")))]


DETECT_SKIP = {"venv", "node_modules", "site-packages", "__pycache__"}


def detect_hit(workdir, pat):
    """Glob in workdir, ignoring venv/node_modules and hidden dirs unless the pattern names them (.github). E.g. venv/bin/Activate.ps1 does not make a Windows repo."""
    for hit in glob.glob(os.path.join(str(workdir), pat)):
        parts = Path(os.path.relpath(hit, str(workdir))).parts[:-1]
        if not any((x in DETECT_SKIP or x.startswith(".")) and x not in Path(pat).parts for x in parts):
            return True
    return False


def apply_stack(cfg, stacks, step):
    """Merge stack conditions into the step (only if it already has diff conditions) and return notes for the prompt."""
    if "role" not in step:
        return step, ""
    notes = ""
    for stack in stacks:
        s = cfg["stacks"][stack]
        when = step.get("when") or {}
        extra = (s.get("when") or {}).get(step["role"])
        if extra and (when.get("paths") or when.get("diff_regex")):
            when = dict(when, paths=(when.get("paths") or []) + (extra.get("paths") or []),
                        diff_regex=(when.get("diff_regex") or []) + (extra.get("diff_regex") or []))
            step = dict(step, when=when)
        parts = [s["notes"].get(k) for k in ("all", step["role"]) if s["notes"].get(k)]
        if parts:
            notes += "\n\n## Stack notes: %s\n\n%s" % (stack, "\n\n".join(parts))
    return step, notes


# ---------- vendor ----------

def resolve_bin(vendor):
    for cand in as_list(vendor.get("bin")):
        p = os.path.expanduser(cand)
        if any(ch in p for ch in "*?["):
            hits = sorted(glob.glob(p))
            if hits:
                return hits[-1]
        elif os.sep in p or "/" in p:
            if os.path.isfile(p):
                return p
        else:
            hit = shutil.which(p)
            if hit:
                return hit
    return None


def blocked_vendors(role, entries, lead):
    """vendor -> reason it is blocked, from must_differ_from and the log of steps that ran ok or left edits."""
    out = {}
    for d in as_list(role.get("must_differ_from")):
        if d == "lead":
            if not lead:
                raise KitError("role %s has must_differ_from: lead, --lead is required" % role["name"])
            out[lead] = "lead"
        else:
            for e in entries:  # a worker that stopped part way is an author too when its edits stayed
                if e.get("role") == d and (e.get("status") == "ok" or e.get("left_edits")):
                    out[e.get("worker_vendor") or e["vendor"]] = d
    return out


def candidates(cfg, role_name, entries, lead, override=None, check_bin=True, same_ok=False):
    """Vendor order. same_ok: if the machine lacks another vendor (no bin or the call fails), fall back to a vendor
    blocked by must_differ_from, run with a clean context (fresh CLI), ranked after every other vendor. Not applied to --vendor."""
    role = cfg["roles"][role_name]
    blocked = blocked_vendors(role, entries, lead)
    if override:
        if override not in role["vendors"]:
            raise KitError("vendor %s is not in the vendors of role %s" % (override, role_name))
        if override in blocked:
            raise KitError("vendor %s violates must_differ_from (%s)" % (override, blocked[override]))
        order = [override]
    else:
        order = [role["prefer"]] + [v for v in role["vendors"] if v != role["prefer"]]
    usable = [v for v in order if not check_bin or resolve_bin(cfg["vendors"][v])]
    out = [v for v in usable if v not in blocked]
    if same_ok and not override:
        out += [v for v in usable if v in blocked]
    if not out:
        raise KitError("no valid vendor left for role %s (blocked: %s; tried: %s)" % (role_name, blocked, order))
    return out


def build_cmd(vendor, binpath, access, effort, workdir, prompt, session=None):
    """session: the id of the worker session to go on with, instead of starting a new one."""
    values = dict(vendor["effort"][effort], bin=binpath, workdir=str(workdir), prompt=prompt, session=session)
    acc = vendor["access"].get(access, vendor["access"].get("*"))
    cmd = []
    for part in vendor["session"]["resume"] if session else vendor["cmd"]:
        if part == "{access}":
            cmd += acc
        else:
            cmd.append(part.format(**values))
    return cmd


# ---------- resume: a worker that gets feedback goes on in its own session ----------

def step_runs(log, sid):
    return [e for e in log if e.get("step") == sid]


def failed_since(log, sid):
    """The failed attempts of a step after its last entry that did not fail, oldest first."""
    out = []
    for e in reversed(step_runs(log, sid)):
        if e.get("status") != "fail":
            break
        out.insert(0, e)
    return out


def resumable(cfg, step, level, effort, log, vendors, via):
    """The log entry whose worker does the next round, or None: start a new worker."""
    rule, runs = step.get("resume"), step_runs(log, step["id"])
    if rule is None or level in (rule.get("new_levels") or []) or not runs:
        return None
    last = runs[-1]
    if last.get("status") != "ok" or not last.get("worker_session") or last.get("via") != via or last.get("vendor") not in vendors:
        return None
    if not cfg["vendors"][last["vendor"]].get("session") or via and last.get("effort") != effort:  # a thread keeps the effort it started with
        return None
    rounds = 0
    for e in reversed(runs):
        if not e.get("resumed"):
            break
        rounds += 1
    return None if rounds >= rule.get("max", rounds + 1) else last


def next_round_prompt(role, workdir, out, context):
    """What a resumed worker gets: its session already holds the role, the spec and the files it read."""
    verdict = " Check every open finding against the files as they are now, do not defend your earlier view, and end with the VERDICT line." if role.get("verdict") else ""
    return ("## Next round\n\nYou did the earlier round of this task in this session. All rules of your first instructions still apply (what you may edit, "
            "no SSH, no production, no commits, honesty, output contract). Files may have changed since: read what you rely on again.%s\n\n"
            "Working directory: %s\nOutput file: %s\nReplace its old content with the result of this round.\n\n%s\n" % (verdict, workdir, out, context))


def unfinished_edits(root, task, head, log, sid):
    """Files that failed attempts of this step changed, created or deleted, and that are not back to what they were before."""
    was = {}
    for e in failed_since(log, sid):
        was = {**(e.get("left_from") or {}), **was}  # the state before the first of them counts
    now = changes(root, task, head or EMPTY_TREE) if was and root else {}
    return sorted(n for n in was if now.get(n, "same") != was[n]) if root else []


def first_brief(task, log, sid, context):
    """The context the first worker of this step got, for a new worker in a later round, or ''."""
    name = next((e["brief"] for e in step_runs(log, sid) if e.get("brief")), None)
    p = state_dir(task) / name if name else None
    text = p.read_text(encoding="utf-8") if p and p.is_file() else ""
    return "" if text.strip() == context.strip() else text


def unfinished_note(root, names):
    return ("\n## Unfinished work\n\nAn earlier worker stopped part way. Its edits are still in the working directory:\n%s\n"
            "Check them against your instructions first. Keep what is right, fix the rest, then finish the task.\n" % "\n".join("- " + n + ("" if os.path.lexists(root / n) else " (deleted)") for n in names)) if names else ""


def own_usage(usage, before, running):
    """(usage of this run only, totals as reported). running: the figures that count over the whole session; before: the entry of the round before it."""
    totals = {"tokens": usage.get("tokens"), "usd": usage.get("usd")}
    if not before:
        return usage, totals
    usage, old = dict(usage), before.get("totals") or {}
    if "tokens" in running and usage.get("tokens"):
        now, was = usage["tokens"], old.get("tokens")
        if not was:
            usage["tokens"] = None  # the share of this run is unknown
        else:  # a figure below the earlier total started again from zero
            usage["tokens"] = {k: now[k] - was[k] if now[k] >= was[k] else now[k] for k in TOKEN_KEYS}
    if "usd" in running and usage.get("usd") is not None:
        was = old.get("usd")
        usd = None if was is None else round(usage["usd"] - was, 6) if usage["usd"] >= was else usage["usd"]
        usage["usd"] = usd
        if usage.get("cost_usd") is not None:
            usage["cost_usd"] = usd
    return usage, totals


# ---------- delegate: the lead's app runs the worker (EK Code's delegate_task) ----------

def delegate_target(name, vendor, effort):
    """Which provider, model and effort the lead asks its delegate tool for: the same as the CLI call would use."""
    d = vendor.get("delegate")
    if not d:
        raise KitError("vendor %s has no 'delegate' entry in vendors.json: rerun without --delegate" % name)
    values = vendor["effort"][effort]
    return {"driverKind": d["driverKind"], "model": d["model"].format(**values), "options": {k: v.format(**values) for k, v in d["options"].items()}}


def delegate_call(step, role, target, prompt_file, workdir, call_id):
    kinds = {"write-code": "implementation", "write-tests": "test"}
    return {"title": "%s (%s)" % (step["id"], role["name"]), "role": kinds.get(role["access"], "review" if role.get("verdict") else "general"),
            "mode": "async", "clientRequestId": call_id, "target": target,
            "task": "Read your full instructions from %s and follow them exactly.\nYou start in another folder: work only in %s, cd there first and use "
                    "absolute paths. Do the work yourself, start no other agents, make no commits. %s" % (prompt_file, workdir, worker_usage.mark(call_id))}


def continue_call(thread, prompt_file, call_id):
    return {"threadId": thread, "clientRequestId": call_id,
            "message": "Next round of the same task. Read %s and follow it. Do the work yourself, start no other agents, make no commits. %s"
                       % (prompt_file, worker_usage.mark(call_id))}


def delegated_path(task, step):
    return state_dir(task) / "delegated" / (step + ".json")


def read_delegated(task, step):
    """What 'run --delegate' saved for a worker that has not been finished yet, or None."""
    p = delegated_path(task, step)
    return read_json(p) if p.is_file() else None


def file_mark(path):
    """Changes whenever the file is written: a result from an earlier attempt must not pass for a new one."""
    return [path.stat().st_mtime_ns, path.stat().st_size] if path.is_file() else None


def still_delegated(task):
    return sorted(p.stem for p in delegated_path(task, "x").parent.glob("*.json"))


def priced_model(name, vendor, model):
    """price_per_mtok belongs to the models in vendors.json: another one has no known price."""
    return bool(vendor.get("delegate")) and any(str(model).startswith(delegate_target(name, vendor, e)["model"]) for e in vendor["effort"])


def busy_in_worktree(task, workdir=None):
    """Steps still delegated for this task, or for another task folder on the same worktree (whatever folder in it they were given)."""
    def top(p):
        return (git_root(p) or Path(p)).resolve()
    out = still_delegated(task)
    mine = {top(p) for p in (workdir, read_start(task).get("workdir")) if p}
    for p in state_dir(task).parent.glob("*/delegated/*.json") if mine else []:
        if p.parent != delegated_path(task, "x").parent and top(read_json(p)["workdir"]) in mine:
            out.append("%s (task %s)" % (p.stem, (p.parent.parent / "task_dir.txt").read_text(encoding="utf-8").strip()))
    return out


def must_wait(cfg, role_name, task):
    """Why this role cannot be chosen or logged yet: a role it must differ from, or the other way round, is still at work."""
    for other in still_delegated(task):
        busy = read_delegated(task, other)["role"]
        if busy in as_list(cfg["roles"][role_name].get("must_differ_from")) or role_name in as_list(cfg["roles"][busy].get("must_differ_from")):
            return "step %s is still delegated, and %s must differ from it: finish it first" % (other, role_name)
    return None


# ---------- condition ----------

def git(workdir, *args):
    r = subprocess.run(["git", "-C", str(workdir)] + list(args), capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise KitError("git %s: %s" % (" ".join(args), r.stderr.strip()))
    return r.stdout


def condition(step, workdir, base, approved):
    """'run' | 'skip' | 'ask'. New untracked files count too (their content is treated as added '+' lines)."""
    when = step.get("when") or {}
    if "ask_user" in when and not approved:
        return "ask"
    pats, rxs = when.get("paths") or [], when.get("diff_regex") or []
    if not pats and not rxs:
        return "run"
    if not base:
        raise KitError("step %s has diff conditions, --base is required" % step["id"])
    untracked = [n for n in git(workdir, "ls-files", "--others", "--exclude-standard", "-z").split("\0") if n]
    names = [n for n in git(workdir, "diff", "--name-only", "-z", base).split("\0") if n] + untracked
    if any(fnmatch.fnmatch(n, p) for n in names for p in pats):
        return "run"
    if rxs:
        text = git(workdir, "diff", base)
        for n in untracked:
            try:
                text += "".join("+" + ln + "\n" for ln in (Path(workdir) / n).read_text(encoding="utf-8").splitlines())
            except (OSError, UnicodeDecodeError):
                pass
        if any(re.search(rx, text, re.M) for rx in rxs):
            return "run"
    return "skip"


# ---------- gates: what the worktree looks like, and what a step was allowed to change ----------

def git_root(workdir):
    """Top folder of the repo that holds workdir, or None (no git: no lock, no fingerprint)."""
    try:
        return Path(git(workdir, "rev-parse", "--show-toplevel").strip())
    except (KitError, OSError):
        return None


def head_of(root):
    try:
        return git(root, "rev-parse", "--verify", "-q", "HEAD").strip()
    except KitError:
        return None


def new_files(root, task):
    """Untracked files that git does not ignore, without tool caches."""
    return [n for n in git_names(root, task, "ls-files", "--others", "--exclude-standard", "-z") if not CACHE_DIRS & set(n.split("/"))]


def git_names(root, task, *args):
    """Repo-relative paths printed by a git command run with -z, without the task folder."""
    try:
        inside = Path(task).resolve().relative_to(root.resolve()).as_posix() + "/"
    except ValueError:
        inside = None
    return [n for n in git(root, *args).split("\0") if n and not (inside and n.startswith(inside))]


def file_sha(path):
    try:
        return hashlib.sha256(os.readlink(path).encode() if path.is_symlink() else path.read_bytes()).hexdigest()
    except OSError:  # deleted, or a folder (submodule)
        return None


def kind(path):
    """What a hash of the content does not show: '+link', '+exec' or ''."""
    return "+link" if path.is_symlink() else "+exec" if os.name != "nt" and path.is_file() and path.stat().st_mode & 0o111 else ""


def changes(root, task, base):
    """{path: hash of content and kind, or None} for every file that differs from base, committed or not, new files included."""
    names = git_names(root, task, "diff", "--name-only", "--no-renames", "-z", base)
    names += new_files(root, task)
    return {n: sha and sha + kind(root / n) for n, sha in ((n, file_sha(root / n)) for n in names)}


def tree_id(root, task, base):
    """Fingerprint of the change against base. Committing the same content keeps it the same."""
    if not root:
        return None
    return hashlib.sha256(json.dumps(sorted(changes(root, task, base or head_of(root) or EMPTY_TREE).items())).encode()).hexdigest()[:16]


def is_test(name, cfg):
    return any(fnmatch.fnmatch(name, g) for g in cfg["policy"].get("test_globs") or TEST_GLOBS)


def lock_path(task):
    return state_dir(task) / "test_lock.json"


def read_lock(task):
    return read_json(lock_path(task)) if lock_path(task).is_file() else {}


def lock_tests(cfg, root, task, skip=()):
    """Remember every test file not locked yet. Unchanged files point to the commit that holds them; others keep their text.
    skip: tests an earlier worker left unfinished, the next one may still correct them."""
    lock, head = read_lock(task), head_of(root)
    dirty = changes(root, task, head or EMPTY_TREE)
    for n in git_names(root, task, "ls-files", "-z") + new_files(root, task):
        if n in lock or n in skip or not is_test(n, cfg) or not (root / n).is_file():
            continue
        lock[n] = {"sha": file_sha(root / n)}
        if n in dirty:
            lock[n]["text"] = (root / n).read_text(encoding="utf-8", errors="replace")
        else:
            lock[n]["rev"] = head
    lock_path(task).write_text(json.dumps(lock), encoding="utf-8")


def skip_marks(text):
    return sum(len(SKIP_MARK.findall(ln)) for ln in text.splitlines() if not ln.lstrip().startswith(("#", "//")))


def lock_problems(root, task):
    """Locked tests that were weakened. Adding lines is allowed; removing or changing one, or adding a skip marker, is not."""
    out = []
    for n, e in sorted(read_lock(task).items()):
        now = file_sha(root / n)
        if now == e["sha"]:
            continue
        if now is None:
            out.append("%s was deleted" % n)
            continue
        old = e["text"] if "text" in e else git(root, "show", "%s:%s" % (e["rev"], n))
        new = (root / n).read_text(encoding="utf-8", errors="replace")
        rest = iter(new.splitlines())
        if not all(line in rest for line in old.splitlines()):
            out.append("%s: existing lines were changed or removed" % n)
        elif skip_marks(new) > skip_marks(old):
            out.append("%s: a skip marker was added" % n)
    return out


def steps_at(wf, level):
    return [s for s in wf["steps"] if level in s.get("levels", [level])]


def has_test_writer(cfg, wf, level):
    """True when this size has a role that writes the tests, so the coder has no reason to change them."""
    return any(cfg["roles"][s["role"]]["access"] == "write-tests" and not s.get("when") for s in steps_at(wf, level) if "role" in s)


def section(text, name):
    """Text under the heading 'name' with its subheadings, or None when there is no such heading."""
    hit = re.search(r"^(#+) *%s\b[^\n]*\n?" % re.escape(name), text, re.M)
    if not hit:
        return None
    rest = text[hit.end():]
    end = re.search(r"^#{1,%d}(?!#)" % len(hit.group(1)), rest, re.M)
    return rest[:end.start() if end else None].strip()


def missing_answers(wf, step, level, task):
    """Problems with the files that the question steps before this step must leave behind."""
    out = []
    for s in steps_at(wf, level):
        if s["id"] == step["id"]:
            break
        for name in s.get("needs") or []:
            p = Path(task) / name
            text = p.read_text(encoding="utf-8", errors="replace") if p.is_file() else ""
            if not text.strip():
                out.append("step %s: %s is missing%s" % (s["id"], name, " (needs %d answered question(s))" % s["answers"] if s.get("answers") and name == "decisions.md" else ""))
                continue
            if name == "decisions.md" and not all(section(text, h) is not None for h in ("Asked", "Defaults")):
                out.append("step %s: decisions.md needs the sections '## Asked' and '## Defaults'" % s["id"])
            if name == "decisions.md" and s.get("answers"):
                have = static_checks.answered(section(text, "Asked") or "")
                if have < s["answers"]:
                    out.append("step %s: decisions.md has %d answered question(s) under '## Asked', needs %d" % (s["id"], have, s["answers"]))
            for h in (s.get("sections") or {}).get(name, []):
                if not re.sub(r"^#.*$", "", section(text, h) or "", flags=re.M).strip():  # subheadings alone are not an answer
                    out.append("step %s: %s needs a filled section '## %s'" % (s["id"], name, h))
    return out


def added_lines(root, task, base, name):
    """{line number: text} that the change adds to one file (all lines of a new file)."""
    if name in new_files(root, task):
        return dict(enumerate((root / name).read_text(encoding="utf-8", errors="replace").split("\n"), 1))
    out, n = {}, 0
    for ln in git(root, "diff", "-U0", "--no-color", "--no-ext-diff", "--no-renames", base, "--", name).split("\n"):
        hunk = re.match(r"@@ -\S+ \+(\d+)", ln)
        if hunk:
            n = int(hunk.group(1))
        elif n and ln.startswith("+"):
            out[n] = ln[1:]
            n += 1
    return out


def no_actor_test(cfg, wf, level, stacks, root, task, base):
    """True when the spec names actors but no added test line runs as one of them (stack regex 'actor_tests')."""
    rx = [cfg["stacks"][s]["actor_tests"] for s in stacks if cfg["stacks"][s].get("actor_tests")]
    files = [f for s in steps_at(wf, level) for f, names in (s.get("sections") or {}).items() if "Actors" in names]
    if not rx or not files:
        return False
    p = Path(task) / files[0]
    actors = section(p.read_text(encoding="utf-8", errors="replace"), "Actors") if p.is_file() else None
    if not actors or re.match(r"[\s*_-]*none[*_]*\s*[:.,;(\u2013\u2014-]\s*\w", actors, re.I):
        return False
    tests = [n for n, sha in changes(root, task, base).items() if sha and is_test(n, cfg)]
    lines = [re.sub(r"(^|\s)(#|//).*", "", ln) for n in tests for ln in added_lines(root, task, base, n).values()]  # no comments
    return not any(re.search(x, ln) for ln in lines for x in rx)


def base_bytes(root, base, name):
    """Content of a file at base, or None when it was not there."""
    if not git(root, "ls-tree", "--name-only", base, "--", name).strip():
        return None
    return subprocess.run(["git", "-C", str(root), "show", "%s:%s" % (base, name)], capture_output=True).stdout


def tests_without_reason(cfg, wf, root, task, base):
    """(['file: test'], [test files that are not valid Python]) for the new Python tests of the change."""
    if not wf.get("test_reasons"):
        return [], []
    files = {n: sha for n, sha in changes(root, task, base).items() if n.endswith(".py") and is_test(n, cfg)}
    before = {n: base_bytes(root, base, n) for n in files}
    return static_checks.without_reason({n: (root / n).read_bytes() for n, sha in files.items() if sha and (root / n).is_file()},
                                        {n: b for n, b in before.items() if b is not None})


def lint_missing(wf, step, level, log, tree):
    """Why the lint before this step does not cover the current files, or None."""
    for s in steps_at(wf, level):
        if s["id"] == step["id"]:
            return None
        if s.get("check") == "lint":
            last = next((e for e in reversed(log) if e.get("step") == s["id"]), None)
            if not last or last["status"] not in ("ok", "skip"):
                return "%s: no passing run of 'kit.py lint'" % s["id"]
            if last.get("tree") != tree:
                return "%s: files changed after %s (or it had another --base)" % (s["id"], "it was skipped" if last["status"] == "skip" else "the last run of 'kit.py lint'")
    return None


# ---------- a task's own worktree ----------

def git_bytes(root, *args, **kw):
    """Like git(), for patches: bytes in, bytes out."""
    r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, **kw)
    if r.returncode:
        raise KitError("git %s: %s" % (args[0], r.stderr.decode("utf-8", "replace").strip()))
    return r.stdout


def start_path(task):
    return state_dir(task) / "start.json"


def read_start(task):
    """What 'kit.py start' remembered for this task folder, and the commands of 'kit.py checks'."""
    return read_json(start_path(task)) if start_path(task).is_file() else {}


def save_start(task, **fields):
    start_path(task).write_text(json.dumps(dict(read_start(task), **fields)), encoding="utf-8")


def started(a):
    """(saved values, root of the worktree) or KitError: these commands only touch what 'start' made."""
    saved = read_start(a.task_dir)
    if not saved.get("repo"):
        raise KitError("no 'kit.py start' for this task folder")
    root = git_root(saved["workdir"]) if Path(saved["workdir"]).is_dir() else None
    if not root:
        raise KitError("the worktree %s is gone" % saved["workdir"])
    if not saved.get("base") or not git_root(saved["repo"]):
        raise KitError("the checkout %s is gone" % saved["repo"])
    repair(root)
    return saved, root


def cmd_start(a, cfg):
    wf, root = cfg["workflows"].get(a.workflow), git_root(a.repo)
    if not wf or a.level not in wf["levels"]:
        raise KitError("no workflow %s with level %s" % (a.workflow, a.level))
    if not root:
        raise KitError("%s is not a git repo" % a.repo)
    git(root, "check-ref-format", "--branch", a.name)
    slug = a.name.replace("/", "-")
    place = Path(a.path or Path.home() / ".team-core" / "worktrees" / ("%s-%s" % (root.name, slug)))
    path = place.resolve()
    tasks = Path(os.environ.get("TEAM_CORE_TASKS") or Path.home() / ".team-core" / "tasks").expanduser()
    task = Path(a.task_dir or tasks / a.workflow / root.name / slug).resolve()
    if git(root, "for-each-ref", "refs/heads/" + a.name).strip():
        raise KitError("branch %s exists" % a.name)
    if place.is_symlink() or path.exists():
        raise KitError("%s exists: choose another place with --path" % place)
    if task.is_dir() and Path(read_start(task).get("workdir", task / "-")).exists():
        raise KitError("%s belongs to a task that still has a worktree: choose another folder with --task-dir" % task)
    ref = a.from_ref
    if not ref and "origin" in git(root, "remote").split():
        try:
            env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
            env.setdefault("GIT_SSH_COMMAND", "ssh -oBatchMode=yes")
            git_bytes(root, "fetch", "-q", "origin", timeout=120, stdin=subprocess.DEVNULL, env=env)
        except (KitError, subprocess.TimeoutExpired) as e:
            print("NOTE: could not fetch, starting from what is here: %s" % e)
        ref = git(root, "for-each-ref", "--format=%(refname)", "refs/remotes/origin/HEAD").strip()
    base = git(root, "rev-parse", "--verify", "%s^{commit}" % (ref or "HEAD")).strip()
    git(root, "worktree", "add", "-q", "--no-track", "-b", a.name, str(path), base)
    task.mkdir(parents=True, exist_ok=True)
    for old in (start_path(task), lock_path(task)):  # a reused task folder: nothing of the earlier task counts here
        old.unlink(missing_ok=True)
    append_log(task, step="start", role=None, vendor=None, level=a.level, status="ok")
    save_start(task, workflow=a.workflow, level=a.level, workdir=str(path), base=base, repo=str(root), branch=a.name, lead=a.lead)
    here = git(root, "branch", "--show-current").strip()
    if not a.from_ref and git(root, "rev-parse", "HEAD").strip() != base:
        print("NOTE: started from %s, not from what %s has checked out (%s). To start there: 'cleanup', then 'start' with --from %s"
              % (ref, root, here or "no branch", here or "HEAD"))
    print("worktree: %s (branch %s)\ntask folder: %s\nbase: %s\nFrom here --task-dir is enough: --level, --workdir, --base and --lead are remembered."
          % (path, a.name, task, base))
    return 0


def endings_changed(old, new):
    """True when a text file with one kind of line ending now also has the other kind."""
    if old is None or new is None or b"\0" in old + new or b"\n" not in old:
        return False
    crlf, both = old.count(b"\r\n"), new.count(b"\r\n")
    return crlf == 0 and both > 0 or crlf == old.count(b"\n") and new.count(b"\n") > both


def undo_apply(root, repo, names, folders):
    """Put back what a failed 'git apply' wrote; returns the names that hold something else, which are left alone.
    Git writes the index last, so it still holds the old files, and no name had an uncommitted change before.
    Written by us = the new file or the start of it. Somebody may have saved a file of their own meanwhile."""
    tracked, left = set(git(repo, "ls-files", "-z").split("\0")), []
    changed = set(git(repo, "diff", "--name-only", "--no-renames", "-z").split("\0"))

    def remove_folders():
        for d in sorted(folders, reverse=True):  # deepest first; not empty: somebody uses it
            with contextlib.suppress(OSError):
                (repo / d).rmdir()
    for n in sorted(names, key=lambda n: (n in tracked, n)):  # new files go first: a folder of theirs may stand where a file was
        ours, there = root / n, repo / n
        if n in tracked:
            remove_folders()
        if n in tracked and n not in changed or n not in tracked and not os.path.lexists(there):
            continue
        plain = there.is_file() and not there.is_symlink()
        now = there.read_bytes() if plain else None
        mine = same_file(ours, there) or bool(now) and ours.is_file() and not ours.is_symlink() and ours.read_bytes().startswith(now)
        if n in tracked and (mine or not os.path.lexists(there) or now == b""):  # Git removes the old file before it writes the new one
            git_bytes(repo, "checkout-index", "-f", "-z", "--stdin", input=n.encode() + b"\0", cwd=str(repo))
        elif n not in tracked and mine:
            there.unlink()
        else:
            left.append(n)
    remove_folders()
    return sorted(left)


def others_work(repo):
    """What somebody else may be working on in this checkout: lines to show the user, and a mark that changes when any of it does."""
    lines, marks = [], [git(repo, "rev-parse", "--revs-only", "HEAD"), git(repo, "branch", "--show-current"), git(repo, "ls-files", "-s", "-z")]
    for x in filter(None, git(repo, "status", "--porcelain", "-z", "--no-renames", "--untracked-files=all").split("\0")):
        lines.append("not committed: " + x[3:])
        marks.append("%s %s%s" % (x, file_sha(repo / x[3:]), kind(repo / x[3:])))
        if not (repo / x[3:].rstrip("/")).is_symlink() and (repo / x[3:] / ".git").exists():  # a submodule or another repo is one line here, whatever happens inside
            marks.append(others_work(repo / x[3:])[1])
    if marks[0].strip() and git(repo, "remote").strip():  # no commit yet, or no remote: nothing to push
        lines += ["not pushed: " + x for x in git(repo, "log", "--format=%h %s", "HEAD", "--not", "--remotes").splitlines()]
    return lines, hashlib.sha256("\0".join(marks + lines).encode("utf-8", "surrogateescape")).hexdigest()


def cmd_bring_back(a, cfg):
    """The change of the worktree, staged in the checkout it came from: all of it or nothing."""
    saved, root = started(a)
    task, repo, base = Path(a.task_dir).resolve(), Path(saved["repo"]), saved["base"]
    last = next((e for e in reversed(read_log(task)) if e.get("step") == "ready"), None)
    if not last or last["status"] not in ("ready", "person") or last.get("tree") != tree_id(root, task, base):
        print("BLOCKED: 'kit.py ready' has not passed for the current files")
        return EXIT_BLOCKED
    approved, names = last["tree"], sorted(changes(root, task, base))
    if not names:
        print("nothing to bring back")
        return 0
    wanted, listed = set(names), git(repo, "status", "--porcelain", "-z", "--no-renames", "--untracked-files=all").split("\0")
    dirty = sorted(x[3:] for x in listed if x[3:] in wanted)
    if dirty:
        print("BLOCKED: uncommitted changes in %s: %s" % (repo, ", ".join(dirty)))
        return EXIT_BLOCKED
    index = state_dir(task) / "bring_back.index"  # its own index: nothing gets staged in the worktree
    index.unlink(missing_ok=True)
    env = dict(os.environ, GIT_INDEX_FILE=str(index))
    try:
        git_bytes(root, "read-tree", base, env=env)
        there = {n for n in names if file_sha(root / n) or (root / n / ".git").exists()}  # a submodule is a folder
        for how, some in (("--force-remove", set(names) - there), ("--add", there)):  # deleted ones first: a file or link may stand where a folder was
            if some:
                git_bytes(root, "update-index", how, "-z", "--stdin", env=env, cwd=str(root), input="\0".join(sorted(some)).encode() + b"\0")
        moved = git_bytes(root, "diff", "--name-only", "--ignore-submodules=dirty", "-z", env=env)  # the index just written against the files
        patch = git_bytes(root, "-c", "diff.noprefix=false", "-c", "diff.mnemonicPrefix=false", "diff", "--cached", "--binary", "--full-index", "--no-renames",
                          "--no-ext-diff", "--no-textconv", "--no-color", base, env=env)
    finally:
        index.unlink(missing_ok=True)
    flipped = [n for n in names if (root / n).is_file() and not (root / n).is_symlink() and endings_changed(base_bytes(root, base, n), (root / n).read_bytes())]
    if moved or tree_id(root, task, base) != approved:
        print("BLOCKED: files in the worktree changed while this command read them; nothing was changed in %s" % repo)
        return EXIT_BLOCKED
    try:
        git_bytes(repo, "apply", "--index", "--whitespace=nowarn", "--check", input=patch)
    except KitError as e:
        print("BLOCKED: the change does not fit %s as it is now, nothing was changed there. %s" % (repo, e))
        return EXIT_BLOCKED
    asked = state_dir(task) / "bring_back.asked"
    lines, mark = others_work(repo)
    mark += " " + approved  # a yes counts for this change and for what the user was shown, nothing later
    if lines and not (a.approved and asked.is_file() and asked.read_text(encoding="utf-8") == mark):
        asked.write_text(mark, encoding="utf-8")
        print("ASK: %s has work that is not committed or not pushed; another workflow may be running there. Nothing was changed.\n%s%s\n"
              "Show the user this list and ask whether to stage the change there now (if the user agrees, rerun with --approved)"
              % (repo, "\n".join("- " + x for x in lines[:20]), "\n- and %d more" % (len(lines) - 20) if len(lines) > 20 else ""))
        return EXIT_ASK
    folders = {d.as_posix() for n in names for d in Path(n).parents if not (repo / d).is_dir()}
    try:
        git_bytes(repo, "apply", "--index", "--whitespace=nowarn", input=patch)
    except KitError as e:
        left = undo_apply(root, repo, names, folders)
        print("BLOCKED: bringing the change back failed, and what it had written in %s was undone. %s" % (repo, e))
        if left:
            print("Not touched, because they hold something else; look at these yourself: " + ", ".join(left))
        return EXIT_BLOCKED
    if flipped:
        print("WARNING: line endings changed (CRLF/LF), put them back unless it was meant: " + ", ".join(flipped))
    print("staged in %s, not committed: %d file(s)\n%s\nRun the tests there." % (repo, len(names), "\n".join("- " + n for n in names)))
    return 0


def same_file(p, q):
    """Same content, link or not, and same executable bit (both absent counts as same)."""
    here = [os.path.lexists(x) for x in (p, q)]
    if not all(here):
        return not any(here)
    return file_sha(p) == file_sha(q) is not None and p.is_symlink() == q.is_symlink() and (
        os.name == "nt" or p.is_symlink() or (p.stat().st_mode & 0o111 > 0) == (q.stat().st_mode & 0o111 > 0))


def unsaved_submodules(root):
    """Checked-out submodules with changed, new or ignored files, or with a commit (on any branch, or stashed) no remote has: their history goes with the worktree."""
    out = []
    for line in git(root, "submodule", "status", "--recursive").splitlines():
        name = re.sub(r" \([^()]*\)$", "", line[1:]).partition(" ")[2]
        if line[0] == "-":
            continue
        files = [x[3:] for x in git(root / name, "status", "--porcelain", "-z", "--no-renames", "--ignored").split("\0") if x]
        if any(not CACHE_DIRS & set(n.split("/")) for n in files) or git(root / name, "rev-list", "-n1", "HEAD", "--all", "--not", "--remotes", "--tags"):
            out.append(name)
    return out


def cmd_cleanup(a, cfg):
    """Remove the worktree and its branch, only when nothing in it would be lost."""
    saved, root = started(a)
    task, repo, branch = Path(a.task_dir).resolve(), Path(saved["repo"]), saved["branch"]

    def common(where):
        return Path(where, git(where, "rev-parse", "--git-common-dir").strip()).resolve()
    if Path(root, git(root, "rev-parse", "--git-dir").strip()).resolve() == common(root) or common(root) != common(repo):
        raise KitError("%s is not a linked worktree of %s" % (root, repo))
    if task == root.resolve() or root.resolve() in task.parents:
        print("BLOCKED: the task folder is inside the worktree and would go with it. Move it first: %s" % task)
        return EXIT_BLOCKED
    on = git(root, "branch", "--show-current").strip()
    if on != branch:
        print("BLOCKED: the worktree is on %s, not on its branch %s" % (on or "no branch", branch))
        return EXIT_BLOCKED
    lost = sorted(n for n in changes(root, task, saved["base"]) if not same_file(root / n, repo / n))
    refs = set(git(root, "for-each-ref", "--contains", "HEAD", "--format=%(refname)", "refs/heads", "refs/remotes").split()) - {"refs/heads/" + branch}
    if lost and (changes(root, task, "HEAD") or not refs):
        print("BLOCKED: nothing removed. Not in %s, and not committed on another or a pushed branch:\n%s" % (repo, "\n".join("- " + n for n in lost)))
        return EXIT_BLOCKED
    names = lambda *args: set(git_names(root, task, *args, "--name-only", "--no-renames", "-z"))
    hidden = names("diff", "--cached", "HEAD") & names("diff")  # staged, and something else on disk
    if not refs:
        hidden |= names("diff", saved["base"], "HEAD") & names("diff", "HEAD")  # committed only here, and something else on disk
    inside = unsaved_submodules(root)
    if inside:
        print("BLOCKED: nothing removed. Work that exists only in a submodule here:\n%s" % "\n".join("- " + n for n in inside))
        return EXIT_BLOCKED
    if hidden:
        print("BLOCKED: nothing removed. A staged or committed version differs from the file on disk and exists nowhere else. Commit, unstage or drop it:\n%s"
              % "\n".join("- " + n for n in sorted(hidden)))
        return EXIT_BLOCKED
    ignored = [x[3:] for x in git(root, "status", "--porcelain", "-z", "--ignored").split("\0")
               if x.startswith("!! ") and not CACHE_DIRS & set(x[3:].split("/")) and not same_file(root / x[3:], repo / x[3:])]
    if ignored and not a.drop_ignored:
        print("BLOCKED: nothing removed. Git ignores these, so they exist only here. Copy what is needed, then run it again with --drop-ignored:\n%s"
              % "\n".join("- " + n + (" (%d file%s)" % (k, "" if k == 1 else "s") if n.endswith("/") else "")
                          for n in ignored for k in [sum(len(f) for _, _, f in os.walk(root / n))]))
        return EXIT_BLOCKED
    git(repo, "worktree", "remove", "--force", str(root))
    git(repo, "branch", "-q", "-D", branch)
    print("removed the worktree %s and the branch %s. The task folder stays: %s" % (root, branch, task))
    return 0


# ---------- mutation: the file under change is always put back ----------

@contextlib.contextmanager
def only_mutation(root):
    """Held while 'kit.py mutate' changes files in this worktree, whatever the task: a second run would save the first one's fault
    as the original. The system drops the lock when the process ends, however it ends."""
    with open(worktree_state(root) / "mutate.lock", "a+b") as fh:
        def lock(on):
            if os.name == "nt":
                import msvcrt
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK if on else msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB if on else fcntl.LOCK_UN)
        for left in range(20, -1, -1):  # other commands hold it for a moment only
            try:
                lock(True)
                break
            except OSError:
                if not left:
                    raise KitError("'kit.py mutate' is still running in %s; wait for it" % root) from None
                time.sleep(0.1)
        try:
            yield
        finally:
            lock(False)


def journal_path(root):
    return worktree_state(root) / "mutating.json"


def save_original(root, name, fault):
    p = Path(root) / name
    j = journal_path(root)
    tmp = j.with_suffix(".tmp")  # complete or absent, never half written
    tmp.write_text(json.dumps({
        "file": str(p), "bytes": base64.b64encode(p.read_bytes()).decode(), "mtime": p.stat().st_mtime_ns,
        "fault": hashlib.sha256(fault).hexdigest()}), encoding="utf-8")
    os.replace(tmp, j)


def restore_original(root):
    """Put back the file a finished or interrupted mutation left changed. Anything else found there is somebody's work: kept."""
    j = journal_path(root)
    if not j.is_file():
        return
    e = read_json(j)
    p, old = Path(e["file"]), base64.b64decode(e["bytes"])
    if file_sha(p) not in (e["fault"], hashlib.sha256(old).hexdigest()):
        copy = j.with_name("mutating.original")
        copy.write_bytes(old)
        raise KitError("%s was edited while a deliberate fault was in it. Compare it with the original in %s, put it right, then delete %s"
                       % (p, copy, j))
    p.write_bytes(old)
    os.utime(p, ns=(e["mtime"], e["mtime"]))
    j.unlink()


def repair(root):
    """First thing in every command that reads the worktree."""
    if root:
        with only_mutation(root):
            restore_original(root)


def run_shell(cmd, workdir, log, timeout, env=None):
    """Exit code or 'timeout'. On a timeout the whole process tree goes, so a mutant that loops forever does not live on."""
    opts = {"start_new_session": True} if os.name == "posix" else {}
    with open(log, "wb") as fh:
        p = subprocess.Popen(cmd, shell=True, cwd=str(workdir), stdin=subprocess.DEVNULL, stdout=fh, stderr=subprocess.STDOUT, env=env, **opts)
        try:
            return p.wait(timeout=timeout)
        except BaseException as e:
            if os.name == "posix":
                try:
                    os.killpg(p.pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    pass
            else:
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True)
            p.wait()
            if isinstance(e, subprocess.TimeoutExpired):
                return "timeout"
            raise


def not_code(name):
    p = Path(name)
    return p.suffix.lower() in NOT_CODE or not p.suffix and (p.name.startswith(".") or p.name.upper() in NOT_CODE_NAMES)


def find_mutants(cfg, stacks, root, task, base):
    """(every possible mutant on the changed lines, changed code files that cannot be mutated)."""
    rules = [m for s in stacks for m in cfg["stacks"][s].get("mutations") or []]
    skip = [g for s in stacks for g in as_list(cfg["stacks"][s].get("no_mutation"))]
    found, other = [], []
    for name, sha in sorted(changes(root, task, base).items()):
        if not sha or is_test(name, cfg) or any(fnmatch.fnmatch(name, g) for g in skip):
            continue
        ruled = any(fnmatch.fnmatch(name, g) for r in rules for g in r["paths"])
        if not name.endswith(".py") and not ruled:
            other += [] if not_code(name) else [name]
            continue
        if (root / name).is_symlink():  # its target may be anywhere
            other.append(name)
            continue
        try:
            source = (root / name).read_bytes().decode("utf-8")
        except UnicodeDecodeError:
            other.append(name)
            continue
        lines, seen, had = set(added_lines(root, task, base, name)), {}, len(found)
        bom, source = source[:source.startswith("\ufeff")], source.removeprefix("\ufeff")
        if name.endswith(".py") and not mutation.parses(source):
            other.append(name)
            continue
        for m in (mutation.python_mutants(source, lines) if name.endswith(".py") else []) + mutation.rule_mutants(name, source, lines, rules):
            m["source"] = bom + m["source"]
            what = (name, m["func"], m["kind"], m["old"], m["new"])
            seen[what] = seen.get(what, 0) + 1
            key = hashlib.sha256(json.dumps(what + (seen[what],)).encode()).hexdigest()[:12]  # no line number: survives edits elsewhere
            sensitive = m.get("sensitive") or mutation.is_sensitive(m["old"], m["func"], name)
            found.append(dict(m, path=name, key=key, sensitive=sensitive))
        if len(found) == had and "security" in name and not name.endswith(".py"):
            other.append(name)  # access rights no rule could change: say so instead of looking covered
    return found, other


def reasons_path(task):
    return state_dir(task) / "mutant_reasons.json"


def read_reasons(task):
    return read_json(reasons_path(task)) if reasons_path(task).is_file() else {}


def below_floor(cfg, wf, level, stacks, workdir, base):
    """The level the diff needs when it is higher than the declared one, else None."""
    floor, order = wf.get("floor"), list(wf["levels"])
    if not floor or level not in order or order.index(level) >= order.index(floor["level"]):
        return None
    conds = [floor] + [cfg["stacks"][s].get("floor") or {} for s in stacks]
    when = {k: [x for c in conds for x in c.get(k) or []] for k in ("paths", "diff_regex")}
    if not when["paths"] and not when["diff_regex"]:
        return None
    return floor["level"] if condition({"id": "floor", "when": when}, workdir, base, True) == "run" else None


def read_verdict(path):
    """PASS | CONDITIONS | FAIL when the last non-empty line of a result file is the 'VERDICT:' line, else None. Bold and
    backticks around it are fine; a quote, a bullet or extra words are not."""
    lines = [ln.strip(" \t*_`") for ln in Path(path).read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip()]
    hit = re.fullmatch(r"VERDICT:[\s*_`]*(PASS|CONDITIONS|FAIL)", lines[-1]) if lines else None
    return hit.group(1) if hit else None


# ---------- log ----------

def worktree_state(root):
    """Private folder for what belongs to a worktree and not to one task."""
    return state_dir(root, legacy=False)


def state_dir(task_dir, legacy=True):
    """Log + CLI stdout live OUTSIDE the task dir: roles read/write the task dir, and the log names vendors, which
    would reveal authorship to judges. Keyed by a hash of the task path (root: TEAM_CORE_STATE, default ~/.team-core/state)."""
    root = Path(os.environ.get("TEAM_CORE_STATE") or os.environ.get("AI_SETUP_STATE") or Path.home() / ".team-core" / "state")
    key = hashlib.sha256(str(Path(task_dir).resolve()).encode()).hexdigest()[:16]
    d = root / key
    d.mkdir(parents=True, exist_ok=True)
    marker = d / "task_dir.txt"
    if not marker.is_file():
        marker.write_text(str(Path(task_dir).resolve()) + "\n", encoding="utf-8")
    old = Path(task_dir) / "kit_log.jsonl"  # legacy task: move the log out
    if legacy and old.is_file() and not (d / "kit_log.jsonl").is_file():
        shutil.move(str(old), str(d / "kit_log.jsonl"))
    return d


def log_path(task_dir):
    return state_dir(task_dir) / "kit_log.jsonl"


def read_log(task_dir, everything=False):
    """Entries since the last 'kit.py start', or all of them: gates and approvals of an earlier task in the same folder do not count."""
    p = log_path(task_dir)
    if not p.is_file():
        return []
    log = [json.loads(ln) for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()]
    return log[max([0] + [i for i, e in enumerate(log) if e.get("step") == "start"]):] if not everything else log


def append_log(task_dir, **entry):
    entry["ts"] = datetime.datetime.now().isoformat(timespec="seconds")
    if session_usage.current():
        entry["session"] = session_usage.current()
    with open(log_path(task_dir), "a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")


def _dig(obj, dotted):
    for k in dotted.split("."):
        obj = obj.get(k) if isinstance(obj, dict) else None
    return obj


def json_objects(path):
    """The JSON objects in a CLI's saved stdout: the whole text, or one per line, the last line first."""
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    objs = []
    for chunk in [text] + text.splitlines()[::-1]:
        try:
            o = json.loads(chunk)
        except ValueError:
            continue
        if isinstance(o, dict):
            objs.append(o)
    return objs


def read_session(vendor, path):
    """The session id the CLI printed, or None."""
    field = (vendor.get("session") or {}).get("field")
    return next((o[field] for o in json_objects(path) if isinstance(o.get(field), str) and o[field]), None) if field else None


def read_usage(vendor, path):
    """Tokens and cost of one CLI call, read from its saved stdout (one JSON object, or JSON lines: the last one with usage).

    tokens: new = input not served from cache, cached = input read from cache, out = output including reasoning.
    usd: the CLI's own figure, else computed from price_per_mtok (list price). Unknown stays None, never 0."""
    fields, objs = vendor.get("usage_fields") or {}, json_objects(path)
    cost = next((o[vendor["cost_json_field"]] for o in objs if o.get(vendor.get("cost_json_field")) is not None), None)
    tokens = None
    for o in objs if fields else []:
        vals = {}
        for k, paths in fields.items():
            nums = [(-1 if p.startswith("-") else 1, _dig(o, p.lstrip("-"))) for p in paths]
            if isinstance(nums[0][1], int):  # the first field is the main one; others may be absent
                vals[k] = max(0, sum(sign * n for sign, n in nums if isinstance(n, int)))
        if set(vals) == set(TOKEN_KEYS):
            tokens = vals
            break
    return {"cost_usd": cost, "tokens": tokens, "usd": list_price(vendor, tokens) if cost is None else cost}


def list_price(vendor, tokens):
    price = vendor.get("price_per_mtok")
    return round(sum(tokens[k] * price[k] for k in TOKEN_KEYS) / 1e6, 4) if tokens and price else None


def run_usage(vendor, path, before):
    """The log fields for one CLI call. before: the entry of the round it resumed, or None."""
    running = (vendor.get("session") or {}).get("running") or []
    usage = read_usage(vendor, path)
    priced = usage["cost_usd"] is None  # by list_price from the tokens, not a figure of the CLI
    usage, totals = own_usage(usage, before, [k for k in running if k != "usd" or not priced])
    if before and priced:
        usage["usd"] = list_price(vendor, usage["tokens"])
    return dict(usage, totals=totals, worker_session=read_session(vendor, path) or (before or {}).get("worker_session"))


# ---------- scoring (shared across machines via git) ----------

def data_dir(cfg):
    """Scores/leaderboard directory: TEAM_CORE_DATA if set, else <kit>/data."""
    env = os.environ.get("TEAM_CORE_DATA")
    return Path(os.path.expanduser(env)) if env else Path(cfg["kit"]) / "data"


def scoring_rules(cfg):
    r = cfg["policy"].get("scoring") or {}
    return dict(dict(criteria=["correctness", "completeness", "format"], weight_outcome=0.6, min_samples=10,
                     min_machines=2, half_life_days=60, blind_terms=[]), **r)


def machine_id():
    raw = os.environ.get("TEAM_CORE_MACHINE") or os.environ.get("AI_SETUP_MACHINE") or "%s-%s" % (socket.gethostname(), uuid.getnode())
    return hashlib.sha256(raw.encode()).hexdigest()[:6]


def blind_hits(cfg, text):
    """Vendor/model names in context sent to an independent role (they reveal authorship -> bias)."""
    terms = list(cfg["vendors"]) + scoring_rules(cfg)["blind_terms"]
    low = text.lower()
    return sorted({t for t in terms if re.search(r"(?<![a-z0-9])%s" % re.escape(t.lower()), low)})


def row_value(row, rules):
    """0..1; None if outcome=error (infrastructure failure, says nothing about quality)."""
    if row["outcome"] == "error":
        return None
    judge = sum(row["scores"].values()) / len(row["scores"])
    w = rules["weight_outcome"]
    return w * (1.0 if row["outcome"] == "pass" else 0.0) + (1 - w) * (judge - 1) / 4


def read_scores(cfg):
    rows = []
    for p in sorted((data_dir(cfg) / "scores").glob("*.jsonl")):
        for n, ln in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            if ln.strip():
                try:
                    rows.append(json.loads(ln))
                except ValueError:
                    raise KitError("%s line %d is not JSON" % (p.name, n))
    return rows


def aggregate(cfg, rows):
    """Pure function: same rows -> same table (reference time = newest row, not the machine clock)."""
    rules = scoring_rules(cfg)
    rows = [r for r in rows if r["subject"]["vendor"] != r["judge"]["vendor"]]  # self-judging: dropped
    if not rows:
        return {"v": 1, "generated": None, "rules": {k: rules[k] for k in ("weight_outcome", "min_samples",
                "min_machines", "half_life_days")}, "entries": []}
    now = max(datetime.datetime.fromisoformat(r["ts"]) for r in rows)
    latest = {}  # (role, stack, vendor) -> newest model
    for r in sorted(rows, key=lambda r: r["ts"]):
        latest[(r["role"], r["stack"], r["subject"]["vendor"])] = r["subject"]["model"]
    groups = {}
    for r in rows:
        key = (r["role"], r["stack"] or "-", r["subject"]["vendor"], r["subject"]["model"])
        groups.setdefault(key, []).append(r)
    entries = {}
    for (role, stack, vendor, model), rs in sorted(groups.items()):
        wsum = vsum = 0.0
        passes = counted = 0
        for r in rs:
            v = row_value(r, rules)
            if v is None:
                continue
            age = (now - datetime.datetime.fromisoformat(r["ts"])).total_seconds() / 86400
            w = 0.5 ** (age / rules["half_life_days"])
            wsum += w
            vsum += w * v
            counted += 1
            passes += r["outcome"] == "pass"
        machines = len({r["machine"] for r in rs})
        # a vendor may run different models per effort level: those in vendors.json are all current
        current = active_models(cfg.get("vendors", {}).get(vendor, {}))
        if model not in current and latest[(role, None if stack == "-" else stack, vendor)] != model:
            status = "stale"
        elif counted >= rules["min_samples"] and machines >= rules["min_machines"]:
            status = "confirmed"
        else:
            status = "provisional"
        times = [r["seconds"] for r in rs if r.get("seconds") is not None]
        costs = [r["cost_usd"] for r in rs if r.get("cost_usd") is not None]
        entries.setdefault((role, stack), []).append(dict(
            vendor=vendor, model=model, score=round(5 * vsum / wsum, 2) if wsum else None,
            pass_rate=round(passes / counted, 2) if counted else None, n=counted, errors=len(rs) - counted,
            machines=machines, blind_rate=round(sum(1 for r in rs if r.get("blind")) / len(rs), 2),
            avg_seconds=round(sum(times) / len(times)) if times else None,
            avg_cost_usd=round(sum(costs) / len(costs), 3) if costs else None, status=status))
    out = []
    for (role, stack), ranking in sorted(entries.items()):
        ranking.sort(key=lambda e: (e["status"] != "confirmed", e["status"] == "stale", -(e["score"] or 0)))
        top = ranking[0]
        out.append(dict(role=role, stack=stack, ranking=ranking,
                        recommend=top["vendor"] if top["status"] == "confirmed" else None))
    return {"v": 1, "generated": now.isoformat(timespec="seconds"),
            "rules": {k: rules[k] for k in ("weight_outcome", "min_samples", "min_machines", "half_life_days")},
            "entries": out}


def leaderboard_hint(cfg, role, stacks):
    p = data_dir(cfg) / "leaderboard.json"
    if not p.is_file():
        return None
    for e in read_json(p)["entries"]:
        if e["role"] == role and e["stack"] in (stacks or ["-"]) and e["recommend"]:
            return "%s (stack %s, score %s, n=%s)" % (e["recommend"], e["stack"], e["ranking"][0]["score"],
                                                    e["ranking"][0]["n"])
    return None


def cmd_score(a, cfg):
    rules = scoring_rules(cfg)
    if a.role not in cfg["roles"]:
        raise KitError("no role %s" % a.role)
    for v in (a.subject_vendor, a.judge_vendor):
        if v not in cfg["vendors"]:
            raise KitError("vendor %s is not in vendors.json" % v)
    if a.subject_vendor == a.judge_vendor:
        raise KitError("judge is the same vendor as subject (%s): self-judging, not recorded" % a.judge_vendor)
    scores = {}
    for part in a.scores.split(","):
        k, sep, v = part.partition("=")
        if not sep or not v.strip().isdigit() or not 1 <= int(v) <= 5:
            raise KitError("--scores must be name=1..5, invalid at %r" % part)
        scores[k.strip()] = int(v)
    if sorted(scores) != sorted(rules["criteria"]):
        raise KitError("--scores must contain exactly: %s" % ", ".join(rules["criteria"]))
    row = write_score(cfg, workflow=a.workflow, step=a.step, role=a.role, stack=a.stack, level=a.level,
                      subject=dict(vendor=a.subject_vendor, model=a.subject_model),
                      judge=dict(vendor=a.judge_vendor, model=a.judge_model), blind=not a.not_blind,
                      task_file=a.task_file, scores=scores, outcome=a.outcome, seconds=a.seconds, cost_usd=a.cost_usd)
    v = row_value(row, rules)
    print("scored: %s -> %s/scores/%s.jsonl (score %s)%s" % (a.role, data_dir(cfg), row["machine"], "-" if v is None else round(5 * v, 2),
          "" if row["blind"] else "  WARNING: not blind"))
    return 0


def write_score(cfg, task_file, stack, **f):
    task_hash = hashlib.sha256(Path(task_file).read_bytes()).hexdigest()[:12]
    m = machine_id()
    ts = datetime.datetime.now().isoformat(timespec="seconds")
    row = dict(v=1, id=hashlib.sha256(("%s%s%s%s%s" % (m, task_hash, f["step"], ts, f["subject"]["vendor"] + f["judge"]["vendor"])
                                       ).encode()).hexdigest()[:16],
               ts=ts, machine=m, workflow=f["workflow"], step=f["step"], role=f["role"],
               stack=None if stack in (None, "", "none") else stack, level=f.get("level"),
               subject=f["subject"], judge=f["judge"], blind=f["blind"], task_hash=task_hash, scores=f["scores"],
               outcome=f["outcome"], seconds=f.get("seconds"), cost_usd=f.get("cost_usd"))
    d = data_dir(cfg) / "scores"
    d.mkdir(parents=True, exist_ok=True)
    with open(d / ("%s.jsonl" % m), "a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    return row


def vendor_model(vcfg, effort="medium"):
    """Model label for score rows. Fixed in cmd, or a vendor-level "model", or the model of this effort level."""
    cmd = vcfg.get("cmd", [])
    for i, c in enumerate(cmd[:-1]):
        if c in ("--model", "-m") and "{" not in cmd[i + 1]:
            return cmd[i + 1]
    return vcfg.get("model") or (vcfg.get("effort") or {}).get(effort, {}).get("model") or "default"


def active_models(vcfg):
    return {vendor_model(vcfg, e) for e in EFFORTS}


def parse_candidate(text):
    """vendor:model=path:pass|fail|error"""
    head, sep, rest = text.partition("=")
    vendor, _, model = head.partition(":")
    path, _, outcome = rest.rpartition(":")
    if not sep or not vendor or not model or outcome not in ("pass", "fail", "error") or not path:
        raise KitError("--candidate must be vendor:model=path:pass|fail|error, got: %r" % text)
    return dict(vendor=vendor, model=model, path=Path(path).resolve(), outcome=outcome)


def cmd_blind(a, cfg):
    """Anonymous cross-judging: shuffle submissions into A/B/C, each judge scores every submission except its own vendor's, the engine keeps the map."""
    import random
    rules = scoring_rules(cfg)
    if a.role not in cfg["roles"]:
        raise KitError("no role %s" % a.role)
    cands = [parse_candidate(c) for c in a.candidate]
    if len(cands) < 2:
        raise KitError("at least 2 --candidate required")
    for c in cands:
        if c["vendor"] not in cfg["vendors"]:
            raise KitError("vendor %s is not in vendors.json" % c["vendor"])
        if not c["path"].is_file():
            raise KitError("file not found: %s" % c["path"])
        hits = blind_hits(cfg, c["path"].read_text(encoding="utf-8", errors="replace"))
        if hits:
            raise KitError("submission %s reveals a vendor/model name (%s): remove it and rerun" % (c["path"].name, ", ".join(hits)))
    spec = Path(a.task_file).resolve()
    jrole = cfg["roles"]["blind_judge"]
    judges = [v for v in jrole["vendors"] if v in cfg["vendors"] and resolve_bin(cfg["vendors"][v])]
    if a.judges:
        judges = [v for v in judges if v in a.judges.split(",")]
    task = Path(a.task_dir).resolve()
    bdir = task / "blind"
    if bdir.exists():
        raise KitError("%s already exists: use a new task dir for each blind run" % bdir)
    bdir.mkdir(parents=True)
    random.SystemRandom().shuffle(cands)
    letters = [chr(ord("A") + i) for i in range(len(cands))]
    for L, c in zip(letters, cands):
        shutil.copyfile(str(c["path"]), str(bdir / ("%s%s" % (L, c["path"].suffix or ".md"))))
        c["file"] = bdir / ("%s%s" % (L, c["path"].suffix or ".md"))
    state = state_dir(task)
    (state / "blind_map.json").write_text(json.dumps({L: dict(c, path=str(c["path"]), file=str(c["file"]))
                                                     for L, c in zip(letters, cands)}, indent=2), encoding="utf-8")
    plan = {}
    for j in judges:
        mine = [L for L, c in zip(letters, cands) if c["vendor"] != j]
        if mine:
            plan[j] = mine
    orphan = [L for L in letters if not any(L in v for v in plan.values())]
    if orphan:
        raise KitError("submission %s has no judge from a different vendor (usable judges: %s)" % (",".join(orphan), ",".join(judges) or "-"))
    timeout = cfg["policy"]["timeout_minutes"] * 60
    effort = a.effort or "medium"
    got = {}  # letter -> list of (judge, scores)
    for k, (j, mine) in enumerate(sorted(plan.items()), 1):
        vcfg = cfg["vendors"][j]
        out = bdir / ("judge%d.json" % k)  # file name does not reveal the judge vendor
        body = "%s\n\n## Task\n\nWorking directory: %s\nOutput file: %s\n\nSpec: %s\nCandidates:\n%s\n" % (
            jrole["body"].rstrip(), task, out, spec, "\n".join("- %s: %s" % (L, bdir / cands[letters.index(L)]["file"].name) for L in mine))
        pf = bdir / ("judge%d.prompt.md" % k)
        pf.write_text(body, encoding="utf-8")
        cmd = build_cmd(vcfg, resolve_bin(vcfg), jrole["access"], effort, task,
                        "Read your full instructions from %s and follow them exactly." % pf)
        stdout_p = state / ("blind.judge%d.%s.log" % (k, j))
        start = time.time()
        try:
            with open(stdout_p, "wb") as so, open(str(stdout_p) + ".err", "wb") as se:
                rc = subprocess.run(cmd, cwd=str(task), stdin=subprocess.DEVNULL, stdout=so, stderr=se,
                                    timeout=timeout).returncode
        except (subprocess.TimeoutExpired, OSError) as e:
            rc = str(e)
        try:
            res = read_json(out)
        except (OSError, ValueError):
            res = None
        append_log(task, step="blind", role="blind_judge", vendor=j, status="ok" if res else "fail", exit=rc,
                   seconds=round(time.time() - start), judge_slot=k, **read_usage(vcfg, stdout_p))
        if not res:
            print("FAIL: judge%d exit=%s, could not read %s (log %s)" % (k, rc, out.name, stdout_p))
            continue
        for L in mine:
            sc = res.get(L) or {}
            scores = {c: sc.get(c) for c in rules["criteria"]}
            if not all(isinstance(v, int) and 1 <= v <= 5 for v in scores.values()):
                print("FAIL: judge%d scored %s in a bad format, skipped" % (k, L))
                continue
            got.setdefault(L, []).append((j, scores))
    if not got:
        print("FAIL: no judge returned a valid result")
        return EXIT_FAIL
    print("| Submission | Judge | " + " | ".join(rules["criteria"]) + " | Score |")
    print("|---|---|" + "---|" * (len(rules["criteria"]) + 1))
    for L, c in zip(letters, cands):
        for j, scores in got.get(L, []):
            row = write_score(cfg, task_file=spec, stack=a.stack, workflow=a.workflow, step=a.step, role=a.role,
                              level=a.level, subject=dict(vendor=c["vendor"], model=c["model"]),
                              judge=dict(vendor=j, model=vendor_model(cfg["vendors"][j], effort)), blind=True,
                              scores=scores, outcome=c["outcome"])
            v = row_value(row, rules)
            print("| %s | judge%d | %s | %s |" % (L, sorted(plan).index(j) + 1, " | ".join(str(scores[x]) for x in rules["criteria"]),
                                                "-" if v is None else round(5 * v, 2)))
    print("\nUnblinded map (after scores were recorded): " + ", ".join("%s=%s/%s" % (L, c["vendor"], c["model"]) for L, c in zip(letters, cands)))
    print("Written to %s/scores/%s.jsonl; commit + push it to the leaderboard branch so CI rebuilds the table." % (data_dir(cfg), machine_id()))
    return 0


# ---------- panel: several vendors grade each eval item pass/fail; consensus assists the human grader ----------

PANEL_MODES = ("auto", "auto-pass", "human")
PANEL_FIELDS = ("id", "category", "question", "expected", "answer", "context")  # only these fields reach judges


def valid_votes(votes):
    return {j: x["verdict"] for j, x in votes.items() if isinstance(x, dict) and x.get("verdict") in ("pass", "fail")}


def panel_decide(votes, mode, min_agree=1.0, min_judges=2):
    """votes {judgeK: {verdict, reason}} -> pass | fail | human. auto: consensus pass/fail decides;
    auto-pass: only pass is auto-accepted; human (default before calibration): always a human, judge votes are advisory."""
    vs = list(valid_votes(votes).values())
    if mode not in ("auto", "auto-pass") or len(vs) < min_judges:
        return "human"
    share = vs.count("pass") / len(vs)
    if share >= min_agree:
        return "pass"
    if mode == "auto" and 1 - share >= min_agree:
        return "fail"
    return "human"


def cohen_kappa(a, b):
    """Agreement between two graders corrected for chance. A single label with full agreement: 1.0."""
    n = len(a)
    if not n:
        return None
    po = sum(x == y for x, y in zip(a, b)) / n
    pe = sum((a.count(c) / n) * (b.count(c) / n) for c in set(a) | set(b))
    if pe >= 1:
        return 1.0 if po == 1 else 0.0
    return (po - pe) / (1 - pe)


def _agree_block(rows, labels, min_agree):
    pairs, decided, correct, blind = {}, 0, 0, []
    for r in rows:
        lab = labels[r["id"]]
        valid = valid_votes(r["votes"])
        for j, verdict in valid.items():
            pairs.setdefault(j, ([], []))
            pairs[j][0].append(verdict)
            pairs[j][1].append(lab)
        d = panel_decide(r["votes"], "auto", min_agree)
        if d != "human":
            decided += 1
            correct += d == lab
        if len(valid) >= 2 and len(set(valid.values())) == 1 and next(iter(valid.values())) != lab:
            blind.append(r["id"])
    judges = {j: {"n": len(x), "pct": sum(p == q for p, q in zip(x, y)) / len(x), "kappa": cohen_kappa(x, y)}
              for j, (x, y) in sorted(pairs.items())}
    return {"n": len(rows), "judges": judges, "panel": {"decided": decided, "correct": correct},
            "shared_blind_spots": blind}


def panel_agreement(votes, labels, min_agree=1.0):
    """Compare judge votes with human labels: per judge (% and kappa), panel in auto mode (how many items decided, how many right),
    shared blind spots (all judges agree but contradict the human). Only items labeled pass/fail count."""
    labeled = [r for r in votes if labels.get(r["id"]) in ("pass", "fail")]
    cats = {}
    for r in labeled:
        cats.setdefault(r["category"], []).append(r)
    seen = {r["id"] for r in votes}
    return {"min_agree": min_agree,
            "overall": _agree_block(labeled, labels, min_agree),
            "categories": {c: _agree_block(rs, labels, min_agree) for c, rs in sorted(cats.items())},
            "unlabeled": len(votes) - len(labeled),
            "missing_votes": sorted(i for i in labels if i not in seen)}


def read_jsonl(path):
    return [json.loads(l) for l in Path(path).read_text(encoding="utf-8").splitlines() if l.strip()]


def cmd_panel(a, cfg):
    """Each judge (a different vendor from the system under test) grades every item pass/fail; decided by category mode; the rest go to the human queue."""
    import random
    if not 0.5 < a.min_agree <= 1:
        raise KitError("--min-agree must be > 0.5 and <= 1")
    if "eval_judge" not in cfg["roles"]:
        raise KitError("missing role eval_judge")
    rows = read_jsonl(a.results)
    ids = [r.get("id") for r in rows]
    if not rows or any(not r.get("id") or not r.get("category") or "answer" not in r for r in rows):
        raise KitError("results must be jsonl, each line with id, category, answer")
    if len(set(ids)) != len(ids):
        raise KitError("duplicate id in results")
    modes = read_json(Path(a.modes)) if a.modes else {}
    bad = [m for m in modes.values() if m not in PANEL_MODES]
    if bad:
        raise KitError("unknown mode: %s (only %s)" % (bad[0], ", ".join(PANEL_MODES)))
    rubric = Path(a.rubric).resolve()
    if not rubric.is_file():
        raise KitError("rubric not found: %s" % rubric)
    jrole = cfg["roles"]["eval_judge"]
    judges = [v for v in jrole["vendors"] if v in cfg["vendors"] and resolve_bin(cfg["vendors"][v])]
    if a.judges:
        judges = [v for v in judges if v in a.judges.split(",")]
    judges = [v for v in judges if v != a.system_vendor]  # same vendor as the system: self-praise bias
    if len(judges) < 2:
        raise KitError("need at least 2 judges from vendors other than the system under test (usable: %s)" % (",".join(judges) or "-"))
    task = Path(a.task_dir).resolve()
    pdir = task / "panel"
    if pdir.exists():
        raise KitError("%s already exists: use a new task dir for each panel run" % pdir)
    pdir.mkdir(parents=True)
    items = pdir / "items.jsonl"
    items.write_text("".join(json.dumps({k: r[k] for k in PANEL_FIELDS if k in r}, ensure_ascii=False) + "\n"
                             for r in rows), encoding="utf-8")
    random.SystemRandom().shuffle(judges)
    slots = {j: "judge%d" % k for k, j in enumerate(judges, 1)}
    state = state_dir(task)
    (state / "panel_map.json").write_text(json.dumps({s: {"vendor": j, "model": vendor_model(cfg["vendors"][j], a.effort or "medium")}
                                                      for j, s in slots.items()}, indent=2), encoding="utf-8")
    timeout = cfg["policy"]["timeout_minutes"] * 60
    got = {r["id"]: {} for r in rows}
    for j, slot in slots.items():
        vcfg = cfg["vendors"][j]
        out = pdir / ("%s.json" % slot)
        body = "%s\n\n## Task\n\nWorking directory: %s\nOutput file: %s\n\nRubric: %s\nItems: %s\n" % (
            jrole["body"].rstrip(), task, out, rubric, items)
        pf = pdir / ("%s.prompt.md" % slot)
        pf.write_text(body, encoding="utf-8")
        cmd = build_cmd(vcfg, resolve_bin(vcfg), jrole["access"], a.effort or "medium", task,
                        "Read your full instructions from %s and follow them exactly." % pf)
        stdout_p = state / ("panel.%s.%s.log" % (slot, j))
        start = time.time()
        try:
            with open(stdout_p, "wb") as so, open(str(stdout_p) + ".err", "wb") as se:
                rc = subprocess.run(cmd, cwd=str(task), stdin=subprocess.DEVNULL, stdout=so, stderr=se,
                                    timeout=timeout).returncode
        except (subprocess.TimeoutExpired, OSError) as e:
            rc = str(e)
        try:
            res = read_json(out)
        except (OSError, ValueError):
            res = None
        append_log(task, step="panel", role="eval_judge", vendor=j, status="ok" if isinstance(res, dict) else "fail",
                   exit=rc, seconds=round(time.time() - start), judge_slot=slot, **read_usage(vcfg, stdout_p))
        if not isinstance(res, dict):
            print("FAIL: %s exit=%s, could not read %s" % (slot, rc, out.name))
            continue
        for i in got:
            x = res.get(i)
            if isinstance(x, dict) and x.get("verdict") in ("pass", "fail"):
                got[i][slot] = {"verdict": x["verdict"], "reason": str(x.get("reason", ""))[:500]}
    if not any(got.values()):
        print("FAIL: no judge returned valid votes")
        return EXIT_FAIL
    default = modes.get("_default", "human")
    votes = []
    for r in rows:
        mode = modes.get(r["category"], default)
        votes.append({"id": r["id"], "category": r["category"], "mode": mode, "votes": got[r["id"]],
                      "decision": panel_decide(got[r["id"]], mode, a.min_agree)})
    (pdir / "votes.jsonl").write_text("".join(json.dumps(v, ensure_ascii=False) + "\n" for v in votes), encoding="utf-8")
    by_id = {r["id"]: r for r in rows}
    queue = [v for v in votes if v["decision"] == "human"]
    queue.sort(key=lambda v: (len(set(valid_votes(v["votes"]).values())) < 2, v["category"], v["id"]))  # split-vote items first
    lines = ["# Human grading queue (%d/%d items)\n" % (len(queue), len(votes)),
             "Items where judges disagree come first. Judge votes are advisory: the final label is the human's.\n"]
    for v in queue:
        r = by_id[v["id"]]
        lines.append("## %s (%s, mode %s)\n" % (v["id"], v["category"], v["mode"]))
        for k in ("question", "expected", "answer"):
            if k in r:
                lines.append("**%s:** %s\n" % (k, r[k]))
        lines += ["- %s: %s - %s" % (s, x["verdict"], x["reason"]) for s, x in sorted(v["votes"].items())]
        lines.append("- human: \n")
    (pdir / "human_queue.md").write_text("\n".join(lines), encoding="utf-8")
    print("| Category | Items | pass | fail | human |")
    print("|---|---|---|---|---|")
    for c in sorted({v["category"] for v in votes}):
        vs = [v["decision"] for v in votes if v["category"] == c]
        print("| %s | %d | %d | %d | %d |" % (c, len(vs), vs.count("pass"), vs.count("fail"), vs.count("human")))
    print("\nHuman must review %d/%d items: %s" % (len(queue), len(votes), pdir / "human_queue.md"))
    return 0


def cmd_agree(a, cfg):
    """Compute judge/panel agreement vs human labels from panel/votes.jsonl; anonymous judge1..N table for judge_calibrator."""
    pdir = Path(a.task_dir).resolve() / "panel"
    if not (pdir / "votes.jsonl").is_file():
        raise KitError("%s not found: run kit.py panel first" % (pdir / "votes.jsonl"))
    labels = {}
    for x in read_jsonl(a.labels):
        if x.get("label") not in ("pass", "fail") or not x.get("id"):
            raise KitError("labels: each line needs id and label pass|fail (%s)" % json.dumps(x, ensure_ascii=False)[:80])
        labels[x["id"]] = x["label"]
    t = panel_agreement(read_jsonl(pdir / "votes.jsonl"), labels, a.min_agree)
    t["min_samples"] = a.min_samples
    (pdir / "agreement.json").write_text(json.dumps(t, indent=2, ensure_ascii=False), encoding="utf-8")

    def pct(x):
        return "-" if x is None else "%d%%" % round(100 * x)

    def kap(x):
        return "-" if x is None else "%.2f" % x
    lines = ["# Judge vs human agreement (panel auto, min_agree %s)\n" % a.min_agree,
             "| Category | Samples | Judge | % agree | kappa | Panel decided | Panel correct | Shared blind spots |",
             "|---|---|---|---|---|---|---|---|"]
    for name, b in [("(all)", t["overall"])] + list(t["categories"].items()):
        few = " (few samples)" if b["n"] < a.min_samples else ""
        p = b["panel"]
        for k, (j, s) in enumerate(sorted(b["judges"].items())):
            lines.append("| %s | %s | %s | %s | %s | %s | %s | %s |" % (
                name + few if k == 0 else "", b["n"] if k == 0 else "", j, pct(s["pct"]), kap(s["kappa"]),
                "%d/%d" % (p["decided"], b["n"]) if k == 0 else "",
                ("%d/%d" % (p["correct"], p["decided"]) if p["decided"] else "-") if k == 0 else "",
                (", ".join(b["shared_blind_spots"]) or "0") if k == 0 else ""))
    lines.append("\nUnlabeled items: %d. Labels without votes: %s." % (t["unlabeled"], ", ".join(t["missing_votes"]) or "0"))
    (pdir / "agreement.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0


def cmd_aggregate(a, cfg):
    board = aggregate(cfg, read_scores(cfg))
    text = json.dumps(board, ensure_ascii=False, indent=2) + "\n"
    p = data_dir(cfg) / "leaderboard.json"
    if a.check:
        if not p.is_file() or p.read_text(encoding="utf-8") != text:
            print("leaderboard.json is stale, run kit.py aggregate")
            return EXIT_FAIL
        print("leaderboard.json up to date")
        return 0
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    print("leaderboard: %d role/stack rows" % len(board["entries"]))
    return 0


# ---------- commands ----------

def get_step(cfg, wname, sid):
    wf = cfg["workflows"].get(wname)
    if not wf:
        raise KitError("no workflow %s (available: %s)" % (wname, ", ".join(cfg["workflows"])))
    for s in wf["steps"]:
        if s["id"] == sid:
            return wf, s
    raise KitError("workflow %s has no step %s" % (wname, sid))


def cmd_validate(a, cfg):
    errs = validate(cfg)
    for e in errs:
        print("ERROR " + e)
    print("%d role, %d vendor, %d workflow, %d stack: %s" % (
        len(cfg["roles"]), len(cfg["vendors"]), len(cfg["workflows"]), len(cfg["stacks"]), "FAIL" if errs else "OK"))
    return EXIT_USAGE if errs else 0


def cmd_plan(a, cfg):
    wf = cfg["workflows"].get(a.workflow)
    if not wf:
        raise KitError("no workflow %s" % a.workflow)
    if a.level not in wf["levels"]:
        raise KitError("level %s is not in the workflow (available: %s)" % (a.level, ", ".join(wf["levels"])))
    stack = pick_stack(cfg, a.workdir, a.stack)
    print("# %s, level %s (effort %s): %s" % (a.workflow, a.level, wf["effort"][a.level], wf["levels"][a.level]))
    print("stack: %s" % (",".join(stack) or "- (none detected; set with --stack if needed)"))
    for st in stack:
        if cfg["stacks"][st]["notes"].get("lead"):
            print("\n## Lead notes (stack %s)\n%s\n" % (st, cfg["stacks"][st]["notes"]["lead"]))
    n = 0
    for s in wf["steps"]:
        if s.get("levels") and a.level not in s["levels"]:
            continue
        s = apply_stack(cfg, stack, s)[0]
        n += 1
        when = {} if a.level in (s.get("always_levels") or []) else s.get("when") or {}
        cond = "; ".join("%s=%s" % (k, when[k]) for k in sorted(when))
        if "lead" in s:
            marks = [" [gate:%s]" % s["gate"]] if s.get("gate") else []
            marks += [{"mutation": " [kit.py mutate]", "lint": " [kit.py lint]", "verify": " [kit.py verify]"}.get(s["check"], " [kit.py check: %s]" % s["check"])] if s.get("check") else []
            marks += [" [must leave: %s]" % ", ".join(s["needs"])] if s.get("needs") else []
            print("%d. %s [lead]%s %s" % (n, s["id"], "".join(marks), s["lead"]))
            continue
        try:
            vs = candidates(cfg, s["role"], [], a.lead, same_ok=bool(cfg["policy"].get("same_vendor_fallback")))
            pick = "%s (others: %s)" % (vs[0], ", ".join(vs[1:]) or "-")
        except KitError as e:
            pick = "ERROR: %s" % e
        hint = leaderboard_hint(cfg, s["role"], stack)
        print("%d. %s [role %s] -> %s, output %s%s%s" % (n, s["id"], s["role"], pick, s["output"],
                                                       "\n     leaderboard suggests: " + hint if hint else "",
                                                       "\n     condition: " + cond if cond else ""))
    print("Note: the actual vendor also depends on must_differ_from against the task log.")
    if os.environ.get("EKCODE_THREAD_ID"):
        print("Note: this session runs in EK Code. With a delegate_task tool, add --delegate to every 'run', so the user sees each worker (docs/delegate.md).")
    return 0


def only_registers(root, name, head, tracked):
    """True for an __init__.py that kept its lines and does nothing but import tests."""
    p = root / name
    try:
        body = ast.parse(p.read_bytes()).body
        kept = p.read_text(encoding="utf-8").splitlines()
    except (OSError, SyntaxError, ValueError):
        return False
    in_head = head and name in tracked and git(root, "ls-tree", "--name-only", head, "--", name).strip()
    old = git(root, "show", "%s:%s" % (head, name)).splitlines() if in_head else []
    return p.name == "__init__.py" and bool(body) and all(isinstance(n, (ast.Import, ast.ImportFrom)) for n in body) and set(old) <= set(kept)


def after_run(cfg, role, root, task, head, before, tracked, out, strict, ok, a):
    """What the engine checks after every attempt -> (fields for the log, reasons to stop). A failed attempt: access only."""
    gate, stop = {}, []
    if ok and role.get("verdict"):
        gate["verdict"] = read_verdict(out)
        if gate["verdict"] is None:
            stop.append("the result has no 'VERDICT: PASS|CONDITIONS|FAIL' line")
        elif gate["verdict"] == "FAIL":
            stop.append("verdict FAIL")
    if not root:
        return gate, stop
    now = changes(root, task, head or EMPTY_TREE)
    touched = sorted(n for n in set(before) | set(now) if before.get(n, "same") != now.get(n, "same"))
    if not ok and touched and role["access"] != "read-only":
        gate["left_edits"], gate["left_from"] = touched, {n: before.get(n, "same") for n in touched}
    if head_of(root) != head:
        touched.append("HEAD (a commit was made)")
    if role["access"] == "write-tests":
        tracked = tracked | set(git_names(root, task, "ls-files", "-z"))
        judge = role.get("verdict")  # a judge adds tests of its own; it may not touch the ones it judges, nor code not committed yet
        half = {n for e in failed_since(read_log(task), a.step or a.role) for n, was in (e.get("left_from") or {}).items() if was == "same"} - tracked  # new files of a worker that stopped
        old_tests = [n for n in touched if (n in tracked or n in before) and n not in half and is_test(n, cfg) and not only_registers(root, n, head, tracked)]
        touched = [n for n in touched if n.startswith("HEAD ") or ((judge or n in tracked) and not is_test(n, cfg))]
        if judge:
            bad = ([] if a.role else lock_problems(root, task)) or ["%s was changed" % n for n in old_tests]
            if bad:
                gate["tests_changed"] = bad
                stop.append("role %s may only add tests: %s" % (role["name"], "; ".join(bad)))
            elif ok and not a.role:
                lock_tests(cfg, root, task)
        elif ok and not touched and not a.role and lock_path(task).is_file():
            lock_path(task).unlink()  # the test writer may change tests: lock them again at the next red check or coder run
    if role["access"] != "write-code" and touched:
        gate["touched"] = touched
        stop.append("role %s (%s) changed: %s. Restore these files and rerun the step" % (role["name"], role["access"], ", ".join(touched[:10])))
    if ok and role["access"] == "write-code" and not a.role:
        bad = lock_problems(root, task)
        if bad:
            gate["tests_changed"] = bad
            print("NOTE: locked tests changed: " + "; ".join(bad))
            if strict:
                stop.append("the coder may not change locked tests. Restore them, or let the test writer change them")
    gate["tree"] = tree_id(root, task, a.base)
    return gate, stop


def cmd_check(a, cfg):
    """Run the test command here, so red and green are facts in the log instead of the lead's word."""
    wf, step = get_step(cfg, a.workflow, a.step)
    if step.get("check") not in ("red", "green"):
        raise KitError("step %s has no red/green check" % step["id"])
    if a.level not in wf["levels"]:
        raise KitError("level %s is not in the workflow" % a.level)
    task, workdir, want = Path(a.task_dir).resolve(), Path(a.workdir).resolve(), step["check"]
    task.mkdir(parents=True, exist_ok=True)
    root, log = git_root(workdir), state_dir(task) / ("%s.check.log" % step["id"])
    repair(root)
    late = lint_missing(wf, step, a.level, read_log(task), tree_id(root, task, a.base))
    if late:
        print("BLOCKED: %s. It is cheaper than the tests, so it goes first." % late)
        return EXIT_BLOCKED
    start = time.time()
    rc = run_shell(a.cmd_line, workdir, log, cfg["policy"]["timeout_minutes"] * 60)
    text = log.read_text(encoding="utf-8", errors="replace")
    some, none = bool(SOME_TESTS.search(text)), bool(NO_TESTS.search(text))
    counted = some and not none  # both: one suite ran nothing, a person looks at it
    if want == "green":
        why = "exit %s, expected 0" % rc if rc != 0 else "no test ran" if none and not some else None
    else:
        why = {0: "the tests pass, expected them to fail", "timeout": "timeout", 126: "command cannot run", 127: "command not found",
               9009: "command not found"}.get(rc)
        if rc == 1 and os.name == "nt" and "is not recognized as an internal or external command" in text:
            why = "command not found"
    if want == "red" and not why and root:
        lock_tests(cfg, root, task)
    append_log(task, step=step["id"], role=None, vendor=None, level=a.level, status="fail" if why else "ok", check=want, exit=rc, counted=counted,
               cmd=a.cmd_line, seconds=round(time.time() - start), tree=tree_id(root, task, a.base), reason=why)
    print("\n".join(text.splitlines()[-30:]))
    print("%s: %s, exit=%s, full output: %s" % ("BLOCKED" if why else "OK", why or want, rc, log))
    if want == "red" and not why:
        print("Read the output: the new tests must fail because the behaviour is missing, not because of a typo or a broken import.")
    return EXIT_BLOCKED if why else 0


def cmd_lint(a, cfg):
    """Problems on changed lines, and new tests without a reason. No AI call."""
    wf = cfg["workflows"].get(a.workflow)
    step = next((s for s in wf["steps"] if s.get("check") == "lint"), None) if wf else None
    if not step or a.level not in wf["levels"]:
        raise KitError("needs a workflow with a lint step and a level of that workflow")
    task, workdir = Path(a.task_dir).resolve(), Path(a.workdir).resolve()
    root = git_root(workdir)
    if not root:
        raise KitError("lint needs a git repo")
    repair(root)
    real, log, start, tree = root.resolve(), state_dir(task) / "lint.log", time.time(), tree_id(root, task, a.base)
    changed = sorted(n for n, sha in changes(root, task, a.base).items() if sha and (root / n).is_file())
    names = [os.path.relpath(real / n, workdir) for n in changed]
    touched = set(changed)

    def resolve(name):
        p = os.path.join(workdir, name)
        try:
            return Path(p).resolve().relative_to(real).as_posix() if os.path.isfile(p) else None
        except (ValueError, OSError):
            return None

    added = functools.lru_cache(None)(lambda name: added_lines(root, task, a.base, name))
    stop, new, older = [], [], 0
    tools = ["--cmd"] if a.cmd_line else static_checks.configured_linters(root)
    for tool in tools:
        if a.cmd_line:
            cmd = "" if "{files}" in a.cmd_line and not names else a.cmd_line.replace("{files}", static_checks.quote(names))
        else:
            cmd = static_checks.linter_command(tool, root, names)
        if not cmd:
            stop += ["%s is configured in this repo but not installed here: install it, or give the command with --cmd" % tool] if cmd is None else []
            continue
        rc = run_shell(cmd, workdir, log, cfg["policy"]["timeout_minutes"] * 60)
        text = log.read_text(encoding="utf-8", errors="replace")
        found = static_checks.problems(text, resolve)
        fresh = [x for x in found if x[0] in touched and x[1] in added(x[0])]
        older += len(found) - len(fresh)
        if rc == 0:
            continue
        new += [x[2] for x in fresh]
        if rc == "timeout":
            stop.append("%s: timeout" % tool)
        elif not found or rc < 0 or rc > 125 or not a.cmd_line and rc != 1:  # above 125: killed or not started. 1 = problems found, for the linters known here
            print("\n".join(text.splitlines()[-30:]))
            stop.append("%s failed (exit %s) and its output cannot be trusted: the command did not run, or prints no 'file:line: text'" % (tool, rc))
    missing = tests_without_reason(cfg, wf, root, task, a.base)[0]
    if tree_id(root, task, a.base) != tree:  # the linter never saw them
        stop.append("files changed while lint was running")
    bad = bool(stop or new or missing)
    append_log(task, step=step["id"], role=None, vendor=None, level=a.level, status="fail" if bad else "ok", check="lint", tools=tools, cmd=a.cmd_line,
               new=len(new), older=older, no_reason=missing, seconds=round(time.time() - start), tree=tree)
    for title, items in (("Problems on changed lines", new), ("New tests without a reason (AC number, or 'Actor:', 'Bug:', 'Mutant:' in the docstring or a comment)", missing)):
        if items:
            print("%s:\n%s" % (title, "\n".join("- " + x for x in items)))
    if older:
        print("%d older problem(s) on lines this change did not touch: not blocking" % older)
    if not tools:
        print("NO LINT: this repo has no linter the engine knows. Ask the user whether to add one; the work goes on meanwhile.")
    print("BLOCKED: %s" % ("; ".join(stop) or "fix these, then run it again") if bad else "OK: lint")
    return EXIT_BLOCKED if bad else 0


def cmd_verify(a, cfg):
    """Run the repo's own check of the real app. No AI call."""
    wf = cfg["workflows"].get(a.workflow)
    step = next((s for s in wf["steps"] if s.get("check") == "verify"), None) if wf else None
    if not step or a.level not in wf["levels"]:
        raise KitError("needs a workflow with a verify step and a level of that workflow")
    task, root = Path(a.task_dir).resolve(), git_root(a.workdir)
    if not root:
        raise KitError("verify needs a git repo")
    repair(root)
    script = next((n for n in VERIFY_SCRIPTS if (root / n).is_file()), None)
    cmd = a.cmd_line or script and static_checks.quote([sys.executable if script.endswith(".py") else "sh", script])
    entry = dict(step=step["id"], role=None, vendor=None, level=a.level, check="verify", cmd=cmd, tree=tree_id(root, task, a.base))
    if not cmd:
        append_log(task, status="ok", **entry)
        print("NO VERIFY: the repo has no %s. Say so in the report and ask whether to add one; the work goes on." % " or ".join(VERIFY_SCRIPTS))
        return 0
    log, begin = state_dir(task) / "verify.log", time.time()
    env = dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
    rc = run_shell(cmd, root, log, cfg["policy"]["timeout_minutes"] * 60, env)
    lines = [ln for ln in log.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip()] if log.is_file() else []
    append_log(task, status="fail" if rc else "ok", exit=rc, last=lines[-1].strip() if lines else "", seconds=round(time.time() - begin), **entry)
    print("\n".join(lines[-40:]))
    print("%s: verify, exit=%s, full output: %s" % ("BLOCKED" if rc else "OK", rc, log))
    return EXIT_BLOCKED if rc else 0


def cmd_checks(a, cfg):
    """The checks that cost no AI call, cheapest first. Stops at the first one that does not pass."""
    wf = cfg["workflows"].get(a.workflow)
    if not wf or a.level not in wf["levels"]:
        raise KitError("no workflow %s with level %s" % (a.workflow, a.level))
    task = Path(a.task_dir).resolve()
    cmds = dict(read_start(task).get("cmds") or {}, **{k: v for k, v in (
        ("green", a.cmd_line), ("mutation", a.narrow), ("lint", a.lint_cmd), ("verify", a.verify_cmd)) if v})
    steps = {s["check"]: s["id"] for s in steps_at(wf, a.level) if s.get("check")}
    if "green" in steps and not cmds.get("green"):
        raise KitError("give the full test command once with --cmd; it is remembered")
    save_start(task, cmds=cmds)
    for check, run in (("lint", cmd_lint), ("green", cmd_check), ("verify", cmd_verify), ("mutation", cmd_mutate)):
        if check not in steps:
            continue
        print("== %s" % steps[check], flush=True)
        cmd = cmds.get(check) or (cmds.get("green") if check == "mutation" else None)
        if not cmd and check == "mutation":
            raise KitError("give a test command with --narrow or --cmd")
        rc = run(argparse.Namespace(**dict(vars(a), step=steps[check], cmd_line=cmd, max=MAX_MUTANTS)), cfg)
        if rc:
            print("STOPPED at %s (exit %d): fix it, then run 'kit.py checks' again" % (steps[check], rc))
            return rc
    print("OK: every check that needs no AI passed")
    return 0


def cmd_mutate(a, cfg):
    """Break the changed lines on purpose, one at a time, and list what no test noticed. No AI call."""
    wf = cfg["workflows"].get(a.workflow)
    step = next((s for s in wf["steps"] if s.get("check") == "mutation"), None) if wf else None
    if not step or a.level not in wf["levels"] or a.max < 1:
        raise KitError("needs a workflow with a mutation step, a level of that workflow and --max >= 1")
    task, workdir = Path(a.task_dir).resolve(), Path(a.workdir).resolve()
    root = git_root(workdir)
    if not root:
        raise KitError("mutate needs a git repo")
    task.mkdir(parents=True, exist_ok=True)
    with only_mutation(root):
        restore_original(root)
        return try_mutants(a, cfg, step, task, workdir, root)


def try_mutants(a, cfg, step, task, workdir, root):
    stacks, log = pick_stack(cfg, workdir, a.stack), state_dir(task) / "mutation.log"
    tree, start, limit = tree_id(root, task, a.base), time.time(), cfg["policy"]["timeout_minutes"] * 60
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    entry = dict(step=step["id"], role=None, vendor=None, level=a.level, check="mutation", cmd=a.cmd_line, tree=tree)

    def passes(when):
        rc = run_shell(a.cmd_line, workdir, log, limit, env)
        if rc == 0:
            return True
        append_log(task, status="fail", reason="tests fail " + when, exit=rc, **entry)
        print("\n".join(log.read_text(encoding="utf-8", errors="replace").splitlines()[-30:]))
        print("BLOCKED: the tests must pass %s, exit=%s" % (when, rc))
        return False

    found, other = find_mutants(cfg, stacks, root, task, a.base)
    if not passes("without any change"):
        return EXIT_BLOCKED
    each = min(limit, max(60, 5 * (time.time() - start)))
    chosen = mutation.pick(found, a.max)
    for n, m in enumerate(chosen, 1):
        p = root / m["path"]
        if tree_id(root, task, a.base) != tree:  # also a file that became a link
            raise KitError("files changed during the run: do not edit the worktree while it runs, then start again")
        fault = m.pop("source").encode("utf-8")
        save_original(root, m["path"], fault)
        stamp = p.stat().st_mtime_ns + n * 2 * 10 ** 9  # its own time per mutant, so no cached bytecode of another version is used
        try:
            p.write_bytes(fault)
            os.utime(p, ns=(stamp, stamp))
            rc = run_shell(a.cmd_line, workdir, log, each, env)
        finally:
            restore_original(root)
        m["survived"], m["timeout"] = rc == 0, rc == "timeout"
        m["id"] = "m%d" % n
        print("%s %s %s:%d  %s  ->  %s" % (m["id"], "SURVIVED" if m["survived"] else "TIMEOUT " if m["timeout"] else "noticed ", m["path"], m["line"], m["old"], m["new"]), flush=True)
    if any(m["kind"] == "rule" for m in chosen) and not passes("after the changes to data files were put back"):
        return EXIT_BLOCKED
    if tree_id(root, task, a.base) != tree:
        raise KitError("files changed during the run: do not edit the worktree while it runs, then start again")
    alive, reasons = [m for m in chosen if m["survived"]], read_reasons(task)
    out = {"possible": len(found), "ran": len(chosen), "not_covered": other, "mutants": chosen}
    (task / "mutation.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    append_log(task, status="ok", seconds=round(time.time() - start), possible=len(found), ran=len(chosen), max=a.max,
               timeouts=sum(m["timeout"] for m in chosen), not_covered=other, survivors=alive, **entry)
    open_ = [m for m in alive if m["key"] not in reasons]
    print("\n%d of %d possible changes tried, %d not noticed by any test (%d without a reason). Details: %s"
          % (len(chosen), len(found), len(alive), len(open_), task / "mutation.json"))
    if open_:
        print("BLOCKED: add a test that fails for each one, or give the reason it does not matter with 'kit.py explain'.")
    return EXIT_BLOCKED if open_ else 0


def cmd_explain(a, cfg):
    task = Path(a.task_dir).resolve()
    last = next((e for e in reversed(read_log(task)) if e.get("check") == "mutation" and e.get("status") == "ok"), None)
    m = next((m for m in (last or {}).get("survivors", []) if m["id"] == a.mutant), None)
    if not m or not a.reason.strip():
        raise KitError("no surviving mutant %s in the last mutation run, or the reason is empty" % a.mutant)
    reasons_path(task).write_text(json.dumps(dict(read_reasons(task), **{m["key"]: a.reason.strip()}), ensure_ascii=False), encoding="utf-8")
    print("explained %s (%s:%d)%s" % (m["id"], m["path"], m["line"], ": permission or money code, a person still decides" if m["sensitive"] else ""))
    return 0


def judge_mutation(sid, last, tree, task):
    """(blocked, person, notes) for the last mutation run."""
    if last and last["status"] == "skip":
        return [], ["%s was skipped: %s" % (sid, last.get("reason"))], []
    if not last or last["status"] != "ok":
        return ["%s: no finished run of 'kit.py mutate'" % sid], [], []
    if last.get("tree") != tree:
        return ["%s: files changed after the last run" % sid], [], []
    blocked, person, notes, reasons = [], [], [], read_reasons(task)
    for m in last["survivors"]:
        what = "%s: no test notices %s:%d  %s  ->  %s" % (sid, m["path"], m["line"], m["old"], m["new"])
        if m["key"] not in reasons:
            blocked.append(what)
        else:
            (person if m["sensitive"] else notes).append("%s. Reason given: %s" % (what, reasons[m["key"]]))
    if last.get("timeouts"):
        person.append("%s: %d changes ended in a timeout, which may be an endless loop or a stuck test run" % (sid, last["timeouts"]))
    if last["not_covered"]:
        person.append("%s cannot check these files: %s" % (sid, ", ".join(last["not_covered"][:10])))
    if last["possible"] > last["ran"]:
        (person if last["max"] < MAX_MUTANTS else notes).append("%s tried %d of %d possible changes" % (sid, last["ran"], last["possible"]))
    return blocked, person, notes


def cmd_ready(a, cfg):
    """May this change merge? Reads the log and the files; calls no AI and never merges."""
    wf = cfg["workflows"].get(a.workflow)
    if not wf or a.level not in wf["levels"]:
        raise KitError("no workflow %s with level %s" % (a.workflow, a.level))
    task, workdir = Path(a.task_dir).resolve(), Path(a.workdir).resolve()
    root = git_root(workdir)
    if not root:
        raise KitError("ready needs a git repo")
    repair(root)
    stacks, log, tree = pick_stack(cfg, workdir, a.stack), read_log(task), tree_id(root, task, a.base)
    blocked, person, notes = [], [], []
    code = [i for i, e in enumerate(log) if e.get("status") == "ok" and cfg["roles"].get(e.get("role"), {}).get("access") == "write-code"]
    writers = {s["id"] for s in steps_at(wf, a.level) if "role" in s and cfg["roles"][s["role"]]["access"] == "write-tests"
               and not s.get("when")}
    for step in steps_at(wf, a.level):
        sid, runs = step["id"], [(i, e) for i, e in enumerate(log) if e.get("step") == step["id"]]
        i, last = runs[-1] if runs else (None, None)
        if "lead" in step:
            blocked += missing_answers({"steps": [step]}, {"id": None}, a.level, task)
            if not step.get("check"):
                continue
            if step["check"] == "mutation":
                for have, new in zip((blocked, person, notes), judge_mutation(sid, last, tree, task)):
                    have += new
            elif step["check"] == "red":
                # the red run must belong to the current tests: after the last test writer, before the code that followed
                start = max([j for j, e in enumerate(log) if e.get("status") == "ok" and e.get("step") in writers], default=-1)
                end = next((j for j in code if j > start), len(log))
                reds = [e for j, e in runs if start < j < end]
                if reds and reds[-1]["status"] == "skip":
                    person.append("%s was skipped: %s" % (sid, reds[-1].get("reason")))
                elif not reds or reds[-1]["status"] != "ok":
                    blocked.append("%s: no failing test run recorded between the current tests and the code" % sid)
            elif step["check"] == "lint":
                late = lint_missing({"steps": [step]}, {"id": None}, a.level, log, tree)
                if late:
                    blocked.append(late)
                elif last["status"] == "skip":
                    person.append("%s was skipped: %s" % (sid, last.get("reason")))
                elif not last["tools"]:
                    notes.append("%s: NO LINT, the repo has no linter" % sid)
            elif step["check"] == "verify":
                if not last or last["status"] not in ("ok", "skip"):
                    blocked.append("%s: no passing run of 'kit.py verify'" % sid)
                elif last.get("tree") != tree:
                    blocked.append("%s: files changed after the last run of 'kit.py verify', or after it was skipped" % sid)
                elif last["status"] == "skip":
                    person.append("%s was skipped: %s" % (sid, last.get("reason")))
                else:
                    notes.append("%s: %s" % (sid, last["last"] if last.get("cmd") else "NO VERIFY, the repo has no such script"))
            elif not last or last["status"] != "ok":
                blocked.append("%s: no passing test run recorded by 'kit.py check'" % sid)
            elif last.get("tree") != tree:
                blocked.append("%s: files changed after the last passing test run" % sid)
            elif not last.get("counted"):
                person.append("%s: the output does not show how many tests ran" % sid)
            continue
        step = apply_stack(cfg, stacks, step)[0]
        state = "run" if a.level in (step.get("always_levels") or []) else condition(step, workdir, a.base, False)
        if state == "skip":
            continue
        if last and last["status"] == "skip":
            if last.get("auto"):
                blocked.append("%s: skipped earlier, but the diff needs it now" % sid)
            else:  # declining an optional step is an answer; dropping any other step is for a person to accept
                (notes if state == "ask" else person).append("%s was skipped: %s" % (sid, last.get("reason")))
            continue
        if not last or last["status"] != "ok":
            (person if state == "ask" else blocked).append("%s: %s" % (sid, "failed" if last else "not run and not logged as skipped"))
            continue
        if last.get("touched"):
            blocked.append("%s: changed files it may not touch" % sid)
        if last.get("via") == "delegate" and not last.get("seen"):
            person.append("%s: no transcript shows which AI did the delegated work" % sid)
        if last.get("diversity") == "same-vendor":
            person.append("%s ran on the same vendor as the work it checks" % sid)
        if cfg["roles"][step["role"]].get("verdict"):
            if last.get("verdict") not in ("PASS", "CONDITIONS"):
                blocked.append("%s: verdict %s" % (sid, last.get("verdict") or "missing"))
            elif last["verdict"] == "CONDITIONS":
                notes.append("%s passed with minor points, see %s" % (sid, last.get("output")))
            if last.get("tree") != tree:
                (blocked if step.get("fresh") else person).append("%s: files changed after this review" % sid)
    if code and not lock_path(task).is_file():
        person.append("tests were never locked (code written without 'kit.py check red' or a coder run)")
    (blocked if has_test_writer(cfg, wf, a.level) else person).extend("test changed after it was locked: " + x for x in lock_problems(root, task))
    if no_actor_test(cfg, wf, a.level, stacks, root, task, a.base):
        person.append("the spec names actors, but no added test runs as a normal user (everything may run as admin)")
    missing, broken = tests_without_reason(cfg, wf, root, task, a.base)
    blocked += ["new test without a reason: " + x for x in missing]
    person += ["test file is not valid Python, its tests could not be read: " + x for x in broken]
    need = below_floor(cfg, wf, a.level, stacks, workdir, a.base)
    if need:
        person.append("the diff needs a size of at least %s, it ran as %s" % (need, a.level))
    if a.level not in (wf.get("auto_merge") or []):
        person.append("size %s is not in auto_merge of workflow %s" % (a.level, a.workflow))
    result = "BLOCKED" if blocked else "PERSON" if person else "READY"
    append_log(task, step="ready", role=None, vendor=None, level=a.level, status=result.lower(), tree=tree, blocked=blocked, person=person)
    print({"BLOCKED": "BLOCKED: do not merge.", "PERSON": "PERSON: gates passed, a person decides.", "READY": "READY: every gate passed."}[result])
    for title, items in (("Failed or missing gates", blocked), ("For a person", person), ("Notes", notes)):
        if items:
            print("\n%s:\n%s" % (title, "\n".join("- " + x for x in items)))
    return EXIT_BLOCKED if blocked else EXIT_ASK if person else 0


def cmd_run(a, cfg):
    if a.role:  # call a single role, outside any workflow
        if a.workflow or a.step:
            raise KitError("--role cannot be combined with workflow/step")
        if a.role not in cfg["roles"] or a.effort not in EFFORTS:
            raise KitError("--role must be an existing role and needs --effort %s" % "|".join(EFFORTS))
        a.level = a.level or "-"
        wf = {"levels": {a.level: ""}, "effort": {a.level: a.effort}}
        step = {"id": a.role, "role": a.role, "output": a.role + ".md"}
    else:
        if not (a.workflow and a.step and a.level):
            raise KitError("need <workflow> <step> --level, or --role X --effort Y")
        wf, step = get_step(cfg, a.workflow, a.step)
    if "lead" in step:
        raise KitError("step %s is done by the lead: %s" % (step["id"], step["lead"]))
    if a.level not in wf["levels"]:
        raise KitError("level %s is not in the workflow" % a.level)
    task, workdir = Path(a.task_dir).resolve(), Path(a.workdir).resolve()
    stack = pick_stack(cfg, workdir, a.stack)
    step, stack_notes = apply_stack(cfg, stack, step)
    base = dict(step=step["id"], role=step["role"], level=a.level, stack=",".join(stack) or None)
    if step.get("levels") and a.level not in step["levels"]:
        print("SKIP: step %s is not part of level %s" % (step["id"], a.level))
        return EXIT_SKIP
    if not a.dry_run:
        if read_delegated(task, step["id"]):
            print("BLOCKED: step %s is still delegated. Wait for the worker, or stop it, then 'kit.py finish --step %s'" % (step["id"], step["id"]))
            return EXIT_BLOCKED
        repair(git_root(workdir))
    always = a.level in (step.get("always_levels") or [])
    cond = "run" if always else condition(step, workdir, a.base, a.approved)
    if cond == "ask":
        print("ASK: %s  (if the user agrees, rerun with --approved)" % step["when"]["ask_user"])
        return EXIT_ASK
    if cond == "skip":
        print("SKIP: condition of step %s does not match the diff" % step["id"])
        if not a.dry_run:
            task.mkdir(parents=True, exist_ok=True)
            append_log(task, status="skip", vendor=None, reason="condition not met", auto=True, **base)
        return EXIT_SKIP
    rework = wf.get("rework") or {}
    if rework.get("step") == step["id"]:
        done, top = sum(e.get("step") == step["id"] and e.get("status") == "ok" for e in read_log(task)), rework["max"][a.level]
        if done > top:
            if not a.approved:
                print("ASK: rework limit reached: step %s already ran %d times (level %s allows %d rework round(s)). Stop, tell the "
                      "user what is still open and the likely cause, and ask: fix the spec, split the task, or one more round "
                      "(if the user agrees, rerun with --approved)" % (step["id"], done, a.level, top))
                return EXIT_ASK
            base["extra_round"] = True
    if a.vendor and not a.reason:
        raise KitError("--vendor requires --reason")
    role = cfg["roles"][step["role"]]
    if not a.role and not a.dry_run:
        missing = missing_answers(wf, step, a.level, task)
        if missing:
            print("BLOCKED: %s. Ask the user first (grilling skill), then rerun." % "; ".join(missing))
            return EXIT_BLOCKED
        late = role.get("verdict") and lint_missing(wf, step, a.level, read_log(task), tree_id(git_root(workdir), task, a.base))
        if late:
            print("BLOCKED: %s. Run it before paying for a review." % late)
            return EXIT_BLOCKED
    if not a.role and a.base:
        need = below_floor(cfg, wf, a.level, stack, workdir, a.base)
        if need:
            print("NOTE: the diff touches things that need level %s: at least %s. Move up and run the steps that size adds." % (need, need))
    wait = must_wait(cfg, step["role"], task)
    if wait:
        print("BLOCKED: " + wait)
        return EXIT_BLOCKED
    effort = wf["effort"][a.level]
    out = task / step["output"]
    call_id = uuid.uuid4().hex
    # a delegated worker reads its prompt later: its own file, so that no other call can change it in between
    prompt_file = task / ("%s.%sprompt.md" % (step["id"], call_id[:8] + "." if a.delegate else ""))
    context = Path(a.context).read_text(encoding="utf-8") if a.context else ""
    if as_list(role.get("must_differ_from")):
        hits = blind_hits(cfg, context)
        if hits:
            raise KitError("context reveals a vendor/model name (%s): role %s must be independent, remove the names for unbiased review"
                           % (", ".join(hits), step["role"]))
    old = first_brief(task, read_log(task), step["id"], context) if step.get("resume") is not None else ""
    full = "%s%s\n\n## Task\n\nWorking directory: %s\nOutput file: %s\n\n%s\n" % (role["body"].rstrip(), stack_notes, workdir, out, context)
    if old:
        full += "\n## Brief of the first round\n\nWhere it differs from the brief above, the one above is newer.\n\n%s\n" % old
    pointer = "Read your full instructions from %s and follow them exactly." % prompt_file
    same_ok = bool(cfg["policy"].get("same_vendor_fallback"))
    log = read_log(task)
    blocked = blocked_vendors(role, log, a.lead)
    vendors = candidates(cfg, step["role"], log, a.lead, a.vendor, same_ok=same_ok)
    tries = cfg["policy"]["max_failures_per_step"]
    earlier = None if a.new else resumable(cfg, step, a.level, effort, log, [v for v in vendors if v not in blocked], "delegate" if a.delegate else None)

    last = next((e for e in reversed(read_log(task)) if e.get("step") == step["id"]), {})
    counted = last.get("status") == "fail" and (last.get("via") == "delegate" or last.get("after_delegate"))
    first = last["attempt"] + 1 if counted else 1
    if first > tries:  # a delegated attempt is one call: the count goes on over calls, with or without --delegate
        if not a.approved:
            print("ASK: step %s already failed %d times. Tell the user why, and ask before another try (if the user agrees, rerun with --approved)"
                  % (step["id"], tries))
            return EXIT_ASK
        first = 1
    # who was asked already comes first: the vendor of the round to go on with, or the ones that failed in earlier calls of this step
    asked = [earlier["vendor"]] if earlier else [e["vendor"] for e in failed_since(log, step["id"])[1 - first:]] if first > 1 else []
    order = asked + [v for v in vendors if v not in asked]
    plan = [order[i] if i < len(order) else vendors[-1] for i in range(tries)]
    if first > 1 and not a.delegate:
        base["after_delegate"] = True
    if a.delegate:
        target = delegate_target(plan[first - 1], cfg["vendors"][plan[first - 1]], effort)
        if a.dry_run:
            print("attempt %d: %s" % (first, "resume thread " + earlier["worker_session"] if earlier else json.dumps(target)))
            return 0

    if a.dry_run:
        for i, v in list(enumerate(plan, 1))[first - 1:]:
            cmd = build_cmd(cfg["vendors"][v], resolve_bin(cfg["vendors"][v]), role["access"], effort, workdir, pointer,
                            earlier["worker_session"] if earlier and i == 1 else None)
            print("attempt %d: vendor=%s effort=%s access=%s\n  %s" % (i, v, effort, role["access"], subprocess.list2cmdline(cmd)))
        print("stack: %s; prompt (%d chars) would be written to %s; output %s" % (",".join(stack) or "-", len(full), prompt_file, out))
        return 0

    task.mkdir(parents=True, exist_ok=True)
    timeout = cfg["policy"]["timeout_minutes"] * 60
    if not earlier and context.strip() and step.get("resume") is not None and not any(e.get("brief") for e in step_runs(log, step["id"])):
        base["brief"] = "brief.%s.md" % call_id[:8]
        (state_dir(task) / base["brief"]).write_text(context, encoding="utf-8")
    root = git_root(workdir)
    strict = not a.role and has_test_writer(cfg, wf, a.level)
    if root and not a.role and role["access"] == "write-code":
        lock_tests(cfg, root, task, unfinished_edits(root, task, head_of(root), log, step["id"]))
    head = head_of(root) if root else None
    before = changes(root, task, head or EMPTY_TREE) if root else {}
    tracked = set(git_names(root, task, "ls-files", "-z")) if root and role["access"] == "write-tests" else set()
    for i, v in list(enumerate(plan, 1))[first - 1:]:
        vcfg = cfg["vendors"][v]
        if a.vendor:
            reason = a.reason
        elif v == role["prefer"]:
            reason = "prefer"
        else:
            reason = "fallback: %s" % ", ".join(x for x in role["vendors"] if x not in vendors) if i == 1 else "fallback after failure"
        diversity = "same-vendor" if v in blocked else "diverse"
        session = earlier["worker_session"] if earlier and i == 1 else None
        base["resumed"] = bool(session)
        if session:
            reason = a.reason or "resume"
            text = next_round_prompt(role, workdir, out, context)
        else:
            text = full + (unfinished_note(root, unfinished_edits(root, task, head, read_log(task), step["id"])) if role["access"] != "read-only" else "")
        prompt_file.write_text(text, encoding="utf-8")
        if diversity == "same-vendor":
            reason = "same-vendor fallback (clean context, no other usable vendor; same as %s)" % blocked[v]
        if a.delegate:
            p = delegated_path(task, step["id"])
            p.parent.mkdir(exist_ok=True)
            saved = json.dumps(dict(
                vendor=v, attempt=i, tries=tries, start=time.time(), call=call_id, model=target["model"], old=file_mark(out), role=step["role"], single=bool(a.role), workdir=str(workdir), git_base=a.base,
                head=head, before=before, tracked=sorted(tracked), out=str(out), strict=strict,
                earlier=earlier and {k: earlier.get(k) for k in ("worker_session", "totals")},
                entry=dict(base, vendor=v, reason=reason, diversity=diversity, effort=effort, attempt=i)))
            try:
                with open(p, "x", encoding="utf-8") as fh:  # two calls at the same moment: one of them wins
                    fh.write(saved)
            except FileExistsError:
                prompt_file.unlink()
                raise KitError("step %s was delegated by another call just now" % step["id"])
            if session:
                print("CONTINUE: " + json.dumps(continue_call(session, prompt_file, call_id), ensure_ascii=False))
            else:
                print("DELEGATE: " + json.dumps(delegate_call(step, role, target, prompt_file, workdir, call_id), ensure_ascii=False))
            print("NEXT: pass this to %s as it is. When the worker has ended: kit.py finish --task-dir %s --step %s --ref <task id> --thread <child thread id>"
                  % ("ek_thread_send" if session else "delegate_task", task, step["id"]))
            return EXIT_DELEGATE
        cmd = build_cmd(vcfg, resolve_bin(vcfg), role["access"], effort, workdir, pointer, session)
        stdout_p = state_dir(task) / ("%s.%d.%s.log" % (step["id"], i, v))
        start = time.time()
        try:
            with open(stdout_p, "wb") as so, open(str(stdout_p) + ".err", "wb") as se:
                rc = subprocess.run(cmd, cwd=str(workdir), stdin=subprocess.DEVNULL, stdout=so, stderr=se,
                                    timeout=timeout).returncode
        except subprocess.TimeoutExpired:
            rc = "timeout"
        except OSError as e:
            rc = "oserror: %s" % e
        secs = round(time.time() - start)
        ok = rc == 0 and out.is_file() and out.stat().st_mtime >= start - 2
        status = "ok" if ok else "fail"
        gate, blocked_by = after_run(cfg, role, root, task, head, before, tracked, out, strict, ok, a)
        append_log(task, status=status, vendor=v, reason=reason, diversity=diversity, effort=effort, attempt=i, seconds=secs,
                   exit=rc, output=str(out) if ok else None, **dict(base, **dict(run_usage(vcfg, stdout_p, earlier if session else None), **gate)))
        print("%s: step=%s vendor=%s attempt=%d %ss exit=%s%s" % (status.upper(), step["id"], v, i, secs, rc,
                                                             " output=%s" % out if ok else " log=%s" % stdout_p))
        if ok:
            print("RESULT: %s" % out)
            for b in blocked_by:
                print("BLOCKED: " + b)
            return EXIT_BLOCKED if blocked_by else 0
        if blocked_by:  # a failed worker left edits behind: do not let the next one start from them
            print("BLOCKED: " + "; ".join(blocked_by))
            return EXIT_BLOCKED
        if root:
            before = changes(root, task, head or EMPTY_TREE)  # the next attempt answers for its own edits only
    print("FAIL: step %s failed %d times. Stop and tell the user." % (step["id"], tries))
    return EXIT_FAIL


def cmd_finish(a, cfg):
    """Second half of 'run --delegate': the checks and the log entry a CLI run gets."""
    task = Path(a.task_dir).resolve()
    d = read_delegated(task, a.step)
    if not d:
        raise KitError("step %s is not delegated: use 'kit.py run ... --delegate' first" % a.step)
    if not (a.failed or a.ref or "").strip():
        raise KitError("give --ref <task id of the worker>, or --failed \"why\"")
    role, out, root = cfg["roles"][d["role"]], Path(d["out"]), git_root(Path(d["workdir"]))
    if d["head"] and not root:
        raise KitError("the worktree %s is gone" % d["workdir"])
    worker = worker_usage.find(cfg["vendors"], d["call"], d["start"])
    wrong = worker and worker["vendor"] != d["vendor"]
    fresh = out.is_file() and file_mark(out) != d["old"] and out.stat().st_mtime >= d["start"] - 2
    ok = not a.failed and not wrong and fresh
    run = argparse.Namespace(role=d["single"], base=d["git_base"], step=a.step)
    gate, blocked_by = after_run(cfg, role, root, task, d["head"], d["before"], set(d["tracked"]), out, d["strict"], ok, run)
    if wrong:
        blocked_by.append("%s did the work, the engine asked for %s. Pass the printed call on as it is" % (worker["vendor"], d["vendor"]))
    secs, why = round(time.time() - d["start"]), a.failed or (0 if ok else "wrong vendor: %s" % worker["vendor"] if wrong else "no new result file")
    other_model = worker and not str(worker["model"]).startswith(d["model"])
    did = cfg["vendors"][worker["vendor"]] if worker else {}
    if worker and not did.get("session_prices") and not priced_model(worker["vendor"], did, worker["model"]):
        worker["usd"] = None
    # the transcript holds every round of the thread
    usage, totals = own_usage({k: (worker or {}).get(k) for k in ("tokens", "usd")}, d.get("earlier"), ("tokens", "usd"))
    gate.update(usage, totals=totals, worker_session=a.thread, worker_model=(worker or {}).get("model"), seen=bool(worker))
    if wrong:
        gate["worker_vendor"] = worker["vendor"]
    append_log(task, status="ok" if ok else "fail", via="delegate", ref=a.ref, seconds=secs, exit=why, output=str(out) if ok else None,
               **dict(d["entry"], **gate))
    delegated_path(task, a.step).unlink()
    print("%s: step=%s vendor=%s attempt=%d %ss%s" % ("OK" if ok else "FAIL", a.step, d["vendor"], d["attempt"], secs, "" if ok else " (%s)" % why))
    if not worker and not a.failed:
        print("NOTE: no transcript of this worker on this machine: no tokens in the report, and nothing shows which AI did the work")
    elif other_model:
        print("NOTE: the worker ran on %s, the engine asked for %s. Tell the user" % (worker["model"], d["model"]))
    if ok:
        print("RESULT: %s" % out)
    for b in blocked_by:
        print("BLOCKED: " + b)
    if blocked_by:
        return EXIT_BLOCKED
    if ok:
        return 0
    if d["attempt"] < d["tries"]:
        print("NEXT: rerun the same 'kit.py run', with --delegate for the next attempt, or without it when the delegate tool does not work here")
    else:
        print("FAIL: step %s failed %d times. Stop and tell the user." % (a.step, d["tries"]))
    return EXIT_FAIL


def cmd_log(a, cfg):
    """Record a step the lead did itself (inline) or a step skipped with a reason; must_differ_from is still enforced."""
    wf, step = get_step(cfg, a.workflow, a.step)
    task = Path(a.task_dir).resolve()
    task.mkdir(parents=True, exist_ok=True)
    if not a.reason.strip():
        raise KitError("--reason is empty")
    entry = dict(step=step["id"], role=step.get("role"), level=a.level, status=a.status, reason=a.reason)
    if a.status == "ok":
        if "role" not in step:
            raise KitError("lead steps need no log")
        role = cfg["roles"][step["role"]]
        if not role.get("inline"):
            raise KitError("role %s does not allow the lead to do it inline (needs inline: true in the role)" % step["role"])
        if a.vendor not in role["vendors"]:
            raise KitError("vendor %s is not in the vendors of role %s" % (a.vendor, step["role"]))
        wait = must_wait(cfg, step["role"], task)
        if wait:
            print("BLOCKED: " + wait)
            return EXIT_BLOCKED
        blocked = blocked_vendors(role, read_log(task), a.lead)
        if a.vendor in blocked:
            raise KitError("vendor %s violates must_differ_from (%s)" % (a.vendor, blocked[a.vendor]))
        if a.level not in wf["levels"] and (a.level or any(s.get("needs") for s in wf["steps"])):
            raise KitError("--level is required and must be one of %s" % ", ".join(wf["levels"]))
        missing = missing_answers(wf, step, a.level, task)
        if missing:
            print("BLOCKED: %s. Ask the user first (grilling skill), then log again." % "; ".join(missing))
            return EXIT_BLOCKED
        entry.update(vendor=a.vendor, mode="inline")
    elif step.get("check") in ("lint", "verify"):  # only the files of this moment are excused
        root = git_root(Path(a.workdir).resolve()) if a.workdir and a.base else None
        if not root:
            raise KitError("skipping %s needs --workdir (a git worktree) and --base: the skip covers only the files as they are now" % step["id"])
        entry["tree"] = tree_id(root, task, a.base)
    append_log(task, **entry)
    print("logged: %s %s" % (step["id"], a.status))
    return 0


REPORT_TEXT = {
    "en": dict(head=["Run", "AI", "New input", "From cache", "Output", "Minutes", "USD"], na="n/a", failed="failed",
               total="Total, %d runs", million="M", top="Most expensive: %s (%d%%)", by="Share of cost: %s",
               again="Repeated rounds: %s USD (%d%%)", wasted="Failed attempts: %s USD (%d%%)", skipped="Skipped: %s",
               missing="%d run(s) without token data: the total is too low.",
               note="USD: reported by the CLI, else computed from API list prices, to compare steps; subscriptions are not billed this way.",
               unpriced="%d row(s) without a list price: the USD total is too low.",
               lead="Lead, other work", lead_out="The lead's own tokens are not included.",
               lead_in="The lead's numbers come from its session, by time: other work in the same session at that moment is in them too.",
               steps={}),
    "vi": dict(head=["Lượt", "AI", "Đọc mới", "Đọc lại từ cache", "Viết ra", "Phút", "USD"], na="không có", failed="lỗi",
               total="Tổng %d lượt", million=" triệu", top="Tốn nhất: %s (%d%%)", by="Tỷ trọng chi phí: %s",
               again="Làm lại từ vòng 2: %s USD (%d%%)", wasted="Lượt lỗi: %s USD (%d%%)", skipped="Bước bỏ qua: %s",
               missing="%d lượt không có số token, nên tổng thấp hơn thực tế.",
               note="USD: CLI tự báo, hoặc tính theo giá API niêm yết để so các bước với nhau; gói thuê bao không trừ tiền theo cách này.",
               unpriced="%d dòng không có giá niêm yết, nên tổng USD thấp hơn thực tế.",
               lead="AI lead, việc khác", lead_out="Chưa gồm token của AI lead.",
               lead_in="Số của AI lead lấy từ phiên làm việc theo thời gian, nên gồm cả việc khác làm trong cùng phiên lúc đó.",
               steps={"tests": "Test", "security": "Bảo mật", "diagnose": "Tìm nguyên nhân", "break": "Phá thử", "spec_critique": "Phản biện spec",
                      "architecture": "Kiến trúc", "change": "Sửa", "failure_analysis": "Phân tích lỗi", "calibrate": "Hiệu chuẩn",
                      "eval_design": "Bộ câu hỏi", "critique": "Phản biện", "reconcile": "Đối soát"}),
}


def cmd_report(a, cfg):
    entries, t, vi = read_log(a.task_dir, everything=True), REPORT_TEXT[a.lang], a.lang == "vi"

    def num(x, digits=0):
        out = "{:,.{}f}".format(x, digits)
        return out.translate(str.maketrans(",.", ".,")) if vi else out

    def tok(n, digits=0):
        return t["na"] if n is None else str(n) if n < 1000 else num(n / 1000, digits) + "K"

    def big(n, digits=0):
        return num(n / 1e6, 1) + t["million"] if n >= 1e6 else tok(n, digits)

    runs, done = [], {}
    prices = {m: p for v in cfg["vendors"].values() for m, p in (v.get("session_prices") or {}).items()}
    rest = []
    for e, span in zip(entries, session_usage.by_entry(entries, prices)):
        own = e.get("mode") == "inline" and e.get("status") == "ok" and not e.get("tokens")
        if own:
            tokens, usd = session_usage.add_up(span)
            e = dict(e, tokens=tokens, usd=usd)
        else:
            rest += span
        if not e.get("vendor") or e.get("status") == "skip":
            continue
        step, fail = str(e.get("step")), e.get("status") == "fail"
        n = done.get(step, 0) + 1
        if not fail:
            done[step] = n
        name = "%s %d" % (t["steps"].get(step) or step.replace("_", " ").capitalize(), n)
        runs.append(dict(own=own, name=name + (" (%s)" % t["failed"] if fail else "") + (" (resumed)" if e.get("resumed") else ""), n=n, fail=fail, vendor=e.get("worker_vendor") or e["vendor"],
                         tokens=e.get("tokens") or {}, secs=e.get("seconds") or 0,
                         usd=e["usd"] if e.get("usd") is not None else e.get("cost_usd")))
    lead = any(r["own"] and r["tokens"] for r in runs) or rest
    count, (tokens, usd) = len(runs), session_usage.add_up(rest)
    if tokens:
        runs.append(dict(own=True, name=t["lead"], n=1, fail=False, vendor="claude", tokens=tokens, secs=0, usd=usd))
    print("| " + " | ".join(t["head"]) + " |\n|" + "---|" * len(t["head"]))
    for r in runs:
        k = r["tokens"]
        print("| %s | %s | %s | %s | %s | %s | %s |" % (
            r["name"], r["vendor"], tok(k.get("new")), tok(k.get("cached")), tok(k.get("out"), 1), num(r["secs"] / 60, 1),
            t["na"] if r["usd"] is None else num(r["usd"], 2)))
    sums = {k: sum(r["tokens"].get(k) or 0 for r in runs) for k in TOKEN_KEYS}
    usd = sum(r["usd"] or 0 for r in runs)
    print("| **%s** |  | ~%s | ~%s | ~%s | %s | ~%s |" % (
        t["total"] % count, big(sums["new"]), big(sums["cached"]), big(sums["out"], 1),
        num(sum(r["secs"] for r in runs) / 60, 1), num(usd, 2)))
    print()
    if usd:
        pct = lambda x: round(100 * x / usd)
        top = max(runs, key=lambda r: r["usd"] or 0)
        print("- " + t["top"] % (top["name"], pct(top["usd"])))
        by = {}
        for r in runs:
            by[r["vendor"]] = by.get(r["vendor"], 0) + (r["usd"] or 0)
        print("- " + t["by"] % ", ".join("%s %d%%" % (v, pct(x)) for v, x in sorted(by.items(), key=lambda i: -i[1])))
        for key, part in (("again", [r for r in runs if r["n"] > 1 and not r["fail"]]), ("wasted", [r for r in runs if r["fail"]])):
            x = sum(r["usd"] or 0 for r in part)
            if x:
                print("- " + t[key] % (num(x, 2), pct(x)))
    skipped = ["%s (%s)" % (e.get("step"), e.get("reason") or "-") for e in entries if e.get("status") == "skip"]
    if skipped:
        print("- " + t["skipped"] % "; ".join(skipped))
    missing = sum(1 for r in runs if not r["tokens"])
    if missing:
        print("- " + t["missing"] % missing)
    unpriced = sum(1 for r in runs if r["tokens"] and r["usd"] is None)
    if unpriced:
        print("- " + t["unpriced"] % unpriced)
    print("- %s %s" % (t["note"], t["lead_in"] if lead else t["lead_out"]))
    if a.details:
        print("\n| Step | Role | Vendor | Attempt | Reason | Effort | Seconds | Status | Diversity |\n|" + "---|" * 9)
        for e in entries:
            print("| %s |" % " | ".join("-" if e.get(k) is None else str(e[k]) for k in (
                "step", "role", "vendor", "attempt", "reason", "effort", "seconds", "status", "diversity")))
    same = sum(1 for e in entries if e.get("diversity") == "same-vendor" and e.get("status") == "ok")
    if same:
        print("Warning: %d step(s) ran on the same vendor as the step they must be independent from (clean context, but shared model blind spots)." % same)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="team-core engine")
    ap.add_argument("--kit", default=str(KIT), help="team-core directory (default: parent of scripts/)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("validate")
    known = {}  # command -> values that must come from the command line or from 'kit.py start'

    def command(name, needs, words=(), required=("--task-dir",), optional=("--level", "--workdir", "--base", "--lead", "--stack"), **kw):
        p = sub.add_parser(name, **kw)
        known[name] = needs
        for w in words:
            p.add_argument(w)
        for f in required:
            p.add_argument(f, required=True)
        for f in optional:
            p.add_argument(f)
        return p

    p = command("start", (), ["workflow"], ("--level", "--repo", "--name"), ("--lead", "--path", "--task-dir"), help="worktree, branch and task folder for one task")
    p.add_argument("--from", dest="from_ref", help="commit or branch to start from (default: the remote's default branch, else HEAD)")
    command("plan", ("level",), ["workflow"], (), ("--level", "--lead", "--workdir", "--task-dir", "--stack"))
    p = command("run", ("workdir",), (), ("--task-dir",), ("--level", "--workdir", "--base", "--lead", "--stack", "--role", "--effort", "--context", "--vendor", "--reason"))
    p.add_argument("workflow", nargs="?")
    p.add_argument("step", nargs="?")
    p.add_argument("--approved", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--new", action="store_true", help="start a new worker even when the last one could go on in its session")
    p.add_argument("--delegate", action="store_true", help="print a call for the lead's delegate tool instead of starting the CLI")
    p = command("finish", (), (), ("--task-dir", "--step"), (), help="check and record a worker started through 'run --delegate'")
    p.add_argument("--ref", help="task id the delegate tool returned")
    p.add_argument("--thread", help="child thread id the delegate tool returned: lets the next round go on in it")
    p.add_argument("--failed", help="the worker did not finish: why")
    p = command("log", (), (), ("--task-dir", "--workflow", "--step", "--reason"), ("--level", "--vendor", "--lead", "--workdir", "--base"))
    p.add_argument("--status", choices=("ok", "skip"), default="ok")
    p = command("check", ("level", "workdir"), ["workflow", "step"], help="run the test command of a red/green step and record the result")
    p.add_argument("--cmd", dest="cmd_line", required=True, help="test command, run through the shell in --workdir")
    every = ("level", "workdir", "base")
    p = command("lint", every, ["workflow"], help="problems on changed lines, and new tests without a reason")
    p.add_argument("--cmd", dest="cmd_line", help="lint command, {files} = the changed files (default: the linter configured in the repo)")
    p = command("verify", every, ["workflow"], help="run the repo's verify script on the real app")
    p.add_argument("--cmd", dest="cmd_line", help="default: the first of %s in the repo root" % ", ".join(VERIFY_SCRIPTS))
    p = command("mutate", every, ["workflow"], help="break the changed lines on purpose and list what no test notices")
    p.add_argument("--cmd", dest="cmd_line", required=True, help="narrow test command: it runs once per change")
    p.add_argument("--max", type=int, default=MAX_MUTANTS)
    p = command("checks", every, ["workflow"], help="lint, green, verify and mutate in one go; the commands are remembered")
    p.add_argument("--cmd", dest="cmd_line", help="full test command")
    p.add_argument("--narrow", help="narrow test command for mutate")
    p.add_argument("--lint-cmd")
    p.add_argument("--verify-cmd")
    p = sub.add_parser("explain", help="record why a surviving change does not matter")
    for f in ("--task-dir", "--mutant", "--reason"):
        p.add_argument(f, required=True)
    command("ready", every, ["workflow"], help="may this change merge: 0 yes, 11 a person decides, 12 no")
    p = command("bring-back", (), optional=(), help="stage the change in the checkout 'start' came from; asks first (11) when other work is under way there")
    p.add_argument("--approved", action="store_true", help="the user said yes to what the last call listed")
    p = command("cleanup", (), optional=(), help="remove the worktree and its branch when nothing would be lost")
    p.add_argument("--drop-ignored", action="store_true", help="also delete files that Git ignores and that exist only in the worktree")
    p = sub.add_parser("report", help="tokens, time and cost of every run, ready to paste into the final report")
    p.add_argument("--task-dir", required=True)
    p.add_argument("--lang", choices=sorted(REPORT_TEXT), default="en")
    p.add_argument("--details", action="store_true", help="also print role, reason, effort and diversity per run")
    p = sub.add_parser("score")
    for f in ("--workflow", "--step", "--role", "--subject-vendor", "--subject-model", "--judge-vendor",
              "--judge-model", "--task-file", "--scores"):
        p.add_argument(f, required=True)
    p.add_argument("--stack")
    p.add_argument("--level")
    p.add_argument("--outcome", choices=("pass", "fail", "error"), required=True)
    p.add_argument("--seconds", type=int)
    p.add_argument("--cost-usd", type=float)
    p.add_argument("--not-blind", action="store_true")
    p = sub.add_parser("blind")
    for f in ("--task-dir", "--workflow", "--step", "--role", "--task-file"):
        p.add_argument(f, required=True)
    p.add_argument("--candidate", action="append", required=True, help="vendor:model=path:pass|fail|error")
    p.add_argument("--stack")
    p.add_argument("--level")
    p.add_argument("--effort", choices=EFFORTS)
    p.add_argument("--judges", help="limit judge vendors, e.g. claude,agy")
    p = sub.add_parser("panel")
    for f in ("--task-dir", "--results", "--rubric"):
        p.add_argument(f, required=True)
    p.add_argument("--modes", help="json {category: auto|auto-pass|human, _default: human} from calibration")
    p.add_argument("--system-vendor", help="vendor of the system under test: excluded from judging")
    p.add_argument("--judges", help="limit judge vendors, e.g. claude,codex")
    p.add_argument("--min-agree", type=float, default=1.0, help="minimum share of agreeing votes (default 1.0 = all judges)")
    p.add_argument("--effort", choices=EFFORTS)
    p = sub.add_parser("agree")
    for f in ("--task-dir", "--labels"):
        p.add_argument(f, required=True)
    p.add_argument("--min-agree", type=float, default=1.0)
    p.add_argument("--min-samples", type=int, default=20)
    p = sub.add_parser("aggregate")
    p.add_argument("--check", action="store_true")
    a = ap.parse_args(argv)
    if a.cmd == "ready" and any(e.get("step") == "ready" for e in read_log(a.task_dir)):  # an earlier yes ends here, even when this run stops with an error
        append_log(a.task_dir, step="ready", role=None, vendor=None, level=a.level, status="started")
    if known.get(a.cmd) and a.task_dir or a.cmd == "log":
        saved = read_start(a.task_dir)
        for k in ("level", "workdir", "base", "lead"):
            if getattr(a, k, "") is None:
                setattr(a, k, saved.get(k))
    lacking = [k for k in known.get(a.cmd, ()) if not getattr(a, k)]
    if lacking:
        ap.error("%s: give --%s (or run 'kit.py start' first, which remembers them)" % (a.cmd, ", --".join(lacking)))
    try:
        cfg = load(a.kit)
        if a.cmd != "validate":
            errs = validate(cfg)
            if errs:
                raise KitError("config error, run 'kit.py validate': " + errs[0])
        if a.cmd in ("check", "checks", "lint", "verify", "mutate", "ready", "bring-back", "cleanup") and busy_in_worktree(a.task_dir, getattr(a, "workdir", None)):
            print("BLOCKED: still delegated: %s. Wait for the worker, or stop it, then 'kit.py finish'"
                  % ", ".join(busy_in_worktree(a.task_dir, getattr(a, "workdir", None))))
            return EXIT_BLOCKED
        return {"finish": cmd_finish, "validate": cmd_validate, "plan": cmd_plan, "run": cmd_run, "log": cmd_log, "check": cmd_check, "lint": cmd_lint, "verify": cmd_verify, "checks": cmd_checks, "start": cmd_start,
                "bring-back": cmd_bring_back, "cleanup": cmd_cleanup, "mutate": cmd_mutate, "explain": cmd_explain, "ready": cmd_ready,
                "report": cmd_report, "score": cmd_score, "blind": cmd_blind, "panel": cmd_panel, "agree": cmd_agree,
                "aggregate": cmd_aggregate}[a.cmd](a, cfg)
    except (KitError, OSError, ValueError) as e:
        print("ERROR: %s" % e, file=sys.stderr)
        return EXIT_USAGE


if __name__ == "__main__":
    sys.exit(main())
