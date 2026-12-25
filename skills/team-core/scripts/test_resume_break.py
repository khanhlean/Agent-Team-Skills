"""Failing breaker tests for resumed workers (feat-resume-workers)."""
import json
import unittest

import test_resume
from test_kit import kit, role_md


class BreakResume(unittest.TestCase):
    setUp, configure, plan, calls, cli, step, git_init, assert_new, delegate, finish = (
        getattr(test_resume.Resume, n) for n in (
            "setUp", "configure", "plan", "calls", "cli", "step", "git_init", "assert_new", "delegate", "finish"))

    def test_test_breaker_partial_edit_can_be_fixed_by_second_attempt(self):
        """AC7: when a test_breaker stops partway after creating a test file, attempt 2 told to fix it must not be blocked."""
        self.git_init()
        (self.kit / "roles" / "breaker.md").write_text(
            role_md("breaker", access="write-tests", extra="must_differ_from: [writer, tester]\nverdict: true\n")
            + "End with VERDICT: PASS\n")
        wf_path = self.kit / "workflows" / "wf.json"
        wf = json.loads(wf_path.read_text())
        for s in wf["steps"]:
            if s["id"] == "break":
                s["role"] = "breaker"
        wf_path.write_text(json.dumps(wf))
        worker = (self.root / "worker.py").read_text().replace(
            "Path(action['edit']).write_text('partial = 1\\n')",
            "Path(action['edit']).write_text(action.get('text', 'partial = 1\\n'))")
        (self.root / "worker.py").write_text(worker)
        self.plan({"fail": True, "edit": "test_break_x.py", "text": "# partial\n"},
                  {"edit": "test_break_x.py", "text": "# fixed\n"})
        self.step("break", expected=0)

    def test_claude_without_cost_json_field_does_not_subtract_per_turn_list_price(self):
        """AC9: when running=['usd'] and cost_json_field is absent, per-turn list_price must not be subtracted."""
        self.configure("session_id", "usd")
        self.plan({"usage": {"new": 1000, "cached": 0, "out": 100}},
                  {"usage": {"new": 1000, "cached": 0, "out": 100}})
        self.step("code")
        self.step("code")
        first, second = kit.read_log(self.task)
        self.assertEqual(first["usd"], 0.02)
        self.assertEqual(second["usd"], 0.02)

    def test_validate_reports_non_iterable_running_instead_of_crashing(self):
        """Bug: validate must return an error message rather than raising TypeError when session.running is a bool/int."""
        cfg = kit.load()
        cfg["vendors"]["codex"]["session"]["running"] = True
        errs = kit.validate(cfg)
        self.assertTrue(any("session" in e and "codex" in e for e in errs), errs)


if __name__ == "__main__":
    unittest.main()
