"""Edge cases of resumed workers that the acceptance tests in test_resume.py leave open."""
import json
import unittest
from pathlib import Path

import test_resume
from test_kit import kit, role_md


class Rules(unittest.TestCase):
    def errors(self, rule=None, running=None):
        cfg = kit.load()
        if rule is not None:
            next(s for s in cfg["workflows"]["code"]["steps"] if s["id"] == "code")["resume"] = rule
        if running is not None:
            cfg["vendors"]["codex"]["session"]["running"] = running
        return kit.validate(cfg)

    def test_complete_rules_are_accepted(self):
        """Mutant: m7 and m10, both keys together were refused and no test noticed."""
        self.assertEqual(self.errors({"max": 1, "new_levels": ["XL"]}, ["usd", "tokens"]), [])

    def test_bad_rules_are_named(self):
        """Mutant: m2, a wrong resume rule passed validation."""
        for rule in ({"max": 0}, {"max": True}, {"new_levels": ["HUGE"]}, {"rounds": 2}, []):
            with self.subTest(rule=rule):
                self.assertTrue(any("resume takes" in e for e in self.errors(rule)))
        self.assertTrue(any("session needs" in e for e in self.errors(running=["minutes"])))


class Edges(unittest.TestCase):
    setUp, configure, plan, calls, cli, step, git_init, assert_new, delegate, finish = (
        getattr(test_resume.Resume, n) for n in ("setUp", "configure", "plan", "calls", "cli", "step", "git_init", "assert_new", "delegate", "finish"))

    def test_work_of_the_lead_ends_the_session(self):
        """AC4: the lead did a round itself, so the old worker no longer knows the code."""
        role = self.kit / "roles" / "writer.md"
        role.write_text(role_md("writer", access="write-code", extra="inline: true\n"))
        self.step()
        self.cli("log", "--workflow", "wf", "--step", "code", "--vendor", "good", "--reason", "small rest")
        self.step()
        self.assert_new()

    def test_thread_with_another_effort_starts_new(self):
        """AC4: a thread keeps the effort it started with, so a bigger size needs a new worker."""
        path = self.kit / "workflows" / "wf.json"
        wf = kit.read_json(path)
        wf["effort"]["XS"] = "low"
        path.write_text(kit.json.dumps(wf))
        self.step("code", "--delegate", level="XS", expected=kit.EXIT_DELEGATE)
        self.finish()
        self.delegate(kind="DELEGATE")

    def test_retry_skips_the_vendor_that_failed(self):
        """Bug: the retry of a resumed round on the second vendor went to that same vendor again."""
        self.step("code", "--delegate", "--vendor", "bad", "--reason", "try", expected=kit.EXIT_DELEGATE)
        self.finish()
        self.delegate(kind="CONTINUE")
        self.cli("finish", "--step", "code", "--ref", "x", "--failed", "quota", expected=kit.EXIT_FAIL)
        self.delegate()
        self.finish()
        self.assertEqual([e["vendor"] for e in kit.read_log(self.task)], ["bad", "bad", "good"])

    def test_unfinished_test_may_be_corrected(self):
        """Bug: the half-written test of a stopped coder was locked, so the next one could not repair it."""
        self.git_init()
        self.delegate()
        (self.work / "test_new.py").write_text("half\n")
        self.cli("finish", "--step", "code", "--ref", "x", "--failed", "quota", expected=kit.EXIT_FAIL)
        self.delegate()
        self.assertNotIn("test_new.py", kit.read_lock(self.task))

    def test_second_failure_is_not_blamed_for_the_first_ones_edits(self):
        """Bug: both vendors counted as authors, which left nobody to review."""
        self.git_init()
        self.plan({"fail": True, "edit": "app.py"}, {"fail": True})
        self.step(expected=kit.EXIT_FAIL)
        self.assertEqual([e.get("left_edits") for e in kit.read_log(self.task)], [["app.py"], None])


class Findings(unittest.TestCase):
    setUp, configure, plan, calls, cli, step, git_init, delegate, finish = (
        getattr(test_resume.Resume, n) for n in ("setUp", "configure", "plan", "calls", "cli", "step", "git_init", "delegate", "finish"))

    def context(self, text):
        path = self.root / "context"
        path.write_text(text)
        return "--context", str(path)

    def test_replacement_gets_the_first_brief_too(self):
        """Bug: after a failed resume the new worker got only the feedback, not the path of the spec."""
        self.plan({}, {"fail": True})
        self.step("code", *self.context("Spec: /spec.md"))
        self.step("code", *self.context("Fix rounding"))
        prompt = self.calls()[-1]["prompt"]
        self.assertIn("Spec: /spec.md", prompt)
        self.assertIn("Fix rounding", prompt)
        self.assertNotIn("Spec: /spec.md", self.calls()[1]["prompt"])

    def test_delegated_replacement_gets_the_first_brief_too(self):
        """Bug: the same loss when the retry is a separate delegated call."""
        self.step("code", "--delegate", *self.context("Spec: /spec.md"), expected=kit.EXIT_DELEGATE)
        self.finish()
        self.delegate(kind="CONTINUE")
        self.cli("finish", "--step", "code", "--ref", "x", "--failed", "quota", expected=kit.EXIT_FAIL)
        call = json.loads(self.step("code", "--delegate", *self.context("Fix rounding"), expected=kit.EXIT_DELEGATE).split("DELEGATE: ")[1].splitlines()[0])
        prompt = Path(call["task"].split("instructions from ")[1].split(" and follow")[0]).read_text()
        self.assertIn("Spec: /spec.md", prompt)
        self.assertIn("Fix rounding", prompt)

    def test_same_brief_is_not_repeated(self):
        """AC5: a new worker with the complete brief does not get it twice."""
        for _ in range(2):
            self.step("code", "--new", *self.context("Spec: /spec.md"))
        self.assertEqual(self.calls()[-1]["prompt"].count("Spec: /spec.md"), 1)

    def test_continue_without_thread_ends_the_session(self):
        """AC10: without --thread the next round is new, also after a CONTINUE."""
        self.delegate()
        self.finish()
        self.delegate(kind="CONTINUE")
        self.finish(thread=None)
        self.delegate(kind="DELEGATE")

    def test_deleted_file_is_reported_until_restored(self):
        """Bug: a stopped worker had deleted a new file, and nobody was told."""
        self.git_init()
        app = self.work / "app.py"
        app.write_text("whole\n")
        self.delegate()
        app.unlink()
        self.cli("finish", "--step", "code", "--ref", "x", "--failed", "quota", expected=kit.EXIT_FAIL)
        log = kit.read_log(self.task)
        self.assertEqual(kit.unfinished_edits(self.work, self.task, None, log, "code"), ["app.py"])
        self.assertIn("app.py (deleted)", kit.unfinished_note(self.work, ["app.py"]))
        app.write_text("whole\n")
        self.assertEqual(kit.unfinished_edits(self.work, self.task, None, log, "code"), [])

    def test_each_counter_resets_on_its_own(self):
        """AC9: one counter that starts again does not make the others count twice."""
        self.plan(dict(usage=dict(new=100, cached=50, out=10)), dict(usage=dict(new=150, cached=20, out=15)))
        self.step()
        self.step()
        self.assertEqual(kit.read_log(self.task)[-1]["tokens"], dict(new=50, cached=20, out=5))

    def test_new_levels_must_be_a_list(self):
        """Bug: validate crashed on new_levels: true."""
        self.assertTrue(any("resume takes" in e for e in Rules.errors(self, {"new_levels": True})))

    def test_breaker_may_not_change_an_older_test_after_a_failure(self):
        """Actor: a replacement test breaker that weakens a test it was not left with."""
        role = self.kit / "roles" / "judge.md"
        role.write_text(role_md("judge", access="write-tests", extra="must_differ_from: [writer, tester]\nverdict: true\n") + "End with VERDICT: PASS\n")
        self.git_init()
        (self.work / "test_old.py").write_text("assert True\n")
        self.plan({"fail": True, "edit": "test_new.py"}, {"edit": "test_old.py"})
        self.assertIn("test_old.py was changed", self.step("break", expected=kit.EXIT_BLOCKED))


class Upgrade(unittest.TestCase):
    setUp, configure, plan, calls, cli, step, context = (
        getattr(c, n) for c, n in ((test_resume.Resume, "setUp"), (test_resume.Resume, "configure"), (test_resume.Resume, "plan"), (test_resume.Resume, "calls"),
                                   (test_resume.Resume, "cli"), (test_resume.Resume, "step"), (Findings, "context")))

    def test_feedback_is_not_kept_as_the_first_brief(self):
        """Bug: when round one had no brief, the feedback of a resumed round was saved as if it were the first brief."""
        self.step()
        self.step("code", *self.context("Fix rounding"))
        self.assertIsNone(kit.read_log(self.task)[-1].get("brief"))


if __name__ == "__main__":
    unittest.main()
