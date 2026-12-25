"""Round 2 failing breaker test for feat-resume-workers."""
import unittest

import test_resume
from test_kit import role_md


class BreakRound2(unittest.TestCase):
    setUp, configure, plan, calls, cli, step, git_init, assert_new, delegate, finish = (
        getattr(test_resume.Resume, n) for n in (
            "setUp", "configure", "plan", "calls", "cli", "step", "git_init", "assert_new", "delegate", "finish"))

    def test_single_role_test_breaker_partial_edit_can_be_fixed(self):
        """AC7: single-role --role test_breaker (on demand) must let attempt 2 fix a partial test left by attempt 1."""
        self.git_init()
        (self.kit / "roles" / "breaker.md").write_text(
            role_md("breaker", access="write-tests", extra="must_differ_from: [writer, tester]\nverdict: true\n")
            + "End with VERDICT: PASS\n")
        worker = (self.root / "worker.py").read_text().replace(
            "Path(action['edit']).write_text('partial = 1\\n')",
            "Path(action['edit']).write_text(action.get('text', 'partial = 1\\n'))")
        (self.root / "worker.py").write_text(worker)
        self.plan({"fail": True, "edit": "test_break_x.py", "text": "# partial\n"},
                  {"edit": "test_break_x.py", "text": "# fixed\n"})
        self.cli("run", "--role", "breaker", "--effort", "high", "--workdir", str(self.work), expected=0)


if __name__ == "__main__":
    unittest.main()
