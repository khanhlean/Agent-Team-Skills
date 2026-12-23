"""Tests for the gates kit.py enforces: verdicts, red/green, test lock, access, question step, size floor, ready."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import kit  # noqa: E402
from test_kit import make_kit, role_md, run_cli  # noqa: E402  (also points TEAM_CORE_STATE to a temp folder)

# Fake worker: applies the edits in $GATE_ACT to the workdir, then writes its result with the given last line.
WORKER = '''
import json, os, pathlib, re, subprocess, sys
act = json.loads(os.environ.get("GATE_ACT") or "{}")
for path, text in act.get("write", {}).items():
    p = pathlib.Path(path); p.parent.mkdir(parents=True, exist_ok=True); p.write_text(text, encoding="utf-8")
for path in act.get("delete", []):
    os.remove(path)
if act.get("git"):
    subprocess.run(["git"] + act["git"], check=True)
if act.get("commit"):
    subprocess.run(["git", "commit", "-qam", "worker"], check=True)
prompt = pathlib.Path(re.search("from (.+) and follow", sys.argv[-1]).group(1)).read_text(encoding="utf-8")
out = pathlib.Path(re.search("Output file: (.+)", prompt).group(1).strip())
out.write_text("report\\n" + act.get("last", "VERDICT: PASS") + "\\n", encoding="utf-8")
sys.exit(act.get("exit", 0))
'''
PY = '"%s"' % sys.executable
DECISIONS = "# Decisions\n\n## Asked\n| q | a |\n\n## Defaults\n- none\n"


class Gates(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(os.environ.pop, "GATE_ACT", None)
        root = Path(self.tmp.name)
        self.kit, self.work, self.task = root / "kit", root / "work", root / "task"
        self.kit.mkdir()
        self.work.mkdir()
        make_kit(self.kit, {
            "tester": role_md("tester", access="write-tests"),
            "writer": role_md("writer", access="write-code", extra="inline: true\n"),
            "checker": role_md("checker", extra="verdict: true\nmust_differ_from: [writer]\n") + "End with VERDICT: PASS\n",
        }, [{"id": "ask", "lead": "ask the user", "needs": ["decisions.md"], "levels": ["L"], "gate": "user"},
            {"id": "tests", "role": "tester", "output": "t.md", "levels": ["L"]},
            {"id": "red", "lead": "see it fail", "check": "red", "levels": ["L"]},
            {"id": "code", "role": "writer", "output": "w.md"},
            {"id": "green", "lead": "see it pass", "check": "green"},
            {"id": "review", "role": "checker", "output": "c.md", "fresh": True}])
        (root / "worker.py").write_text(WORKER, encoding="utf-8")
        cmd = ["{bin}", str(root / "worker.py"), "{access}", "{prompt}"]
        eff = {e: {} for e in kit.EFFORTS}
        self.save("vendors.json", {v: {"bin": [sys.executable], "cmd": cmd, "access": {"*": []}, "effort": eff} for v in ("good", "bad")})
        self.edit("workflows/wf.json", floor={"level": "L", "paths": ["*migrations/*"], "diff_regex": [r"^\+.*sudo\("]},
                  auto_merge=["S", "L"])
        self.put("app.py", "x = 1\n")
        self.put("tests/test_old.py", "def test_old():\n    assert x == 1\n")
        for args in (["init", "-q"], ["config", "user.email", "t@t"], ["config", "user.name", "t"], ["config", "core.autocrlf", "false"],
                     ["add", "."], ["commit", "-qm", "init"]):
            subprocess.run(["git", "-C", str(self.work)] + args, check=True)
        self.base = subprocess.run(["git", "-C", str(self.work), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()

    def save(self, name, data):
        (self.kit / name).write_text(json.dumps(data), encoding="utf-8")

    def edit(self, name, **changes):
        self.save(name, dict(json.loads((self.kit / name).read_text(encoding="utf-8")), **changes))

    def put(self, name, text):
        p = self.work / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    def common(self, level):
        return ["--level", level, "--workdir", str(self.work), "--task-dir", str(self.task), "--base", self.base]

    def run_step(self, step, level="S", *extra, **act):
        os.environ["GATE_ACT"] = json.dumps(act)
        return run_cli("--kit", str(self.kit), "run", "wf", step, *(self.common(level) + list(extra)))

    def check(self, step, code, level="S"):
        return run_cli("--kit", str(self.kit), "check", "wf", step, *(self.common(level) + ["--cmd", '%s -c "%s"' % (PY, code)]))

    def ready(self, level="S"):
        return run_cli("--kit", str(self.kit), "ready", "wf", *self.common(level))

    def decide(self):
        self.task.mkdir(parents=True, exist_ok=True)
        (self.task / "decisions.md").write_text(DECISIONS, encoding="utf-8")

    def full_run(self, level="L"):
        """Every step passes."""
        self.decide()
        steps = [self.run_step("tests", level, write={"tests/test_new.py": "def test_new():\n    assert y\n"}),
                 self.check("red", "raise SystemExit(1)", level)] if level == "L" else []
        steps += [self.run_step("code", level, write={"app.py": "x = 1\ny = 2\n"}), self.check("green", "print('Ran 3 tests')", level),
                  self.run_step("review", level)]
        for rc, out in steps:
            self.assertEqual(rc, 0, out)

    # verdicts
    def test_verdict_decides_the_exit_code(self):
        for last, rc, verdict in (("VERDICT: PASS", 0, "PASS"), ("**VERDICT: CONDITIONS**", 0, "CONDITIONS"),
                                  ("VERDICT: FAIL", kit.EXIT_BLOCKED, "FAIL"), ("looks fine", kit.EXIT_BLOCKED, None)):
            got, out = self.run_step("review", last=last)
            self.assertEqual(got, rc, out)
            self.assertEqual(kit.read_log(self.task)[-1]["verdict"], verdict)

    def test_last_verdict_line_wins(self):
        self.assertEqual(self.run_step("review", last="VERDICT: PASS\ntext\nVERDICT: FAIL")[0], kit.EXIT_BLOCKED)

    # red and green
    def test_check_runs_the_command_itself(self):
        self.assertEqual(self.check("red", "raise SystemExit(1)", "L")[0], 0)
        self.assertEqual(self.check("red", "pass", "L")[0], kit.EXIT_BLOCKED)
        self.assertEqual(self.check("green", "pass")[0], 0)
        self.assertEqual(self.check("green", "raise SystemExit(1)")[0], kit.EXIT_BLOCKED)
        self.assertEqual(self.check("green", "print('Ran 0 tests in 0.000s')")[0], kit.EXIT_BLOCKED)
        self.assertEqual(self.check("green", "print('Ran 10 tests in 0.1s')")[0], 0)
        self.assertEqual([e["status"] for e in kit.read_log(self.task)], ["ok", "fail", "ok", "fail", "fail", "ok"])

    def test_missing_command_is_not_red(self):
        rc, out = run_cli("--kit", str(self.kit), "check", "wf", "red", *(self.common("L") + ["--cmd", "no-such-cmd-xyz"]))
        self.assertEqual(rc, kit.EXIT_BLOCKED, out)

    def test_check_only_for_check_steps(self):
        self.assertEqual(self.check("code", "pass")[0], kit.EXIT_USAGE)

    # test lock
    def test_coder_may_add_tests_but_not_change_them(self):
        self.decide()
        old = (self.work / "tests/test_old.py").read_text(encoding="utf-8")
        self.assertEqual(self.run_step("code", "L", write={"tests/test_old.py": old + "\ndef test_more():\n    assert 1\n"})[0], 0)
        rc, out = self.run_step("code", "L", write={"tests/test_old.py": "def test_old():\n    assert True\n"})
        self.assertEqual(rc, kit.EXIT_BLOCKED, out)
        self.assertIn("tests/test_old.py", out)

    def test_deleting_or_skipping_a_test_is_a_violation(self):
        self.decide()
        old = (self.work / "tests/test_old.py").read_text(encoding="utf-8")
        self.assertEqual(self.run_step("code", "L", write={"tests/test_old.py": "@unittest.skip('x')\n" + old})[0], kit.EXIT_BLOCKED)
        self.put("tests/test_old.py", old)
        self.assertEqual(self.run_step("code", "L", delete=["tests/test_old.py"])[0], kit.EXIT_BLOCKED)

    def test_new_run_of_the_test_writer_resets_the_lock(self):
        self.full_run()
        changed = {"tests/test_new.py": "def test_new():\n    assert y == 2\n"}
        self.assertEqual(self.run_step("tests", "L", write=changed)[0], 0)
        self.assertEqual(self.run_step("code", "L")[0], 0)

    def test_without_a_test_writer_a_changed_test_goes_to_a_person(self):
        rc, out = self.run_step("code", "S", write={"tests/test_old.py": "def test_old():\n    assert x == 2\n"})
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.check("green", "pass")[0], 0)
        self.assertEqual(self.run_step("review")[0], 0)
        rc, out = self.ready()
        self.assertEqual(rc, kit.EXIT_ASK, out)
        self.assertIn("tests/test_old.py", out)

    def test_lead_edit_of_a_locked_test_is_seen_by_ready(self):
        self.full_run()
        self.put("tests/test_new.py", "def test_new():\n    pass\n")
        rc, out = self.ready("L")
        self.assertEqual(rc, kit.EXIT_BLOCKED)
        self.assertIn("tests/test_new.py", out)

    # access
    def test_read_only_role_must_not_touch_the_tree(self):
        rc, out = self.run_step("review", write={"app.py": "x = 3\n"})
        self.assertEqual(rc, kit.EXIT_BLOCKED, out)
        self.assertIn("app.py", out)
        self.assertEqual(self.run_step("review", write={"new.txt": "x"})[0], kit.EXIT_BLOCKED)

    def test_commit_by_a_worker_is_seen(self):
        self.put("app.py", "x = 5\n")
        self.assertEqual(self.run_step("review", commit=True)[0], kit.EXIT_BLOCKED)

    def test_files_in_the_task_folder_do_not_count(self):
        self.task = self.work / "plans" / "t"
        self.assertEqual(self.run_step("review")[0], 0)

    def test_test_writer_must_not_change_production_code(self):
        self.decide()
        self.assertEqual(self.run_step("tests", "L", write={"app.py": "x = 9\n"})[0], kit.EXIT_BLOCKED)

    def test_workdir_without_git_still_runs(self):
        with tempfile.TemporaryDirectory() as d:
            rc, out = run_cli("--kit", str(self.kit), "run", "wf", "review", "--level", "S", "--workdir", d, "--task-dir", str(self.task))
        self.assertEqual(rc, 0, out)

    # question step
    def test_question_step_blocks_until_decisions_are_written(self):
        rc, out = self.run_step("tests", "L")
        self.assertEqual(rc, kit.EXIT_BLOCKED)
        self.assertIn("decisions.md", out)
        self.task.mkdir(parents=True, exist_ok=True)
        (self.task / "decisions.md").write_text("ok\n", encoding="utf-8")
        self.assertEqual(self.run_step("tests", "L")[0], kit.EXIT_BLOCKED)
        self.decide()
        self.assertEqual(self.run_step("tests", "L")[0], 0)
        self.assertEqual(self.run_step("code", "S")[0], 0)  # the step is not part of S

    def test_inline_step_needs_the_answers_too(self):
        rc, _ = run_cli("--kit", str(self.kit), "log", "--task-dir", str(self.task), "--workflow", "wf", "--step", "code",
                        "--level", "L", "--vendor", "good", "--reason", "inline")
        self.assertEqual(rc, kit.EXIT_BLOCKED)

    # found in review
    def test_green_without_a_visible_test_count_goes_to_a_person(self):
        self.full_run("S")
        self.assertEqual(self.check("green", "print('done')")[0], 0)
        rc, out = self.ready()
        self.assertEqual(rc, kit.EXIT_ASK, out)
        self.assertIn("how many tests", out)

    def test_zero_tests_next_to_another_count_goes_to_a_person(self):
        self.full_run("S")
        self.check("green", "print('1 passed lint check'); print('Ran 0 tests in 0.000s')")
        self.assertEqual(self.ready()[0], kit.EXIT_ASK)

    def test_production_file_staged_by_the_test_writer_is_seen(self):
        self.decide()
        rc, out = self.run_step("tests", "L", write={"new_app.py": "x = 1\n"}, git=["add", "new_app.py"])
        self.assertEqual(rc, kit.EXIT_BLOCKED, out)

    def test_skipped_green_blocks(self):
        self.full_run("S")
        run_cli("--kit", str(self.kit), "log", "--task-dir", str(self.task), "--workflow", "wf", "--step", "green", "--status", "skip", "--reason", "x")
        self.assertEqual(self.ready()[0], kit.EXIT_BLOCKED)

    def test_staged_deletion_or_rename_by_the_test_writer_is_seen(self):
        self.decide()
        self.assertEqual(self.run_step("tests", "L", git=["rm", "-q", "app.py"])[0], kit.EXIT_BLOCKED)
        subprocess.run(["git", "-C", str(self.work), "reset", "-q", "--hard"], check=True)
        self.assertEqual(self.run_step("tests", "L", git=["mv", "app.py", "other.py"])[0], kit.EXIT_BLOCKED)

    def test_condition_that_starts_to_match_later_blocks(self):
        wf = json.loads((self.kit / "workflows/wf.json").read_text(encoding="utf-8"))
        guard = {"id": "guard", "role": "checker", "output": "g.md", "when": {"paths": ["*controllers/*"]}}
        self.edit("workflows/wf.json", steps=wf["steps"] + [guard])
        self.assertEqual(self.run_step("guard")[0], kit.EXIT_SKIP)
        self.full_run("S")
        self.assertEqual(self.ready()[0], 0)
        self.put("controllers/main.py", "x = 1\n")
        self.check("green", "print('Ran 3 tests')")
        self.run_step("review")
        rc, out = self.ready()
        self.assertEqual(rc, kit.EXIT_BLOCKED, out)
        self.assertIn("guard", out)

    def test_declined_optional_step_does_not_need_a_person(self):
        wf = json.loads((self.kit / "workflows/wf.json").read_text(encoding="utf-8"))
        extra = {"id": "extra", "role": "checker", "output": "e.md", "when": {"ask_user": "Run it?"}}
        self.edit("workflows/wf.json", steps=[extra] + wf["steps"])
        self.full_run("S")
        self.assertEqual(self.ready()[0], kit.EXIT_ASK)  # nobody answered yet
        run_cli("--kit", str(self.kit), "log", "--task-dir", str(self.task), "--workflow", "wf", "--step", "extra", "--status", "skip", "--reason", "user: no")
        rc, out = self.ready()
        self.assertEqual(rc, 0, out)

    def test_verdict_must_be_the_last_line(self):
        for last in ("VERDICT: PASS\nstill checking", "VERDICT: PASS or maybe not", "> VERDICT: PASS", "VERDICT: PASS."):
            self.assertEqual(self.run_step("review", last=last)[0], kit.EXIT_BLOCKED)

    def test_replaced_tests_need_their_own_red(self):
        self.full_run()
        self.run_step("tests", "L", write={"tests/test_new.py": "def test_new():\n    assert z\n"})
        self.run_step("code", "L", write={"app.py": "z = 1\n"})
        self.check("green", "print('Ran 3 tests')", "L")
        self.run_step("review", "L")
        rc, out = self.ready("L")
        self.assertEqual(rc, kit.EXIT_BLOCKED, out)
        self.assertIn("red", out)

    def test_a_later_failed_red_counts(self):
        self.decide()
        self.run_step("tests", "L", write={"tests/test_new.py": "assert y\n"})
        self.check("red", "raise SystemExit(1)", "L")
        self.check("red", "pass", "L")
        self.run_step("code", "L", write={"app.py": "y = 2\n"})
        self.check("green", "print('Ran 3 tests')", "L")
        self.run_step("review", "L")
        self.assertEqual(self.ready("L")[0], kit.EXIT_BLOCKED)

    def test_inline_log_needs_a_known_level(self):
        for extra in ([], ["--level", "Q"]):
            rc, _ = run_cli("--kit", str(self.kit), "log", "--task-dir", str(self.task), "--workflow", "wf", "--step", "code",
                            "--vendor", "good", "--reason", "inline", *extra)
            self.assertEqual(rc, kit.EXIT_USAGE)

    def test_failed_worker_that_edited_files_stops_the_step(self):
        rc, out = self.run_step("review", write={"app.py": "x = 3\n"}, exit=3)
        self.assertEqual(rc, kit.EXIT_BLOCKED, out)
        self.assertEqual(len(kit.read_log(self.task)), 1)  # no second attempt on changed files

    def test_floor_reads_new_files_with_accents(self):
        cfg = kit.load()
        self.put("mô_hình/đơn.py", "x = self.sudo()\n")
        self.assertEqual(kit.below_floor(cfg, cfg["workflows"]["code"], "S", ["odoo"], self.work, self.base), "L")
        self.assertIsNone(kit.below_floor(cfg, cfg["workflows"]["code"], "S", [], self.work, self.base))

    def test_the_word_skip_in_a_comment_is_fine(self):
        self.decide()
        old = (self.work / "tests/test_old.py").read_text(encoding="utf-8")
        self.assertEqual(self.run_step("code", "L", write={"tests/test_old.py": old + "# do not skip empty rows\n# @pytest.mark.skip was here\n"})[0], 0)
        for mark in ("@pytest.mark.skipif(True)", "    self.skipTest('x')", "    pytest.xfail('later')", "@unittest.expectedFailure"):
            self.assertEqual(self.run_step("code", "L", write={"tests/test_old.py": mark + "\n" + old})[0], kit.EXIT_BLOCKED, mark)
            self.put("tests/test_old.py", old)

    def test_python_cache_files_do_not_count(self):
        self.assertEqual(self.run_step("review", write={"tests/__pycache__/a.pyc": "x"})[0], 0)

    def test_tracked_files_in_a_cache_folder_count(self):
        self.put(".pytest_cache/fixture.txt", "a\n")
        for args in (["add", "-f", "."], ["commit", "-qm", "fixture"]):
            subprocess.run(["git", "-C", str(self.work)] + args, check=True)
        self.assertEqual(self.run_step("review", write={".pytest_cache/fixture.txt": "b\n"})[0], kit.EXIT_BLOCKED)

    # ready
    def test_ready_when_everything_passed(self):
        self.full_run()
        rc, out = self.ready("L")
        self.assertEqual(rc, 0, out)

    def test_ready_survives_the_commit_but_not_a_later_edit(self):
        self.full_run()
        for args in (["add", "."], ["commit", "-qm", "done"]):
            subprocess.run(["git", "-C", str(self.work)] + args, check=True)
        self.assertEqual(self.ready("L")[0], 0)
        self.put("app.py", "x = 1\ny = 3\n")
        rc, out = self.ready("L")
        self.assertEqual(rc, kit.EXIT_BLOCKED)
        self.assertIn("green", out)
        self.assertIn("review", out)

    def test_ready_blocks_on_a_missing_or_failed_gate(self):
        self.assertEqual(self.ready()[0], kit.EXIT_BLOCKED)
        self.full_run("S")
        self.assertEqual(self.ready()[0], 0)
        self.run_step("review", last="VERDICT: FAIL")
        self.assertEqual(self.ready()[0], kit.EXIT_BLOCKED)

    def test_red_must_come_before_the_code(self):
        self.decide()
        self.run_step("tests", "L", write={"tests/test_new.py": "assert y\n"})
        self.run_step("code", "L", write={"app.py": "x = 1\ny = 2\n"})
        self.check("red", "raise SystemExit(1)", "L")
        self.check("green", "print('Ran 3 tests')", "L")
        self.run_step("review", "L")
        rc, out = self.ready("L")
        self.assertEqual(rc, kit.EXIT_BLOCKED, out)
        self.assertIn("red", out)

    def test_sizes_outside_auto_merge_need_a_person(self):
        self.edit("workflows/wf.json", auto_merge=["S"])
        self.full_run()
        self.assertEqual(self.ready("L")[0], kit.EXIT_ASK)

    def test_diff_bigger_than_the_size_needs_a_person(self):
        self.run_step("code", write={"app.py": "x = env.sudo()\n"})
        self.check("green", "pass")
        rc, out = self.run_step("review")
        self.assertIn("at least L", out)
        rc, out = self.ready()
        self.assertEqual(rc, kit.EXIT_ASK, out)
        self.assertIn("at least L", out)

    def test_same_vendor_review_needs_a_person(self):
        self.edit("policy.json", same_vendor_fallback=True)
        vendors = json.loads((self.kit / "vendors.json").read_text(encoding="utf-8"))
        vendors["bad"]["bin"] = ["no-such-cli-xyz"]
        self.save("vendors.json", vendors)
        self.full_run("S")
        rc, out = self.ready()
        self.assertEqual(rc, kit.EXIT_ASK, out)
        self.assertIn("same vendor", out)

    def test_ready_needs_base(self):
        with self.assertRaises(SystemExit):
            run_cli("--kit", str(self.kit), "ready", "wf", "--level", "S", "--workdir", str(self.work), "--task-dir", str(self.task))

    def test_repo_without_a_commit_still_runs(self):
        with tempfile.TemporaryDirectory() as d:
            subprocess.run(["git", "-C", d, "init", "-q"], check=True)
            cmd = ["--kit", str(self.kit), "run", "wf", "review", "--level", "S", "--workdir", d, "--task-dir", str(self.task)]
            rc, out = run_cli(*cmd)
            self.assertEqual(rc, 0, out)
            os.environ["GATE_ACT"] = json.dumps({"write": {"a.py": "x"}})
            self.assertEqual(run_cli(*cmd)[0], kit.EXIT_BLOCKED)
            for args in (["config", "user.email", "t@t"], ["config", "user.name", "t"], ["add", "."]):
                subprocess.run(["git", "-C", d] + args, check=True)
            os.environ["GATE_ACT"] = json.dumps({"commit": True})
            self.assertEqual(run_cli(*cmd)[0], kit.EXIT_BLOCKED)


class ShippedConfig(unittest.TestCase):
    def test_every_workflow_asks_the_user_from_m_up(self):
        for name, wf in kit.load()["workflows"].items():
            for level in [lv for lv in wf["levels"] if lv not in ("XS", "S")]:
                asks = [s for s in wf["steps"] if "decisions.md" in s.get("needs", []) and level in s.get("levels", [level])]
                self.assertTrue(asks, "%s %s has no question step" % (name, level))
                self.assertTrue(all(s.get("gate") == "user" and "grilling" in s["lead"] for s in asks), name)

    def test_reviewers_give_a_verdict_and_code_has_its_gates(self):
        cfg = kit.load()
        self.assertEqual({n for n, r in cfg["roles"].items() if r.get("verdict")}, {"code_reviewer", "security_reviewer", "change_reviewer", "test_breaker"})
        wf = cfg["workflows"]["code"]
        self.assertEqual({s["id"]: s["check"] for s in wf["steps"] if "check" in s}, {"red": "red", "lint": "lint", "green": "green", "verify": "verify", "mutation": "mutation"})
        self.assertEqual(wf["auto_merge"], ["XS", "S", "M"])

    def test_validate_rejects_broken_gates(self):
        cfg = kit.load()
        cfg["roles"]["code_reviewer"]["body"] = "no line"
        wf = cfg["workflows"]["code"]
        wf["auto_merge"], wf["floor"] = ["Z"], {"level": "Q", "diff_regex": ["("]}
        next(s for s in wf["steps"] if s["id"] == "green")["check"] = "blue"
        errs = "\n".join(kit.validate(cfg))
        for needle in ("VERDICT", "auto_merge", "floor", "check"):
            self.assertIn(needle, errs)


if __name__ == "__main__":
    unittest.main()
