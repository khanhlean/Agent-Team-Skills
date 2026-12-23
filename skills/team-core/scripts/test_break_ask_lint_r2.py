"""Round-2 adversarial tests against fixes in commit 8098b92."""
import os
import unittest

import test_gates as gates
from test_ask_lint_reasons import LINT, WF
from test_kit import kit, run_cli


class BreakAskLintRound2(unittest.TestCase):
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

    def test_next_test_does_not_steal_previous_test_trailing_comment(self):
        """AC6. A comment indented at the end of test_first belongs to test_first, not directly above test_second."""
        self.workflow(LINT, test_reasons=True)
        path = "tests/test_adjacent.py"
        self.g.put(path, (
            "class TestAdjacent:\n"
            "    def test_first(self):\n"
            "        assert 1\n"
            "        # AC3\n"
            "    def test_second(self):\n"
            "        assert 2\n"
        ))
        out = self.expect(self.lint(), 12)
        self.assertIn("%s: test_second" % path, out)
        out = self.expect(self.g.ready(), 12)
        self.assertIn("%s: test_second" % path, out)

    @unittest.skipIf(os.name == "nt", "Windows has no file names with a colon")
    def test_lint_blocks_changed_line_in_path_ending_with_colon_digits(self):
        """AC3. A path ending with ':digits' (e.g. 'file:10') must still be matched in 'file:10:2: fresh'."""
        self.workflow(LINT)
        name = "file:10"
        self.g.put(name, "x = 1\ny = 2\n")
        self.g.put("app.py", "x = 1\ny = 2\n")
        out = self.expect(self.diagnostic("app.py:1: old\n%s:2: fresh" % name), 12)
        self.assertIn("fresh", out)

    def test_trailing_comment_after_blank_line_in_body_counts(self):
        """AC6. An indented comment at the end of a test body after a blank line is still inside the test."""
        self.workflow(LINT, test_reasons=True)
        self.g.put("tests/test_blank_trail.py", (
            "def test_a():\n"
            "    assert 1\n"
            "\n"
            "    # AC3\n"
        ))
        self.expect(self.lint(), 0)


if __name__ == "__main__":
    unittest.main()
