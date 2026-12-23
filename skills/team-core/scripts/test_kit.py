"""Tests for kit.py. Run: python -m unittest discover -s skills/team-core/scripts"""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import kit  # noqa: E402

_STATE = tempfile.TemporaryDirectory()  # engine log/stdout must not go to ~ during tests
os.environ["TEAM_CORE_STATE"] = _STATE.name
os.environ.pop("CLAUDE_CODE_SESSION_ID", None)  # never read the transcript of the session that runs the tests
os.environ.pop("TEAM_CORE_DATA", None)  # never write test rows into the real leaderboard worktree

# Fake vendor: reads the prompt file from "from <path> and follow", takes the "Output file:" line, writes the result.
# No curly braces because cmd goes through str.format.
FAKE_OK = ("import sys,re,pathlib; p=re.search('from (.+) and follow', sys.argv[-1]).group(1); "
           "t=pathlib.Path(p).read_text(encoding='utf-8'); "
           "o=re.search('Output file: (.+)', t).group(1).strip(); pathlib.Path(o).write_text('done')")
FAKE_FAIL = "import sys; sys.exit(3)"


def role_md(name, access="read-only", vendors="[good, bad]", prefer="good", extra=""):
    return ("---\nname: %s\ndescription: test role\naccess: %s\nvendors: %s\nprefer: %s\n%s---\n# %s\nDo it.\n"
            % (name, access, vendors, prefer, extra, name.upper()))


def make_kit(root, roles, steps, stacks=None):
    root = Path(root)
    (root / "roles").mkdir()
    if stacks:
        (root / "stacks").mkdir()
        for name, (meta, notes) in stacks.items():
            (root / "stacks" / (name + ".json")).write_text(json.dumps(meta), encoding="utf-8")
            (root / "stacks" / (name + ".md")).write_text(notes, encoding="utf-8")
    (root / "workflows").mkdir()
    for name, text in roles.items():
        (root / "roles" / (name + ".md")).write_text(text, encoding="utf-8")
    eff = {e: {} for e in kit.EFFORTS}
    vendors = {
        "good": {"bin": [sys.executable], "cmd": ["{bin}", "-c", FAKE_OK, "{access}", "{prompt}"], "access": {"*": []}, "effort": eff},
        "bad": {"bin": [sys.executable], "cmd": ["{bin}", "-c", FAKE_FAIL, "{access}", "{prompt}"], "access": {"*": []}, "effort": eff},
        "missing": {"bin": ["no-such-cli-xyz"], "cmd": ["{bin}", "{access}", "{prompt}"], "access": {"*": []}, "effort": eff},
    }
    (root / "vendors.json").write_text(json.dumps(vendors), encoding="utf-8")
    (root / "policy.json").write_text(json.dumps({"max_failures_per_step": 2, "timeout_minutes": 1}), encoding="utf-8")
    wf = {"name": "wf", "levels": {"S": "s", "L": "l"}, "effort": {"S": "low", "L": "high"}, "steps": steps}
    (root / "workflows" / "wf.json").write_text(json.dumps(wf), encoding="utf-8")


def run_cli(*args):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        rc = kit.main(list(args))
    return rc, buf.getvalue()


class RealConfig(unittest.TestCase):
    def test_shipped_config_is_valid(self):
        self.assertEqual(kit.validate(kit.load()), [])

    def test_every_role_is_reachable(self):
        # A role in no workflow and not mentioned in team-core's description is an orphan:
        # the agent only sees the skill description, so it would never call it.
        cfg = kit.load()
        used = {s["role"] for wf in cfg["workflows"].values() for s in wf["steps"] if "role" in s}
        desc = kit.parse_frontmatter((kit.KIT / "SKILL.md").read_text(encoding="utf-8"))[0]["description"]
        orphans = sorted(r for r in cfg["roles"] if r not in used and r not in desc)
        self.assertEqual(orphans, [])

    def test_every_workflow_has_a_skill(self):
        # workflows/<name>.json runs through the thin skill skills/team-<name>/ (naming rule in team-core's SKILL.md)
        cfg = kit.load()
        missing = [w for w in cfg["workflows"] if not (kit.KIT.parent / ("team-" + w) / "SKILL.md").is_file()]
        self.assertEqual(missing, [])


class Frontmatter(unittest.TestCase):
    def test_parse_list_bool_and_body(self):
        meta, body = kit.parse_frontmatter("---\r\nname: x\r\nvendors: [a, b]\r\ninline: true\r\n---\r\n# X\r\nbody\r\n")
        self.assertEqual(meta, {"name": "x", "vendors": ["a", "b"], "inline": True})
        self.assertEqual(body, "# X\nbody\n")

    def test_missing_frontmatter(self):
        with self.assertRaises(kit.KitError):
            kit.parse_frontmatter("# no front\n")


class Selection(unittest.TestCase):
    def setUp(self):
        self.cfg = {"roles": {
            "coder": {"name": "coder", "vendors": ["good", "bad"], "prefer": "good"},
            "reviewer": {"name": "reviewer", "vendors": ["good", "bad", "missing"], "prefer": "good",
                         "must_differ_from": ["coder"]},
            "critic": {"name": "critic", "vendors": ["good", "bad"], "prefer": "good", "must_differ_from": ["lead"]},
        }, "vendors": {"good": {"bin": [sys.executable]}, "bad": {"bin": [sys.executable]},
                       "missing": {"bin": ["no-such-cli-xyz"]}}}

    def test_prefer_first(self):
        self.assertEqual(kit.candidates(self.cfg, "coder", [], None), ["good", "bad"])

    def test_must_differ_from_role_in_log_and_skips_unavailable(self):
        log = [{"role": "coder", "vendor": "good", "status": "ok"}]
        self.assertEqual(kit.candidates(self.cfg, "reviewer", log, None), ["bad"])

    def test_failed_step_does_not_block(self):
        log = [{"role": "coder", "vendor": "good", "status": "fail"}]
        self.assertEqual(kit.candidates(self.cfg, "reviewer", log, None)[0], "good")

    def test_lead_block_and_required(self):
        self.assertEqual(kit.candidates(self.cfg, "critic", [], "good"), ["bad"])
        with self.assertRaises(kit.KitError):
            kit.candidates(self.cfg, "critic", [], None)

    def test_override_cannot_break_rule(self):
        log = [{"role": "coder", "vendor": "good", "status": "ok"}]
        with self.assertRaises(kit.KitError):
            kit.candidates(self.cfg, "reviewer", log, None, override="good")
        self.assertEqual(kit.candidates(self.cfg, "reviewer", log, None, override="bad"), ["bad"])

    def test_no_vendor_left(self):
        log = [{"role": "coder", "vendor": v, "status": "ok"} for v in ("good", "bad")]
        with self.assertRaises(kit.KitError):
            kit.candidates(self.cfg, "reviewer", log, None)

    def test_same_vendor_fallback_goes_last_and_only_available(self):
        log = [{"role": "coder", "vendor": "good", "status": "ok"}]
        # other vendors still first, same vendor (clean context) last; 'missing' has no bin so it is dropped
        self.assertEqual(kit.candidates(self.cfg, "reviewer", log, None, same_ok=True), ["bad", "good"])
        both = [{"role": "coder", "vendor": v, "status": "ok"} for v in ("good", "bad")]
        self.assertEqual(kit.candidates(self.cfg, "reviewer", both, None, same_ok=True), ["good", "bad"])
        self.assertEqual(kit.candidates(self.cfg, "critic", [], "good", same_ok=True), ["bad", "good"])

    def test_same_vendor_fallback_never_overrides_explicit_vendor(self):
        log = [{"role": "coder", "vendor": "good", "status": "ok"}]
        with self.assertRaises(kit.KitError):
            kit.candidates(self.cfg, "reviewer", log, None, override="good", same_ok=True)


class BuildCmd(unittest.TestCase):
    def test_access_expands_and_vars_fill(self):
        v = {"cmd": ["{bin}", "-m", "{model}", "{access}", "--print={prompt}"],
             "access": {"read-only": ["--ro"], "*": []}, "effort": {"high": {"model": "M-High"}}}
        self.assertEqual(kit.build_cmd(v, "agy", "read-only", "high", "/w", "hi {x}"),
                         ["agy", "-m", "M-High", "--ro", "--print=hi {x}"])
        self.assertEqual(kit.build_cmd(v, "agy", "write-code", "high", "/w", "p")[3], "--print=p")


class Validate(unittest.TestCase):
    def test_catches_broken_config(self):
        with tempfile.TemporaryDirectory() as d:
            make_kit(d, {"a": role_md("a", vendors="[good]", prefer="nope", extra="must_differ_from: [ghost]\n")},
                     [{"id": "x", "role": "ghost", "output": "o.md", "levels": ["Z"], "always_levels": ["Q"]},
                      {"id": "x", "lead": "y", "role": "a"}])
            errs = "\n".join(kit.validate(kit.load(d)))
        for needle in ("prefer", "unknown role: ghost", ">= 2 vendors", "unknown level: Z", "unknown level: Q", "empty or duplicate id", "exactly one"):
            self.assertIn(needle, errs)

    def test_code_sizes_add_steps_gradually(self):
        wf = kit.load()["workflows"]["code"]
        ids = lambda lv: [s["id"] for s in wf["steps"] if lv in s.get("levels", [lv])]
        self.assertEqual(list(wf["levels"]), ["XS", "S", "M", "L", "XL"])
        self.assertEqual(ids("XS"), ["diagnose", "code", "lint", "green", "verify", "review", "security", "bring_back"])
        self.assertEqual(set(ids("S")) - set(ids("XS")), {"grill", "spec"})
        self.assertEqual(set(ids("M")) - set(ids("S")), {"approve", "tests", "red", "mutation", "break"})
        self.assertEqual(set(ids("L")) - set(ids("M")), {"spec_critique", "architecture", "follow_up"})
        self.assertEqual(ids("XL"), ids("L"))  # XL always runs architecture, L only when it applies
        self.assertEqual(next(s for s in wf["steps"] if s["id"] == "security")["always_levels"], ["L", "XL"])

    def test_ai_sizes_and_parts(self):
        wf = kit.load()["workflows"]["ai"]
        steps = {s["id"]: s for s in wf["steps"]}
        ids = lambda lv: [s["id"] for s in wf["steps"] if lv in s.get("levels", [lv])]
        # steps the engine runs without asking which part is touched
        fixed = lambda lv: {i for i in ids(lv) if "role" in steps[i]
                            and ("ask_user" not in (steps[i].get("when") or {}) or lv in steps[i].get("always_levels", []))}
        self.assertEqual(list(wf["levels"]), ["XS", "S", "M", "L"])
        self.assertEqual(ids("XS"), ["define", "baseline", "change", "eval_run", "decide"])
        self.assertEqual(fixed("S"), {"change", "review"})
        self.assertEqual(fixed("M"), {"change", "review"})
        self.assertEqual(fixed("L"), {"change", "review", "red_team", "security"})
        for i in ("eval_design", "label_sample", "calibrate", "failure_analysis"):
            self.assertEqual(steps[i]["levels"], ["M", "L"])
        self.assertLess(ids("S").index("red_team"), ids("S").index("baseline"))  # attacks exist before the first run

    def test_rework_config(self):
        cfg = kit.load()
        self.assertEqual(cfg["workflows"]["code"]["rework"], {"step": "code", "max": {"XS": 1, "S": 1, "M": 1, "L": 2, "XL": 2}})
        for bad in ({"step": "ghost", "max": cfg["workflows"]["code"]["rework"]["max"]}, {"step": "code", "max": {"S": 1}},
                    {"step": "code", "max": {"XS": 1, "S": 1, "M": 1, "L": 2, "XL": -1}}):
            cfg["workflows"]["code"]["rework"] = bad
            self.assertTrue(any("rework" in e for e in kit.validate(cfg)), bad)

    def test_effort_above_cap_is_rejected(self):
        cfg = kit.load()
        self.assertEqual(kit.validate(cfg), [])
        cfg["vendors"]["codex"]["effort"]["high"]["reasoning"] = "xhigh"
        cfg["vendors"]["agy"]["effort"]["high"]["model"] = "Gemini Neon (XHigh)"
        cfg["vendors"]["claude"]["cmd"][cfg["vendors"]["claude"]["cmd"].index("{effort}")] = "max"
        self.assertEqual(sum("above the cap" in e for e in kit.validate(cfg)), 3)

    def test_model_label_follows_effort(self):
        v = {"cmd": ["{bin}", "-m", "{model}"], "effort": {"low": {"model": "small"}, "medium": {"model": "small"}, "high": {"model": "big"}}}
        self.assertEqual([kit.vendor_model(v, e) for e in kit.EFFORTS], ["small", "small", "big"])
        self.assertEqual(kit.vendor_model({"cmd": ["{bin}", "-m", "fixed"]}, "high"), "fixed")


class Stack(unittest.TestCase):
    NOTES = "# Fake\nintro ignored\n## all\nALL-NOTE\n## asker\nASKER-NOTE\n## lead\nLEAD-NOTE\n"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.kit, self.work, self.task = root / "kit", root / "work", root / "task"
        self.kit.mkdir()
        self.work.mkdir()
        meta = {"name": "fake", "detect": ["*/marker.txt"],
                "when": {"asker": {"paths": ["*.csv"], "diff_regex": [r"^\+.*DANGER"]}}}
        make_kit(self.kit, {"asker": role_md("asker")},
                 [{"id": "cond", "role": "asker", "output": "a.md", "when": {"paths": ["*nomatch*"]}},
                  {"id": "always", "role": "asker", "output": "b.md"}],
                 stacks={"fake": (meta, self.NOTES)})
        for args in (["init", "-q"], ["-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "--allow-empty", "-m", "i"]):
            subprocess.run(["git", "-C", str(self.work)] + args, check=True)

    def tearDown(self):
        self.tmp.cleanup()

    def run_step(self, step, *extra):
        return run_cli("--kit", str(self.kit), "run", "wf", step, "--level", "L", "--workdir", str(self.work),
                       "--task-dir", str(self.task), "--base", "HEAD", *extra)

    def test_detect_merge_when_and_notes(self):
        cfg = kit.load(self.kit)
        self.assertEqual(kit.validate(cfg), [])
        self.assertEqual(kit.pick_stack(cfg, self.work, None), [])
        for junk in ("venv", ".venv", "node_modules", ".hidden"):
            (self.work / junk).mkdir()
            (self.work / junk / "marker.txt").write_text("x")
        self.assertEqual(kit.pick_stack(cfg, self.work, None), [], "venv/node_modules/.dir are ignored")
        cfg["stacks"]["fake"]["detect"] = [".hidden/marker.txt"]
        self.assertEqual(kit.pick_stack(cfg, self.work, None), ["fake"], "hidden dir named explicitly still counts")
        cfg["stacks"]["fake"]["detect"] = ["*/marker.txt"]
        (self.work / "mod").mkdir()
        (self.work / "mod" / "marker.txt").write_text("x")
        self.assertEqual(kit.pick_stack(cfg, self.work, None), ["fake"])
        self.assertEqual(kit.pick_stack(cfg, self.work, "none"), [])
        # stack pattern makes the conditional step run; with stack off it is skipped
        (self.work / "data.csv").write_text("a\n")
        self.assertEqual(self.run_step("cond", "--stack", "none")[0], kit.EXIT_SKIP)
        rc, out = self.run_step("cond")
        self.assertEqual(rc, 0, out)
        prompt = (self.task / "cond.prompt.md").read_text(encoding="utf-8")
        self.assertIn("## Stack notes: fake", prompt)
        self.assertIn("ALL-NOTE", prompt)
        self.assertIn("ASKER-NOTE", prompt)
        self.assertNotIn("LEAD-NOTE", prompt)
        self.assertEqual(kit.read_log(self.task)[-1]["stack"], "fake")

    def test_several_stacks_merge(self):
        (self.kit / "stacks" / "other.json").write_text(json.dumps(
            {"name": "other", "detect": ["*.ps1"], "when": {"asker": {"paths": ["*.ps1"]}}}), encoding="utf-8")
        (self.kit / "stacks" / "other.md").write_text("## all\nOTHER-ALL\n\n## lead\nOTHER-LEAD\n", encoding="utf-8")
        (self.work / "mod").mkdir()
        (self.work / "mod" / "marker.txt").write_text("x")
        (self.work / "run.ps1").write_text("x")
        cfg = kit.load(self.kit)
        self.assertEqual(kit.pick_stack(cfg, self.work, None), ["fake", "other"])
        self.assertEqual(kit.pick_stack(cfg, self.work, "other"), ["other"])
        self.assertEqual(kit.pick_stack(cfg, self.work, "fake,other"), ["fake", "other"])
        # the second stack's condition also makes the step run
        rc, out = self.run_step("cond")
        self.assertEqual(rc, 0, out)
        prompt = (self.task / "cond.prompt.md").read_text(encoding="utf-8")
        self.assertIn("ALL-NOTE", prompt)
        self.assertIn("OTHER-ALL", prompt)
        self.assertEqual(kit.read_log(self.task)[-1]["stack"], "fake,other")
        rc, out = run_cli("--kit", str(self.kit), "plan", "wf", "--level", "L", "--workdir", str(self.work))
        self.assertIn("LEAD-NOTE", out)
        self.assertIn("OTHER-LEAD", out)

    def test_stack_never_makes_unconditional_step_conditional(self):
        cfg = kit.load(self.kit)
        step = cfg["workflows"]["wf"]["steps"][1]
        self.assertNotIn("when", kit.apply_stack(cfg, ["fake"], step)[0])

    def test_plan_prints_lead_notes(self):
        rc, out = run_cli("--kit", str(self.kit), "plan", "wf", "--level", "L", "--stack", "fake")
        self.assertEqual(rc, 0, out)
        self.assertIn("LEAD-NOTE", out)

    def test_validate_bad_stack(self):
        cfg = kit.load(self.kit)
        cfg["stacks"]["fake"]["notes"]["ghost"] = "x"
        cfg["stacks"]["fake"]["when"]["nobody"] = {"paths": []}
        errs = "\n".join(kit.validate(cfg))
        self.assertIn("'## ghost'", errs)
        self.assertIn("unknown role: nobody", errs)


class Condition(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name)
        for args in (["init", "-q"], ["config", "user.email", "t@t"], ["config", "user.name", "t"]):
            subprocess.run(["git", "-C", str(self.repo)] + args, check=True)
        (self.repo / "a.py").write_text("x = 1\n")
        subprocess.run(["git", "-C", str(self.repo), "add", "."], check=True)
        subprocess.run(["git", "-C", str(self.repo), "commit", "-qm", "init"], check=True)
        self.step = {"id": "sec", "when": {"paths": ["*security/*"], "diff_regex": [r"^\+.*\.sudo\("]}}

    def tearDown(self):
        self.tmp.cleanup()

    def test_skip_when_nothing_matches(self):
        (self.repo / "a.py").write_text("x = 2\n")
        self.assertEqual(kit.condition(self.step, self.repo, "HEAD", False), "skip")

    def test_regex_on_tracked_change(self):
        (self.repo / "a.py").write_text("x = env['res.partner'].sudo().search([])\n")
        self.assertEqual(kit.condition(self.step, self.repo, "HEAD", False), "run")

    def test_untracked_file_path_and_content(self):
        (self.repo / "security").mkdir()
        (self.repo / "security" / "ir.model.access.csv").write_text("id\n")
        self.assertEqual(kit.condition(self.step, self.repo, "HEAD", False), "run")
        (self.repo / "security" / "ir.model.access.csv").unlink()
        (self.repo / "new.py").write_text("r = self.sudo()\n")
        self.assertEqual(kit.condition(self.step, self.repo, "HEAD", False), "run")

    def test_ask_user_and_base_required(self):
        self.assertEqual(kit.condition({"id": "d", "when": {"ask_user": "?"}}, self.repo, None, False), "ask")
        self.assertEqual(kit.condition({"id": "d", "when": {"ask_user": "?"}}, self.repo, None, True), "run")
        with self.assertRaises(kit.KitError):
            kit.condition(self.step, self.repo, None, False)


class EndToEnd(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.kit, self.work, self.task = root / "kit", root / "work", root / "task"
        self.kit.mkdir()
        self.work.mkdir()
        make_kit(self.kit, {
            "writer": role_md("writer", access="write-code", vendors="[bad, good]", prefer="bad", extra="inline: true\n"),
            "checker": role_md("checker", vendors="[good, bad]", prefer="good", extra="must_differ_from: [writer]\n"),
            "asker": role_md("asker"),
        }, [{"id": "write", "role": "writer", "output": "w.md"},
            {"id": "check", "role": "checker", "output": "c.md", "levels": ["L"]},
            {"id": "ask", "role": "asker", "output": "a.md", "when": {"ask_user": "Run it?"}},
            {"id": "guard", "role": "asker", "output": "g.md", "when": {"paths": ["*security/*"]}, "always_levels": ["L"]},
            {"id": "lead_step", "lead": "lead does it"}])
        self.common = ["--level", "L", "--workdir", str(self.work), "--task-dir", str(self.task)]

    def tearDown(self):
        self.tmp.cleanup()

    def run_step(self, step, *extra):
        return run_cli("--kit", str(self.kit), "run", "wf", step, *(self.common + list(extra)))

    def test_fallback_then_rule_blocks_same_vendor(self):
        rc, out = self.run_step("write")
        self.assertEqual(rc, 0, out)
        log = kit.read_log(self.task)
        self.assertEqual([(e["vendor"], e["status"]) for e in log], [("bad", "fail"), ("good", "ok")])
        self.assertEqual((self.task / "w.md").read_text(), "done")
        self.assertIn("Output file:", (self.task / "write.prompt.md").read_text(encoding="utf-8"))
        # checker prefers good, but good wrote the code -> must use bad, which always fails -> step fails
        rc, out = self.run_step("check")
        self.assertEqual(rc, kit.EXIT_FAIL, out)
        self.assertTrue(all(e["vendor"] == "bad" for e in kit.read_log(self.task) if e["step"] == "check"))

    def test_same_vendor_fallback_runs_and_is_logged(self):
        pol = self.kit / "policy.json"
        pol.write_text(json.dumps(dict(json.loads(pol.read_text()), same_vendor_fallback=True)), encoding="utf-8")
        self.assertEqual(self.run_step("write")[0], 0)  # good writes the code
        rc, out = self.run_step("check")  # bad (other vendor) fails -> attempt 2 is good, clean context
        self.assertEqual(rc, 0, out)
        check = [e for e in kit.read_log(self.task) if e["step"] == "check"]
        self.assertEqual([(e["vendor"], e["status"], e.get("diversity")) for e in check],
                         [("bad", "fail", "diverse"), ("good", "ok", "same-vendor")])
        self.assertIn("same-vendor", check[1]["reason"])
        rc, out = run_cli("--kit", str(self.kit), "report", "--details", "--task-dir", str(self.task))
        self.assertIn("same-vendor", out)
        self.assertIn("1 step(s) ran on the same vendor", out)

    def test_skip_level_ask_dryrun_and_lead_step(self):
        rc, _ = run_cli("--kit", str(self.kit), "run", "wf", "check", "--level", "S", "--workdir", str(self.work),
                        "--task-dir", str(self.task))
        self.assertEqual(rc, kit.EXIT_SKIP)
        self.assertEqual(self.run_step("ask")[0], kit.EXIT_ASK)
        rc, out = self.run_step("ask", "--approved", "--dry-run")
        self.assertEqual(rc, 0, out)
        self.assertIn("vendor=good", out)
        self.assertFalse(self.task.exists())  # dry-run writes nothing
        self.assertEqual(self.run_step("lead_step")[0], kit.EXIT_USAGE)

    def test_always_levels_ignore_the_diff_condition(self):
        # L: runs without --base and without a matching diff; S: the condition still applies (and needs --base)
        rc, out = self.run_step("guard", "--dry-run")
        self.assertEqual(rc, 0, out)
        self.assertIn("vendor=good", out)
        rc, out = run_cli("--kit", str(self.kit), "run", "wf", "guard", "--level", "S", "--workdir", str(self.work),
                          "--task-dir", str(self.task), "--dry-run")
        self.assertEqual(rc, kit.EXIT_USAGE)
        self.assertIn("--base is required", out)
        plan = ["--kit", str(self.kit), "plan", "wf", "--workdir", str(self.work), "--level"]
        self.assertNotIn("*security/*", run_cli(*(plan + ["L"]))[1])
        self.assertIn("*security/*", run_cli(*(plan + ["S"]))[1])

    def limit_rework(self, **limits):
        p = self.kit / "workflows" / "wf.json"
        p.write_text(json.dumps(dict(json.loads(p.read_text()), rework={"step": "write", "max": limits})), encoding="utf-8")

    def test_rework_limit_stops_until_the_user_agrees(self):
        self.limit_rework(S=0, L=1)
        for _ in range(2):  # first round + one rework round
            self.assertEqual(self.run_step("write")[0], 0)
        before = len(kit.read_log(self.task))
        rc, out = self.run_step("write")
        self.assertEqual(rc, kit.EXIT_ASK, out)
        self.assertIn("rework limit", out)
        self.assertEqual(self.run_step("write", "--dry-run")[0], kit.EXIT_ASK)
        self.assertEqual(len(kit.read_log(self.task)), before)  # nothing was called or logged
        self.assertEqual(self.run_step("ask", "--approved")[0], 0)  # other steps are not limited
        self.assertEqual(self.run_step("write", "--approved")[0], 0)
        self.assertTrue(kit.read_log(self.task)[-1]["extra_round"])
        self.assertFalse(any(e.get("extra_round") for e in kit.read_log(self.task)[:before]))

    def test_rework_limit_follows_the_size_and_ignores_failed_calls(self):
        self.limit_rework(S=0, L=1)
        self.assertEqual(self.run_step("write")[0], 0)  # logs one failed call (bad) and one ok (good)
        small = ["--kit", str(self.kit), "run", "wf", "write", "--level", "S"] + self.common[2:]
        self.assertEqual(run_cli(*small)[0], kit.EXIT_ASK)
        self.assertEqual(self.run_step("write")[0], 0)  # moved up to L: one more round is allowed

    def test_single_role_without_workflow(self):
        rc, out = run_cli("--kit", str(self.kit), "run", "--role", "asker", "--effort", "high",
                          "--workdir", str(self.work), "--task-dir", str(self.task))
        self.assertEqual(rc, 0, out)
        self.assertEqual((self.task / "asker.md").read_text(), "done")
        self.assertEqual(run_cli("--kit", str(self.kit), "run", "--role", "asker", "--workdir", str(self.work),
                                 "--task-dir", str(self.task))[0], kit.EXIT_USAGE)  # missing --effort

    def test_override_needs_reason_and_inline_log(self):
        self.assertEqual(self.run_step("write", "--vendor", "good")[0], kit.EXIT_USAGE)
        base = ["--kit", str(self.kit), "log", "--task-dir", str(self.task), "--workflow", "wf"]
        rc, out = run_cli(*(base + ["--step", "write", "--vendor", "good", "--reason", "S, lead fixed it"]))
        self.assertEqual(rc, 0, out)
        # checker may no longer be good
        rc, out = run_cli(*(base + ["--step", "check", "--vendor", "good", "--reason", "x"]))
        self.assertEqual(rc, kit.EXIT_USAGE)  # checker lacks inline: true
        rc, out = run_cli("--kit", str(self.kit), "report", "--task-dir", str(self.task))
        self.assertIn("| Write 1 | good |", out)


class Scoring(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.kit, self.work, self.task = root / "kit", root / "work", root / "task"
        self.kit.mkdir()
        self.work.mkdir()
        make_kit(self.kit, {
            "writer": role_md("writer", access="write-code"),
            "checker": role_md("checker", extra="must_differ_from: [writer]\n"),
        }, [{"id": "write", "role": "writer", "output": "w.md"}, {"id": "check", "role": "checker", "output": "c.md"}])
        pol = self.kit / "policy.json"
        pol.write_text(json.dumps(dict(json.loads(pol.read_text()), scoring={
            "criteria": ["correctness", "completeness", "format"], "weight_outcome": 0.6, "min_samples": 2,
            "min_machines": 2, "half_life_days": 60, "blind_terms": ["openai"]})), encoding="utf-8")
        self.spec = root / "spec.md"
        self.spec.write_text("spec")
        self.cfg = kit.load(self.kit)

    def tearDown(self):
        self.tmp.cleanup()

    def score(self, subject="good", judge="bad", outcome="pass", scores="correctness=5,completeness=5,format=5",
              model="m1", machine="A"):
        os.environ["TEAM_CORE_MACHINE"] = machine
        try:
            return run_cli("--kit", str(self.kit), "score", "--workflow", "wf", "--step", "check", "--role", "checker",
                           "--subject-vendor", subject, "--subject-model", model, "--judge-vendor", judge,
                           "--judge-model", "j", "--task-file", str(self.spec), "--outcome", outcome,
                           "--scores", scores)
        finally:
            del os.environ["TEAM_CORE_MACHINE"]

    def row(self, ts, outcome="pass", judge=5, model="m1", machine="A", vendor="good"):
        return {"ts": ts, "machine": machine, "role": "checker", "stack": None, "outcome": outcome, "blind": True,
                "subject": {"vendor": vendor, "model": model}, "judge": {"vendor": "bad", "model": "j"},
                "scores": {"correctness": judge, "completeness": judge, "format": judge}}

    def test_score_writes_row_without_task_content(self):
        rc, out = self.score()
        self.assertEqual(rc, 0, out)
        files = list((self.kit / "data" / "scores").glob("*.jsonl"))
        self.assertEqual(len(files), 1)
        row = json.loads(files[0].read_text())
        self.assertEqual((row["subject"]["vendor"], row["judge"]["vendor"], row["blind"]), ("good", "bad", True))
        self.assertNotIn("spec", json.dumps(row).replace("spec.md", ""))

    def test_score_rejects_self_judging_and_bad_criteria(self):
        self.assertEqual(self.score(judge="good")[0], kit.EXIT_USAGE)
        self.assertEqual(self.score(scores="correctness=5")[0], kit.EXIT_USAGE)
        self.assertEqual(self.score(scores="correctness=9,completeness=5,format=5")[0], kit.EXIT_USAGE)

    def test_team_core_data_overrides_data_dir(self):
        self.assertEqual(kit.data_dir(self.cfg), self.kit / "data")
        with tempfile.TemporaryDirectory() as d:
            os.environ["TEAM_CORE_DATA"] = d
            try:
                self.assertEqual(kit.data_dir(self.cfg), Path(d))
                rc, out = self.score()
                self.assertEqual(rc, 0, out)
                self.assertEqual(len(list((Path(d) / "scores").glob("*.jsonl"))), 1)
                self.assertFalse((self.kit / "data").exists())
            finally:
                del os.environ["TEAM_CORE_DATA"]

    def test_machine_id_env_and_legacy_fallback(self):
        saved = {k: os.environ.pop(k, None) for k in ("TEAM_CORE_MACHINE", "AI_SETUP_MACHINE")}
        try:
            os.environ["AI_SETUP_MACHINE"] = "box"
            legacy = kit.machine_id()
            os.environ["TEAM_CORE_MACHINE"] = "box"
            self.assertEqual(kit.machine_id(), legacy)
            os.environ["TEAM_CORE_MACHINE"] = "other"
            self.assertNotEqual(kit.machine_id(), legacy)
        finally:
            for k, v in saved.items():
                os.environ.pop(k, None)
                if v is not None:
                    os.environ[k] = v

    def test_value_is_60_outcome_40_judge(self):
        rules = kit.scoring_rules(self.cfg)
        self.assertAlmostEqual(kit.row_value(self.row("2026-01-01T00:00:00", "pass", 1), rules), 0.6)
        self.assertAlmostEqual(kit.row_value(self.row("2026-01-01T00:00:00", "fail", 5), rules), 0.4)
        self.assertIsNone(kit.row_value(self.row("2026-01-01T00:00:00", "error"), rules))

    def test_aggregate_status_and_recommend(self):
        rows = [self.row("2026-01-01T00:00:00", machine="A"), self.row("2026-01-02T00:00:00", machine="A")]
        e = kit.aggregate(self.cfg, rows)["entries"][0]
        self.assertEqual((e["ranking"][0]["status"], e["recommend"]), ("provisional", None))  # 1 machine
        rows.append(self.row("2026-01-03T00:00:00", machine="B"))
        e = kit.aggregate(self.cfg, rows)["entries"][0]
        self.assertEqual((e["ranking"][0]["status"], e["recommend"], e["ranking"][0]["score"]), ("confirmed", "good", 5.0))
        rows.append(self.row("2026-01-04T00:00:00", model="m2"))  # new model -> m1 stale
        st = {r["model"]: r["status"] for r in kit.aggregate(self.cfg, rows)["entries"][0]["ranking"]}
        self.assertEqual(st, {"m1": "stale", "m2": "provisional"})
        self.cfg["vendors"]["good"]["effort"] = {"low": {"model": "m2"}, "medium": {"model": "m2"}, "high": {"model": "m1"}}
        st = {r["model"]: r["status"] for r in kit.aggregate(self.cfg, rows)["entries"][0]["ranking"]}
        self.assertEqual(st, {"m1": "confirmed", "m2": "provisional"})  # both configured: neither is stale

    def test_aggregate_drops_self_judging_and_is_deterministic(self):
        bad = self.row("2026-01-01T00:00:00", vendor="bad")
        self.assertEqual(kit.aggregate(self.cfg, [bad])["entries"], [])
        rows = [self.row("2026-01-01T00:00:00"), self.row("2026-03-01T00:00:00", machine="B", judge=1, outcome="fail")]
        self.assertEqual(kit.aggregate(self.cfg, rows), kit.aggregate(self.cfg, list(reversed(rows))))

    def test_aggregate_cli_and_check(self):
        self.score(machine="A")
        self.score(machine="B")
        self.assertEqual(run_cli("--kit", str(self.kit), "aggregate", "--check")[0], kit.EXIT_FAIL)
        self.assertEqual(run_cli("--kit", str(self.kit), "aggregate")[0], 0)
        self.assertEqual(run_cli("--kit", str(self.kit), "aggregate", "--check")[0], 0)
        board = json.loads((self.kit / "data" / "leaderboard.json").read_text())
        self.assertEqual(board["entries"][0]["recommend"], "good")

    def test_log_and_cli_output_stay_outside_task_dir(self):
        ctx = self.work / "ctx.md"
        ctx.write_text("Review the diff against the spec")
        self.task.mkdir()
        (self.task / "kit_log.jsonl").write_text(json.dumps({"step": "old", "status": "skip"}) + "\n")  # legacy task
        rc, out = run_cli("--kit", str(self.kit), "run", "wf", "write", "--level", "L", "--workdir", str(self.work),
                          "--task-dir", str(self.task), "--context", str(ctx))
        self.assertEqual(rc, 0, out)
        leaked = [f.name for f in self.task.iterdir() if "good" in f.read_text() or "good" in f.name or "bad" in f.name]
        self.assertEqual(leaked, [])
        self.assertEqual([e["step"] for e in kit.read_log(self.task)], ["old", "write"])

    def blind_kit(self):
        # fake judge: reads the prompt, takes the "- X: path" lines, scores 4 everywhere; 2 if the submission contains "weak"
        judge = ("import sys,re,json,pathlib; p=re.search('from (.+) and follow', sys.argv[-1]).group(1); "
                 "t=pathlib.Path(p).read_text(encoding='utf-8'); o=re.search('Output file: (.+)', t).group(1).strip(); "
                 "c=re.findall('^- ([A-Z]): (.+)$', t, re.M); "
                 "r=dict((L, dict(correctness=2 if 'weak' in pathlib.Path(f).read_text() else 4, completeness=4, format=4)) for L,f in c); "
                 "pathlib.Path(o).write_text(json.dumps(r))")
        vj = self.kit / "vendors.json"
        vs = json.loads(vj.read_text())
        for v in ("good", "bad"):
            vs[v]["cmd"] = ["{bin}", "-c", judge, "{access}", "{prompt}"]
        vj.write_text(json.dumps(vs))
        (self.kit / "roles" / "blind_judge.md").write_text(role_md("blind_judge", vendors="[good, bad, missing]"))
        a, b = self.work / "a.md", self.work / "b.md"
        a.write_text("answer 1")
        b.write_text("weak answer 2")
        return a, b

    def test_blind_cross_scores_without_self_judging(self):
        a, b = self.blind_kit()
        rc, out = run_cli("--kit", str(self.kit), "blind", "--task-dir", str(self.task), "--workflow", "wf",
                          "--step", "write", "--role", "writer", "--task-file", str(self.spec),
                          "--candidate", "good:m1=%s:pass" % a, "--candidate", "bad:m2=%s:fail" % b)
        self.assertEqual(rc, 0, out)
        rows = [json.loads(l) for f in (self.kit / "data" / "scores").glob("*.jsonl") for l in f.read_text().splitlines()]
        pairs = sorted((r["subject"]["vendor"], r["judge"]["vendor"], r["scores"]["correctness"], r["blind"]) for r in rows)
        self.assertEqual(pairs, [("bad", "good", 2, True), ("good", "bad", 4, True)])
        names = [f.name for f in (self.task / "blind").iterdir()]
        self.assertFalse([n for n in names if "good" in n or "bad" in n], names)
        self.assertFalse(any("good" in (self.task / "blind" / n).read_text() for n in names if n.endswith("prompt.md")))

    def test_blind_refuses_candidate_naming_vendor_or_without_other_judge(self):
        a, b = self.blind_kit()
        b.write_text("Written by OpenAI")
        args = ["--kit", str(self.kit), "blind", "--task-dir", str(self.task), "--workflow", "wf", "--step", "write",
                "--role", "writer", "--task-file", str(self.spec), "--candidate", "good:m1=%s:pass" % a]
        self.assertEqual(run_cli(*(args + ["--candidate", "bad:m2=%s:pass" % b]))[0], kit.EXIT_USAGE)
        b.write_text("answer 2")
        rc, out = run_cli(*(args + ["--candidate", "bad:m2=%s:pass" % b, "--judges", "good"]))
        self.assertEqual(rc, kit.EXIT_USAGE)  # good's submission has no judge from another vendor left
        self.assertIn("has no judge from a different vendor", out)

    def test_independent_role_rejects_context_naming_vendor(self):
        ctx = self.work / "ctx.md"
        ctx.write_text("This code was written by OpenAI")
        rc, out = run_cli("--kit", str(self.kit), "run", "wf", "check", "--level", "L", "--workdir", str(self.work),
                          "--task-dir", str(self.task), "--context", str(ctx))
        self.assertEqual(rc, kit.EXIT_USAGE)
        self.assertIn("openai", out)
        ctx.write_text("Review the diff against the spec")
        rc, out = run_cli("--kit", str(self.kit), "run", "wf", "check", "--level", "L", "--workdir", str(self.work),
                          "--task-dir", str(self.task), "--context", str(ctx))
        self.assertEqual(rc, 0, out)


class PanelLogic(unittest.TestCase):
    """Consensus decisions and agreement metrics: pure functions, no CLI calls."""

    def v(self, *verdicts):
        return {"judge%d" % i: {"verdict": x, "reason": "r"} for i, x in enumerate(verdicts, 1)}

    def test_auto_mode_unanimous_decides_split_goes_to_human(self):
        self.assertEqual(kit.panel_decide(self.v("pass", "pass", "pass"), "auto"), "pass")
        self.assertEqual(kit.panel_decide(self.v("fail", "fail"), "auto"), "fail")
        self.assertEqual(kit.panel_decide(self.v("pass", "fail", "pass"), "auto"), "human")

    def test_auto_pass_never_auto_fails_and_human_always_human(self):
        self.assertEqual(kit.panel_decide(self.v("pass", "pass"), "auto-pass"), "pass")
        self.assertEqual(kit.panel_decide(self.v("fail", "fail"), "auto-pass"), "human")
        self.assertEqual(kit.panel_decide(self.v("pass", "pass", "pass"), "human"), "human")

    def test_min_agree_and_min_judges(self):
        self.assertEqual(kit.panel_decide(self.v("pass", "pass", "fail"), "auto", min_agree=0.66), "pass")
        self.assertEqual(kit.panel_decide(self.v("pass"), "auto"), "human")  # 1 judge < min_judges 2
        broken = dict(self.v("pass", "pass"), judge3={"verdict": "maybe"})
        self.assertEqual(kit.panel_decide(broken, "auto", min_agree=1.0), "pass")  # broken vote dropped, 2 valid remain

    def test_cohen_kappa(self):
        self.assertAlmostEqual(kit.cohen_kappa(["pass", "pass", "fail", "fail"], ["pass", "fail", "fail", "fail"]), 0.5)
        self.assertEqual(kit.cohen_kappa(["pass", "pass"], ["pass", "pass"]), 1.0)
        self.assertIsNone(kit.cohen_kappa([], []))

    def test_agreement_per_judge_panel_and_shared_blind_spot(self):
        votes = [
            {"id": "q1", "category": "a", "votes": self.v("pass", "pass")},
            {"id": "q2", "category": "a", "votes": self.v("pass", "pass")},  # both judges agree, human says fail
            {"id": "q3", "category": "a", "votes": self.v("fail", "pass")},
            {"id": "q4", "category": "b", "votes": self.v("fail", "fail")},
        ]
        labels = {"q1": "pass", "q2": "fail", "q3": "fail", "q4": "fail", "qx": "pass"}
        t = kit.panel_agreement(votes, labels)
        a = t["categories"]["a"]
        self.assertEqual(a["n"], 3)
        self.assertAlmostEqual(a["judges"]["judge1"]["pct"], 2 / 3)
        self.assertAlmostEqual(a["judges"]["judge2"]["pct"], 1 / 3)
        self.assertEqual((a["panel"]["decided"], a["panel"]["correct"]), (2, 1))  # q1 right, q2 wrong, q3 split
        self.assertEqual(a["shared_blind_spots"], ["q2"])
        self.assertEqual(t["categories"]["b"]["panel"]["correct"], 1)
        self.assertEqual(t["unlabeled"], 0)
        self.assertEqual(t["missing_votes"], ["qx"])


class PanelCli(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.kit, self.task = root / "kit", root / "task"
        self.kit.mkdir()
        make_kit(self.kit, {"writer": role_md("writer")}, [{"id": "write", "role": "writer", "output": "w.md"}])
        # fake judge: reads items.jsonl named in the prompt; an answer containing "wrong" -> fail; vendor "bad" always passes
        judge = ("import sys,re,json,pathlib; p=re.search('from (.+) and follow', sys.argv[-1]).group(1); "
                 "t=pathlib.Path(p).read_text(encoding='utf-8'); o=re.search('Output file: (.+)', t).group(1).strip(); "
                 "it=re.search('Items: (.+)', t).group(1).strip(); lax='LAX' in sys.argv[-2]; "
                 "rows=[json.loads(l) for l in pathlib.Path(it).read_text(encoding='utf-8').splitlines()]; "
                 "pathlib.Path(o).write_text(json.dumps(dict((r['id'], dict(verdict='pass' if lax or 'wrong' not in r['answer'] else 'fail', reason='x')) for r in rows)))")
        vj = self.kit / "vendors.json"
        vs = json.loads(vj.read_text())
        vs["good"]["cmd"] = ["{bin}", "-c", judge, "{access}", "STRICT", "{prompt}"]
        vs["bad"]["cmd"] = ["{bin}", "-c", judge, "{access}", "LAX", "{prompt}"]
        vs["third"] = dict(vs["good"])
        vj.write_text(json.dumps(vs))
        (self.kit / "roles" / "eval_judge.md").write_text(role_md("eval_judge", vendors="[good, bad, third, missing]"))
        self.results = root / "results.jsonl"
        self.results.write_text("\n".join(json.dumps(r) for r in [
            {"id": "q1", "category": "a", "question": "?", "answer": "right", "expected": "right", "model": "openai-x"},
            {"id": "q2", "category": "a", "question": "?", "answer": "wrong", "expected": "right"},
            {"id": "q3", "category": "b", "question": "?", "answer": "right", "expected": "right"},
        ]) + "\n", encoding="utf-8")
        self.rubric = root / "rubric.md"
        self.rubric.write_text("pass if the meaning is right")
        self.modes = root / "modes.json"
        self.modes.write_text(json.dumps({"a": "auto", "b": "auto-pass"}))

    def tearDown(self):
        self.tmp.cleanup()

    def panel(self, *extra):
        return run_cli("--kit", str(self.kit), "panel", "--task-dir", str(self.task), "--results", str(self.results),
                       "--rubric", str(self.rubric), *extra)

    def votes(self):
        return {r["id"]: r for r in (json.loads(l) for l in (self.task / "panel" / "votes.jsonl").read_text().splitlines())}

    def test_panel_decides_by_mode_and_queues_rest_for_human(self):
        rc, out = self.panel("--modes", str(self.modes), "--system-vendor", "third")
        self.assertEqual(rc, 0, out)
        v = self.votes()
        self.assertEqual(sorted(v["q1"]["votes"]), ["judge1", "judge2"])  # third excluded: it is the system vendor
        self.assertEqual((v["q1"]["decision"], v["q2"]["decision"], v["q3"]["decision"]), ("pass", "human", "pass"))
        queue = (self.task / "panel" / "human_queue.md").read_text()
        self.assertIn("q2", queue)
        self.assertNotIn("## q1", queue)
        files = list((self.task / "panel").iterdir())
        leaked = [f.name for f in files if any(n in f.name or n in f.read_text() for n in ("good", "bad", "third"))]
        self.assertEqual(leaked, [])
        self.assertNotIn("openai", (self.task / "panel" / "items.jsonl").read_text())  # only fields needed for grading are kept

    def test_default_mode_is_human_and_refuses_without_two_judges(self):
        rc, out = self.panel()
        self.assertEqual(rc, 0, out)
        self.assertEqual({r["decision"] for r in self.votes().values()}, {"human"})
        rc, out = run_cli("--kit", str(self.kit), "panel", "--task-dir", str(self.tmp.name) + "/t2", "--results",
                          str(self.results), "--rubric", str(self.rubric), "--judges", "good")
        self.assertEqual(rc, kit.EXIT_USAGE)
        self.assertIn("2 judges", out)

    def test_agree_writes_anonymous_table(self):
        self.assertEqual(self.panel("--system-vendor", "third")[0], 0)
        labels = Path(self.tmp.name) / "labels.jsonl"
        labels.write_text("\n".join(json.dumps(x) for x in [
            {"id": "q1", "label": "pass"}, {"id": "q2", "label": "fail"}, {"id": "q3", "label": "pass"}]))
        rc, out = run_cli("--kit", str(self.kit), "agree", "--task-dir", str(self.task), "--labels", str(labels))
        self.assertEqual(rc, 0, out)
        t = json.loads((self.task / "panel" / "agreement.json").read_text())
        self.assertEqual(t["categories"]["a"]["n"], 2)
        self.assertIn("judge1", (self.task / "panel" / "agreement.md").read_text())
        self.assertNotIn("good", (self.task / "panel" / "agreement.md").read_text())


if __name__ == "__main__":
    unittest.main()
