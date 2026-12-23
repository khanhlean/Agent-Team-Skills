"""Regression tests for the findings of the code review of the ask-first, lint and test-reason gates."""
import unittest
from pathlib import Path
from unittest.mock import patch

import static_checks
import test_ask_lint_reasons as shared
import test_gates as gates
from test_kit import kit

LINT = shared.LINT


class ReviewAskLint(unittest.TestCase):
    # taken one by one: a base class or an imported name would run its tests a second time
    setUp, workflow, cli, expect, lint, diagnostic = (vars(shared.LocalCLI)[n] for n in ("setUp", "workflow", "cli", "expect", "lint", "diagnostic"))

    def skip_lint(self, *where):
        return self.cli("log", "--workflow", "wf", "--step", "lint", "--task-dir", str(self.g.task), "--level", "S", "--status", "skip",
                        "--reason", "only the README changed", *where)

    def test_skipped_lint_covers_only_the_files_of_that_moment(self):
        """Bug: lint skipped for a README change stayed skipped when Python code was added later."""
        where = ["--workdir", str(self.g.work), "--base", self.g.base]
        self.workflow(LINT)
        self.g.put("README.md", "new\n")
        self.expect(self.skip_lint(*where), 0)
        self.expect(self.g.ready(), 11)
        self.g.put("app.py", "x = 2\n")
        self.expect(self.g.ready(), 12)
        self.workflow(LINT, "green", "review")
        self.expect(self.g.check("green", "open('ran', 'w').close()"), 12)
        self.assertFalse((self.g.work / "ran").exists())
        self.expect(self.g.run_step("review"), 12)
        self.expect(self.skip_lint(*where), 0)
        self.expect(self.g.check("green", "print('Ran 1 test')"), 0)

    def test_skipping_lint_needs_the_worktree(self):
        """Bug: a skip that does not know the files cannot say which files it covers."""
        self.workflow(LINT)
        rc, out = self.skip_lint()
        self.assertEqual(rc, 2, out)

    def test_file_that_appears_while_the_linter_runs_blocks(self):
        """Bug: a file created during the run was never linted, yet belonged to the approved fingerprint."""
        self.workflow(LINT)
        self.g.put("app.py", "x = 2\n")
        cmd = '%s -c "open(\'late.py\', \'w\').close()"' % gates.PY
        self.assertIn("changed while", self.expect(self.lint(cmd), 12))
        self.expect(self.lint(cmd), 0)

    def test_reason_is_not_shared_by_neighbours(self):
        """Bug: the last comment inside one test also counted for the test below it."""
        two = "def test_a():\n    assert 1\n    # AC3\n%sdef test_b():\n    assert 2\n"
        for above, missing in (("", ["t.py: test_b"]), ("# AC4\n", []), ("# AC4\n@deco\n", [])):
            with self.subTest(above=above):
                self.assertEqual(static_checks.without_reason({"t.py": (two % above).encode()}, {})[0], missing)

    def test_tests_inside_match_are_found(self):
        """Bug: a test defined in a 'case' block was not seen; a helper inside a function is no test."""
        source = "import sys\nmatch sys.platform:\n    case 'linux':\n        def test_a():\n            def test_inner():\n                pass\n    case _:\n        def test_b():\n            pass\n"
        self.assertEqual(static_checks.without_reason({"t.py": source.encode()}, {})[0], ["t.py: test_a", "t.py: test_b"])

    def test_same_name_in_two_branches_is_two_tests(self):
        """Bug: of two tests with one name (per platform, say) only the last was looked at."""
        one = "    def test_a():\n        %s\n        assert %d\n"
        for first, second, missing in (("pass", "'AC3'", 1), ("'AC3'", "'AC3'", 0), ("pass", "pass", 2)):
            source = "if WINDOWS:\n" + one % (first, 1) + "else:\n" + one % (second, 2)
            with self.subTest(first=first, second=second):
                self.assertEqual(static_checks.without_reason({"t.py": source.encode()}, {})[0], ["t.py: test_a"] * missing)
        moved = ("if WINDOWS:\n" + one % ("pass", 1) + "else:\n" + one % ("pass", 2)).encode()
        self.assertEqual(static_checks.without_reason({"new.py": moved}, {"old.py": moved})[0], [])

    def test_missing_decisions_file_says_an_answer_is_needed(self):
        """AC2."""
        self.workflow(dict(self.steps["ask"], levels=["S"], answers=1), "code")
        for text in (None, "\n"):
            if text:
                self.g.task.mkdir(parents=True, exist_ok=True)
                (self.g.task / "decisions.md").write_text(text, encoding="utf-8")
            with self.subTest(text=text):
                self.assertRegex(self.expect(self.g.run_step("code"), 12), r"decisions\.md.*answer")

    def test_one_diff_per_file_however_many_problems(self):
        """Bug: Git was started again for every problem line."""
        self.workflow(LINT)
        self.g.put("app.py", "x = 2\ny = 3\n")
        with patch.object(kit, "added_lines", wraps=kit.added_lines) as spy:
            self.expect(self.diagnostic("\n".join("app.py:%d: bad" % n for n in (1, 2, 1, 2))), 12)
        self.assertEqual(spy.call_count, 1)


class Guides(unittest.TestCase):
    def test_roles_and_guides_ask_for_useful_tests(self):
        """AC7. Each instruction is in the text the AI really gets."""
        roles = kit.load()["roles"]

        def guide(name):
            return (Path(kit.__file__).resolve().parents[2] / name / "SKILL.md").read_text(encoding="utf-8")
        repeats = ("pass whatever the behaviour", "mock it set up itself", "copies the formula or constant", "tests the framework")
        for name, text, needles in (
                ("code_reviewer", roles["code_reviewer"]["body"], repeats + ("only repeats the code is a major finding", "So is a new test without a reason")),
                ("test_writer", roles["test_writer"]["body"], repeats + ("`Actor: <row>`", "`Mutant: ")),
                ("coder", roles["coder"]["body"], ("reason in the docstring", "`Bug: ...`")),
                ("test_breaker", roles["test_breaker"]["body"], ("docstring", "`AC3`")),
                ("grilling", guide("grilling"), ("1 to 3 questions", "the most expensive", "## After critique")),
                ("team-code", guide("team-code"), ("second time", "lint rule"))):
            for needle in needles:
                with self.subTest(guide=name, needle=needle):
                    self.assertIn(needle, text)


if __name__ == "__main__":
    unittest.main()
