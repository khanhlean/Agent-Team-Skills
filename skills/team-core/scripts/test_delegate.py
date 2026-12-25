"""Tests for 'kit.py run --delegate' and 'kit.py finish': the lead's app runs the worker, the engine keeps every gate."""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_kit
from test_kit import kit, make_kit, role_md, run_cli

CALL = {"driverKind": "drv", "model": "{model}", "options": {"level": "{word}"}}


class Delegate(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.kit, self.work, self.task = root / "kit", root / "work", root / "task"
        self.kit.mkdir()
        self.work.mkdir()
        verdict = role_md("checker", extra="must_differ_from: [writer]\nverdict: true\n") + "End with VERDICT: PASS\n"
        make_kit(self.kit, {
            "writer": role_md("writer", access="write-code", extra="inline: true\n"),
            "checker": verdict,
            "tester": role_md("tester", access="write-tests"),
        }, [{"id": "tests", "role": "tester", "output": "t.md"},
            {"id": "write", "role": "writer", "output": "w.md"},
            {"id": "check", "role": "checker", "output": "c.md"}])
        self.edit_vendors(lambda v: v.update(delegate=CALL, effort={e: {"model": "m-" + e, "word": e} for e in kit.EFFORTS}))
        p = self.kit / "vendors.json"
        vendors = json.loads(p.read_text(encoding="utf-8"))
        for name in ("good", "bad"):
            (root / name).mkdir()
            vendors[name].update(transcripts={"format": "codex", "paths": [str(root / name / "*.jsonl")]}, price_per_mtok={"new": 10, "cached": 1, "out": 100})
        p.write_text(json.dumps(vendors), encoding="utf-8")
        for args in (["init", "-q"], ["config", "user.email", "t@example.com"], ["config", "user.name", "t"]):
            subprocess.run(["git", "-C", str(self.work)] + args, check=True)
        (self.work / "app.py").write_text("x = 1\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(self.work), "add", "."], check=True)
        subprocess.run(["git", "-C", str(self.work), "commit", "-qm", "base"], check=True)

    def edit_vendors(self, change):
        p = self.kit / "vendors.json"
        vendors = json.loads(p.read_text(encoding="utf-8"))
        for v in vendors.values():
            change(v)
        p.write_text(json.dumps(vendors), encoding="utf-8")

    def cli(self, cmd, *args):
        return run_cli("--kit", str(self.kit), cmd, *args, "--task-dir", str(self.task))

    def ask(self, step, *extra):
        return self.cli("run", "wf", step, "--level", "L", "--workdir", str(self.work), "--delegate", *extra)

    def call(self, step, *extra):
        rc, out = self.ask(step, *extra)
        self.assertEqual(rc, kit.EXIT_DELEGATE, out)
        return json.loads(next(ln for ln in out.splitlines() if ln.startswith("DELEGATE: "))[len("DELEGATE: "):])

    def finish(self, step, *extra):
        return self.cli("finish", "--step", step, *(extra or ("--ref", "task-1")))

    def result(self, name, text="done"):
        (self.task / name).write_text(text, encoding="utf-8")

    def transcript(self, vendor, call, model="m-high"):
        """What the worker's own CLI leaves behind."""
        lines = [{"type": "turn_context", "payload": {"model": model}},
                 {"type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": call["task"]}]}},
                 {"type": "event_msg", "payload": {"type": "token_count", "info": {"total_token_usage": {
                     "input_tokens": 3000, "cached_input_tokens": 1000, "output_tokens": 500}}}}]
        (self.kit.parent / vendor / "s.jsonl").write_text("\n".join(map(json.dumps, lines)), encoding="utf-8")

    def test_report_shows_tokens_and_cost_of_the_worker(self):
        """Bug: delegated runs were 'n/a' in the report, so the user could not see what a task cost."""
        call = self.call("write")
        self.result("w.md")
        self.transcript("good", call)
        rc, out = self.finish("write")
        self.assertEqual(rc, 0, out)
        self.assertNotIn("NOTE", out)
        e = kit.read_log(self.task)[-1]
        self.assertEqual((e["tokens"], e["usd"], e["worker_model"], e["seen"]), ({"new": 2000, "cached": 1000, "out": 500}, 0.071, "m-high", True))
        self.assertRegex(self.cli("report")[1], r"\| Write 1 \| good \| 2K \| 1K \| 500 \| [\d.]+ \| 0\.07 \|")

    def test_another_vendor_than_asked_does_not_count(self):
        """Actor: a lead that starts the worker on another provider, so that somebody reviews their own work."""
        call = self.call("write")
        self.result("w.md")
        self.transcript("bad", call)
        rc, out = self.finish("write")
        self.assertEqual(rc, kit.EXIT_BLOCKED, out)
        self.assertIn("bad did the work", out)
        self.assertEqual(kit.read_log(self.task)[-1]["status"], "fail")
        self.assertIn("| Write 1 (failed) | bad |", self.cli("report")[1])  # the cost belongs to the one that did it

    def test_another_model_is_reported(self):
        """Actor: a lead that picks a cheaper model."""
        call = self.call("write")
        self.result("w.md")
        self.transcript("good", call, model="small")
        self.assertIn("ran on small", self.finish("write")[1])
        e = kit.read_log(self.task)[-1]
        self.assertEqual((e["tokens"]["new"], e["usd"]), (2000, None))  # the price of 'small' is not known

    def test_another_vendor_on_an_unknown_model_has_no_price(self):
        """Bug: with both wrong, the report charged the default model's price of the vendor that ran."""
        call = self.call("write")
        self.result("w.md")
        self.transcript("bad", call, model="small")
        self.assertEqual(self.finish("write")[0], kit.EXIT_BLOCKED)
        e = kit.read_log(self.task)[-1]
        self.assertEqual((e["worker_vendor"], e["tokens"]["new"], e["usd"]), ("bad", 2000, None))

    def test_two_calls_at_the_same_moment(self):
        """Bug: the call that lost had already replaced the prompt of the one that won."""
        for name in "AB":
            (self.task.parent / name).write_text("context " + name, encoding="utf-8")
        won = self.call("write", "--context", str(self.task.parent / "A"))
        real, seen = kit.read_delegated, []

        def late(task, step):  # the second call looked before the first one was saved
            seen.append(step)
            return None if len(seen) == 1 else real(task, step)
        with mock.patch.object(kit, "read_delegated", late), mock.patch.object(kit, "must_wait", return_value=None):
            rc, out = self.ask("write", "--context", str(self.task.parent / "B"))
        self.assertEqual(rc, kit.EXIT_USAGE, out)
        self.assertIn("just now", out)
        prompt, = self.task.glob("write.*prompt.md")
        self.assertIn(str(prompt.resolve()), won["task"])
        self.assertIn("context A", prompt.read_text(encoding="utf-8"))

    def test_without_a_transcript_a_person_decides(self):
        """Actor: a worker on another machine. Nothing shows which AI ran, so ready may not say yes by itself."""
        self.call("write")
        self.result("w.md")
        self.assertIn("no transcript", self.finish("write")[1])
        out = self.cli("ready", "wf", "--level", "L", "--workdir", str(self.work), "--base", "HEAD")[1]
        self.assertIn("write: no transcript shows which AI", out)

    def test_call_carries_the_vendor_model_effort_and_the_prompt_file(self):
        """Bug: a worker started as a plain command never shows up as a subagent; the call must be complete enough to pass on as it is."""
        call = self.call("write")
        self.assertEqual(call["target"], {"driverKind": "drv", "model": "m-high", "options": {"level": "high"}})
        self.assertEqual((call["role"], call["mode"]), ("implementation", "async"))
        prompt = next(self.task.glob("write.*.prompt.md"))
        self.assertIn(str(prompt.resolve()), call["task"])
        self.assertIn(str(self.work.resolve()), call["task"])
        self.assertIn("Output file:", prompt.read_text(encoding="utf-8"))
        self.assertFalse((self.task / "w.md").exists())  # no CLI was started
        self.assertEqual(kit.read_log(self.task), [])

    def test_finish_logs_the_run_like_a_cli_run(self):
        """Actor: the lead. The log entry decides who may review, so it needs the vendor, and the ref to find the worker again."""
        self.call("write")
        self.result("w.md")
        rc, out = self.finish("write")
        self.assertEqual(rc, 0, out)
        self.assertIn("RESULT: ", out)
        e = kit.read_log(self.task)[-1]
        self.assertEqual((e["status"], e["vendor"], e["via"], e["ref"], e["attempt"]), ("ok", "good", "delegate", "task-1", 1))
        self.assertEqual(self.call("check")["target"]["driverKind"], "drv")
        self.assertEqual(kit.read_delegated(self.task, "check")["vendor"], "bad")  # good wrote the code
        self.assertEqual(self.cli("report")[0], 0)

    def test_finish_needs_a_call_and_a_ref(self):
        """Actor: a lead that did the step itself and wants it recorded as another vendor's work."""
        self.task.mkdir()
        self.result("w.md")
        self.assertEqual(self.finish("write")[0], kit.EXIT_USAGE)
        self.call("write")
        self.assertEqual(self.cli("finish", "--step", "write")[0], kit.EXIT_USAGE)
        self.assertEqual(self.finish("write", "--ref", " ")[0], kit.EXIT_USAGE)
        self.assertEqual(kit.read_log(self.task), [])

    def test_a_result_from_before_the_call_does_not_count(self):
        """Bug: an old result file would pass for the new worker's."""
        self.task.mkdir()
        self.result("w.md")
        os.utime(self.task / "w.md", (1, 1))
        self.call("write")
        rc, out = self.finish("write")
        self.assertEqual(rc, kit.EXIT_FAIL, out)
        self.assertEqual(kit.read_log(self.task)[-1]["status"], "fail")

    def test_failed_attempts_move_to_the_next_vendor_and_then_stop(self):
        """Actor: the lead after a worker was stopped. Same limit as for CLI calls."""
        self.call("write")
        rc, out = self.finish("write", "--failed", "provider is off")
        self.assertEqual(rc, kit.EXIT_FAIL, out)
        self.assertIn("rerun", out)
        self.call("write")
        self.assertEqual(kit.read_delegated(self.task, "write")["vendor"], "bad")
        rc, out = self.finish("write", "--failed", "stopped by the user")
        self.assertEqual(rc, kit.EXIT_FAIL, out)
        self.assertIn("failed 2 times", out)
        self.assertEqual([(e["vendor"], e["attempt"], e["exit"]) for e in kit.read_log(self.task)],
                         [("good", 1, "provider is off"), ("bad", 2, "stopped by the user")])
        self.assertEqual(self.ask("write")[0], kit.EXIT_ASK)  # no third call on its own
        self.assertEqual(self.ask("write", "--approved")[0], kit.EXIT_DELEGATE)
        self.assertEqual(kit.read_delegated(self.task, "write")["attempt"], 1)

    def test_going_on_without_delegate_keeps_the_count(self):
        """Bug: a failed delegated attempt followed by CLI calls gave two more tries, starting with the same vendor."""
        self.call("write")
        self.finish("write", "--failed", "the tool does not work here")
        rc, out = self.cli("run", "wf", "write", "--level", "L", "--workdir", str(self.work))
        self.assertEqual(rc, kit.EXIT_FAIL, out)  # only 'bad' was left, and it always fails
        self.assertEqual([(e["vendor"], e["attempt"]) for e in kit.read_log(self.task)], [("good", 1), ("bad", 2)])
        self.assertEqual(self.ask("write")[0], kit.EXIT_ASK)
        self.assertIsNone(kit.read_delegated(self.task, "write"))

    def test_a_result_written_just_before_the_call_does_not_count(self):
        """Bug: a retry within two seconds took the PASS of the attempt before it."""
        self.task.mkdir()
        self.result("c.md", "VERDICT: PASS\n")
        self.call("check")
        self.assertEqual(self.finish("check")[0], kit.EXIT_FAIL)

    def test_locked_tests_hold(self):
        """Mutant: 'strict' or 'single' lost on the way to finish would let the coder rewrite the tests."""
        (self.work / "test_app.py").write_text("def test_x():\n    assert x == 2\n", encoding="utf-8")
        self.call("write")
        self.result("w.md")
        (self.work / "test_app.py").write_text("def test_x():\n    assert True\n", encoding="utf-8")
        rc, out = self.finish("write")
        self.assertEqual(rc, kit.EXIT_BLOCKED, out)
        self.assertIn("test_app.py", kit.read_log(self.task)[-1]["tests_changed"][0])

    def test_gates_after_the_run_still_hold(self):
        """Mutant: finish that skips after_run would let a FAIL verdict and a read-only role's edit through."""
        self.call("check")
        self.result("c.md", "VERDICT: FAIL\n")
        (self.work / "app.py").write_text("x = 2\n", encoding="utf-8")
        rc, out = self.finish("check")
        self.assertEqual(rc, kit.EXIT_BLOCKED, out)
        self.assertIn("verdict FAIL", out)
        self.assertIn("app.py", out)

    def test_edits_made_before_the_call_are_not_blamed_on_the_worker(self):
        """Mutant: the files as they were must survive being saved and read back."""
        (self.work / "app.py").write_text("x = 3\n", encoding="utf-8")
        (self.work / "new.py").write_text("y = 1\n", encoding="utf-8")
        self.call("check")
        self.result("c.md", "VERDICT: PASS\n")
        rc, out = self.finish("check")
        self.assertEqual(rc, 0, out)

    def test_test_writer_may_not_change_code(self):
        """Mutant: the tracked files must survive being saved and read back."""
        self.call("tests")
        self.result("t.md")
        (self.work / "app.py").write_text("x = 2\n", encoding="utf-8")
        rc, out = self.finish("tests")
        self.assertEqual(rc, kit.EXIT_BLOCKED, out)
        self.assertIn("app.py", out)

    def test_nothing_else_touches_the_worktree_while_a_worker_runs(self):
        """Actor: a lead that goes on while the worker is still busy."""
        self.call("write")
        self.assertEqual(self.ask("write")[0], kit.EXIT_BLOCKED)
        rc, out = self.cli("run", "wf", "write", "--level", "L", "--workdir", str(self.work))
        self.assertEqual(rc, kit.EXIT_BLOCKED, out)
        rc, out = self.cli("ready", "wf", "--level", "L", "--workdir", str(self.work), "--base", "HEAD")
        self.assertEqual(rc, kit.EXIT_BLOCKED, out)
        self.assertIn("write", out)
        self.assertEqual(self.cli("cleanup")[0], kit.EXIT_BLOCKED)
        for cmd in ("lint", "verify", "checks"):
            self.assertEqual(self.cli(cmd, "wf", "--level", "L", "--workdir", str(self.work), "--base", "HEAD")[0], kit.EXIT_BLOCKED, cmd)

    def test_roles_that_must_differ_wait_for_each_other(self):
        """Bug: the reviewer was chosen while the coder was not in the log yet, so both could be the same vendor."""
        self.call("write")
        rc, out = self.ask("check")
        self.assertEqual(rc, kit.EXIT_BLOCKED, out)
        self.assertIn("must differ", out)
        self.call("tests")  # an independent role may run beside it

    def test_inline_work_is_not_logged_while_its_reviewer_runs(self):
        """Bug: the lead could log its own code after the reviewer was chosen, so both could be the same vendor."""
        self.call("check")
        rc, out = self.cli("log", "--workflow", "wf", "--level", "L", "--step", "write", "--vendor", "bad", "--reason", "small")
        self.assertEqual(rc, kit.EXIT_BLOCKED, out)
        self.assertEqual(kit.read_log(self.task), [])

    def test_a_worker_of_another_task_protects_the_worktree_too(self):
        """Bug: cleanup of one task could remove the worktree a reviewer of another task was reading."""
        self.call("check")
        mine = self.task.parent / "task2"
        kit.save_start(mine, workdir=str(self.work))
        rc, out = run_cli("--kit", str(self.kit), "cleanup", "--task-dir", str(mine))
        self.assertEqual(rc, kit.EXIT_BLOCKED, out)
        self.assertIn(str(self.task.resolve()), out)
        kit.save_start(mine, workdir=str(self.kit))  # another worktree is free
        self.assertNotIn("still delegated", run_cli("--kit", str(self.kit), "cleanup", "--task-dir", str(mine))[1])

    def test_the_same_worktree_through_another_folder(self):
        """Bug: a reviewer working in a subfolder, or a task that was never started, slipped past the check."""
        (self.work / "sub").mkdir()
        rc, out = self.cli("run", "--role", "checker", "--effort", "high", "--workdir", str(self.work / "sub"), "--delegate")
        self.assertEqual(rc, kit.EXIT_DELEGATE, out)
        mine, fresh = self.task.parent / "task2", self.task.parent / "task3"
        kit.save_start(mine, workdir=str(self.work))
        lint = ("lint", "wf", "--level", "L", "--workdir", str(self.work), "--base", "HEAD", "--task-dir", str(fresh))
        for args in (("cleanup", "--task-dir", str(mine)), lint):
            rc, out = run_cli("--kit", str(self.kit), *args)
            self.assertEqual(rc, kit.EXIT_BLOCKED, out)
            self.assertIn("still delegated", out)
        self.result("checker.md", "VERDICT: PASS\n")
        self.assertEqual(self.finish("checker")[0], 0)
        for args in (("cleanup", "--task-dir", str(mine)), lint):
            self.assertNotIn("still delegated", run_cli("--kit", str(self.kit), *args)[1])

    def test_dry_run_leaves_nothing_behind(self):
        rc, out = self.ask("write", "--dry-run")  # Actor: a lead that only looks
        self.assertEqual(rc, 0, out)
        self.assertIn("m-high", out)
        self.assertFalse(self.task.exists())

    def test_vendor_without_a_delegate_entry_is_a_clear_error(self):
        """Actor: somebody who added a vendor with only a CLI."""
        self.edit_vendors(lambda v: v.pop("delegate"))
        rc, out = self.ask("write")
        self.assertEqual(rc, kit.EXIT_USAGE, out)
        self.assertIn("without --delegate", out)

    def test_plan_mentions_delegate_only_inside_ek_code(self):
        """Actor: a lead in EK Code that never read the docs file."""
        plan = ("wf", "--level", "L", "--workdir", str(self.work))
        with mock.patch.dict(os.environ, {"EKCODE_THREAD_ID": "t"}):
            self.assertIn("--delegate", self.cli("plan", *plan)[1])
        with mock.patch.dict(os.environ):
            os.environ.pop("EKCODE_THREAD_ID", None)
            self.assertNotIn("--delegate", self.cli("plan", *plan)[1])


class DelegateConfig(unittest.TestCase):
    def test_every_shipped_vendor_can_be_delegated(self):
        """Bug: a vendor without the entry would still run as a hidden command."""
        for name, v in kit.load()["vendors"].items():
            for effort in kit.EFFORTS:
                target = kit.delegate_target(name, v, effort)
                self.assertTrue(target["driverKind"] and target["model"] and target["options"], name)
                self.assertNotIn("{", "".join([target["model"], *target["options"].values()]))

    def test_effort_cap_and_shape_are_validated(self):
        """Actor: somebody who edits vendors.json. The quota guard must cover this way of calling too."""
        cfg = kit.load()
        cfg["vendors"]["codex"]["delegate"]["options"] = {"reasoningEffort": "xhigh"}
        self.assertTrue(any("effort above the cap" in e for e in kit.validate(cfg)))
        cfg["vendors"]["codex"]["delegate"]["options"] = {"reasoningEffort": "x{reasoning}"}  # only forbidden once it is filled in
        self.assertTrue(any("'xhigh'" in e for e in kit.validate(cfg)))
        cfg = kit.load()
        for broken in ({"format": "nope", "paths": ["x"]}, [], {"format": "codex", "paths": [None]}, {"format": [], "paths": ["x"]}):
            cfg["vendors"]["codex"]["transcripts"] = broken
            self.assertTrue(any("transcripts" in e for e in kit.validate(cfg)), broken)
        for broken in ({}, {"driverKind": "codex", "model": "{nope}", "options": {}}, {"driverKind": "codex", "model": "m", "options": []}):
            cfg = kit.load()
            cfg["vendors"]["codex"]["delegate"] = broken
            self.assertTrue(any("delegate" in e for e in kit.validate(cfg)), broken)


class Transcripts(unittest.TestCase):
    """Bug: a lead's transcript holds the call id too. Shapes copied from real sessions (2026-12-24)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "s.jsonl"

    def find(self, fmt, *lines, since=0, **vendor):
        self.path.write_text("half a li\n" + "\n".join(map(json.dumps, lines)), encoding="utf-8")
        return kit.worker_usage.find({"v": dict(vendor, transcripts={"format": fmt, "paths": [str(self.path)]})}, "ID7", since)

    def test_claude(self):
        """Mutant: one answer is spread over several lines, its usage counts once."""
        usage = {"input_tokens": 2, "cache_creation_input_tokens": 1000, "cache_read_input_tokens": 500, "output_tokens": 10}
        answer = {"type": "assistant", "timestamp": "2026-12-24T19:18:01Z", "message": {"id": "m", "model": "big-1", "usage": usage}}
        asked = {"type": "user", "message": {"role": "user", "content": "do it (call ID7)"}}
        tool = {"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "content": "(call ID7)"}]}}
        prices = {"big": {"in": 4.0, "cached": 0.2, "out": 20.0}}
        found = self.find("claude", asked, answer, answer, session_prices=prices)
        self.assertEqual((found["tokens"], found["model"], found["vendor"]), ({"new": 1002, "cached": 500, "out": 10}, "big-1", "v"))
        self.assertAlmostEqual(found["usd"], 0.0053, places=4)
        self.assertIsNone(self.find("claude", tool, answer))
        # Bug: EK Code tells the lead in a user message that the task ended, with the id in it: the lead was taken for the worker
        ended = {"type": "user", "message": {"role": "user", "content": "Delegated task node:x%3Adelegate-task%3AID7 [completed]"}}
        self.assertIsNone(self.find("claude", ended, answer))

    def test_agy(self):
        """Mutant: every answer has its own numbers, they are added up."""
        step = {"type": "PLANNER_RESPONSE", "model": "g", "input_tokens": 100, "cache_read_tokens": 40, "output_tokens": 5}
        found = self.find("agy", {"type": "USER_INPUT", "content": "x (call ID7)"}, step, step, price_per_mtok={"new": 1000, "cached": 0, "out": 0})
        self.assertEqual((found["tokens"], found["usd"]), ({"new": 200, "cached": 80, "out": 10}, 0.2))
        self.assertIsNone(self.find("agy", {"type": "RUN_COMMAND", "content": "(call ID7)"}, step))

    def test_codex_without_numbers_and_old_files(self):
        """Bug: unknown must stay unknown, never 0."""
        asked = {"type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "(call ID7)"}]}}
        found = self.find("codex", asked)
        self.assertEqual((found["tokens"], found["usd"]), (None, None))
        output = {"type": "response_item", "payload": {"type": "custom_tool_call_output", "output": [{"type": "input_text", "text": "(call ID7)"}]}}
        self.assertIsNone(self.find("codex", output))
        self.assertIsNone(self.find("codex", asked, since=self.path.stat().st_mtime + 60))


del test_kit  # its tests run from their own file

if __name__ == "__main__":
    unittest.main()
