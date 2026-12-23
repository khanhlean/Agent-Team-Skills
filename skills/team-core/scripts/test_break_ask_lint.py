"""Adversarial tests that break ask-first, lint and test-reason gates."""
import os
import unittest

import static_checks
import test_gates as gates
from test_ask_lint_reasons import LINT, WF
from test_kit import kit, run_cli


class BreakAskLint(unittest.TestCase):
    def setUp(self):
        self.g = gates.Gates()
        self.addCleanup(self.g.doCleanups)
        self.g.setUp()
        self.steps = {s["id"]: s for s in kit.load(self.g.kit)["workflows"]["wf"]["steps"]}

    def workflow(self, *steps, **fields):
        self.g.edit(WF, steps=[self.steps[s] if isinstance(s, str) else s for s in steps], **fields)

    def cli(self, *args):
        return run_cli("--kit", str(self.g.kit), *args)

    def expect(self, result, code):
        rc, out = result
        self.assertEqual(rc, code, out)
        return out

    def lint(self, cmd=None):
        return self.cli("lint", "wf", *self.g.common("S"), *(["--cmd", cmd] if cmd else []))

    def diagnostic(self, text, code=1):
        script = self.g.kit / "lint.py"
        script.write_text("print(%r)\nraise SystemExit(%d)\n" % (text, code), encoding="utf-8")
        return self.lint('%s "%s"' % (gates.PY, script))

    def test_usefixtures_decorator_is_still_a_test_and_needs_a_reason(self):
        """AC6. A test decorated with @pytest.mark.usefixtures is a test, not a pytest fixture."""
        self.workflow(LINT, test_reasons=True)
        path = "tests/test_usefix.py"
        self.g.put(path, "import pytest\n\n@pytest.mark.usefixtures('db')\ndef test_with_usefixtures():\n    assert True\n")
        out = self.expect(self.lint(), 12)
        self.assertIn("%s: test_with_usefixtures" % path, out)
        out = self.expect(self.g.ready(), 12)
        self.assertIn("%s: test_with_usefixtures" % path, out)

    def test_lint_skip_with_blank_reason_does_not_unlock_green_or_review(self):
        """AC5. Skipping lint with a blank reason must not unlock green, review or ready."""
        self.workflow(LINT, "green", "review")
        self.g.put("app.py", "x = 2\n")
        rc, _ = self.cli("log", "--workflow", "wf", "--step", "lint", "--task-dir", str(self.g.task),
                         "--level", "S", "--status", "skip", "--reason", "   ")
        if rc == 0:
            self.expect(self.g.check("green", "open('ran', 'w').close()"), 12)
            self.assertFalse((self.g.work / "ran").exists())
            self.expect(self.g.run_step("review"), 12)
            self.expect(self.g.ready(), 12)

    @unittest.skipIf(os.name == "nt", "Windows has no file names with a colon")
    def test_lint_blocks_changed_line_in_path_with_colons(self):
        """AC3. A path containing colons and digits (e.g. timestamp) must still be matched in path:line: text."""
        self.workflow(LINT)
        name = "2026-12-23T10:20:30.py"
        self.g.put(name, "x = 1\ny = 2\n")
        self.g.put("app.py", "x = 1\ny = 2\n")
        out = self.expect(self.diagnostic("app.py:1: old\n%s:2: fresh" % name), 12)
        self.assertIn("fresh", out)

    def test_a_killed_linter_blocks_even_after_an_old_problem(self):
        """Bug: a custom command that printed one old problem and then crashed was taken as a clean run."""
        self.workflow(LINT)
        self.g.put("app.py", "x = 1\ny = 2\n")
        self.assertIn("cannot be trusted", self.expect(self.diagnostic("app.py:1: old", 139), 12))

    def test_header_of_a_second_table_is_no_answer(self):
        """Bug: two tables under Asked, both without a row, counted as one answer."""
        table = "| q | answer |\n|---|---|\n"
        self.assertEqual(static_checks.answered(table + "\n### More\n" + table), 0)
        self.assertEqual(static_checks.answered(table + "| a | yes |\n\n" + table + "| b | no |\n"), 2)

    def test_comment_after_the_last_statement_counts(self):
        """Bug: a reason in a comment at the end of the test was not seen; one of the next function must not count."""
        self.workflow(LINT, test_reasons=True)
        self.g.put("tests/test_new.py", "def test_a():\n    assert 1\n    # AC3\n")
        self.expect(self.lint(), 0)
        self.g.put("tests/test_new.py", "def test_a():\n    assert 1\n# AC3\ndef helper():\n    pass\n")
        self.expect(self.lint(), 12)


if __name__ == "__main__":
    unittest.main()
