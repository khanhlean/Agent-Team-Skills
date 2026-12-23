"""Question, lint and test-reason gates in the local CLI."""
import os
import shlex
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import test_gates as gates
from test_kit import kit, run_cli

WF = "workflows/wf.json"
LINT = {"id": "lint", "lead": "check changes", "check": "lint"}


class Workflow(unittest.TestCase):
    def test_code_asks_before_spec_and_follows_up_by_size(self):
        """AC1.
        Only the intended sizes require the interview, draft, follow-up and approval.
        """
        wf = kit.load()["workflows"]["code"]
        order = ("diagnose grill spec spec_critique architecture follow_up approve tests red "
                 "code lint green verify mutation break review security bring_back").split()
        self.assertEqual([s["id"] for s in wf["steps"]], order)
        steps = {s["id"]: s for s in wf["steps"]}
        for name, levels, file in (("grill", "S M L XL", "decisions.md"), ("spec", "S M L XL", "spec.md"),
                                   ("follow_up", "L XL", "decisions.md"), ("approve", "M L XL", "spec.md")):
            with self.subTest(step=name):
                step = steps[name]
                self.assertEqual(set(step.get("levels", wf["levels"])), set(levels.split()))
                self.assertEqual(step.get("needs"), [file])
                if name != "spec":
                    self.assertEqual(step.get("gate"), "user")
        self.assertEqual(steps["grill"].get("answers"), 1)
        self.assertIn("After critique", steps["follow_up"].get("sections", {}).get("decisions.md", []))
        self.assertIn("Actors", steps["approve"].get("sections", {}).get("spec.md", []))
        self.assertEqual(steps["lint"].get("check"), "lint")

    def test_code_requires_test_reasons(self):
        """AC6.
        The shipped code workflow opts into the reason gate.
        """
        self.assertIs(kit.load()["workflows"]["code"].get("test_reasons"), True)


class LocalCLI(unittest.TestCase):
    def setUp(self):
        self.g = gates.Gates()
        self.addCleanup(self.g.doCleanups)
        self.g.setUp()
        self.steps = {s["id"]: s for s in kit.load(self.g.kit)["workflows"]["wf"]["steps"]}

    def workflow(self, *steps, **fields):
        self.g.edit(WF, steps=[self.steps[s] if isinstance(s, str) else s for s in steps], **fields)

    def cli(self, *args):
        try:
            return run_cli("--kit", str(self.g.kit), *args)
        except SystemExit as exc:
            self.fail("CLI rejected %s (argparse exit %s)" % (args[0], exc.code))

    def expect(self, result, code):
        rc, out = result
        self.assertEqual(rc, code, out)
        return out

    def log(self, step, status):
        return self.cli("log", "--workflow", "wf", "--step", step, "--task-dir", str(self.g.task),
                        "--workdir", str(self.g.work), "--base", self.g.base,
                        "--level", "S", "--status", status, "--vendor", "good", "--reason", "manual inspection")

    def test_answers_requires_positive_integer_and_decisions(self):
        """AC2.
        Validation identifies invalid answer counts and missing decisions requirements.
        """
        for n, needs in [(v, ["decisions.md"]) for v in (0, -1, True, 1.5, "1")] + [(1, ["spec.md"])]:
            with self.subTest(n=n, needs=needs):
                self.workflow(dict(self.steps["ask"], answers=n, needs=needs))
                rc, out = self.cli("validate")
                self.assertIn("answers", out)
                self.assertNotEqual(rc, 0)
        self.workflow(dict(self.steps["ask"], answers=1))
        self.expect(self.cli("validate"), 0)

    def test_only_answered_rows_unlock_later_steps(self):
        """AC2.
        Run, inline log and ready require two real answers inside Asked.
        """
        ask = dict(self.steps["ask"], levels=["S"], answers=2)
        self.g.decide()
        for answer in ("", "-", "?", "tBd", "N/A", "confirmed"):
            text = ("## Asked\n| id | question | answer |\n|---|---|---|\n| 1 | size | S |\n"
                    "| 2 | scope | %s |\n\n## Defaults\n| 3 | user | yes |\n" % answer)
            (self.g.task / "decisions.md").write_text(text, encoding="utf-8")
            for action, call in (("run", lambda: self.g.run_step("code")), ("log", lambda: self.log("code", "ok")),
                                 ("ready", self.g.ready)):
                with self.subTest(answer=answer, action=action):
                    self.workflow(ask, *([] if action == "ready" else ["code"]))
                    out = self.expect(call(), 0 if answer == "confirmed" else 12)
                    if answer != "confirmed":
                        self.assertIn("decisions.md", out)
                        self.assertIn("answer", out.lower())

    def test_without_answers_empty_table_remains_valid(self):
        """AC2.
        Existing question steps accept an empty Asked table.
        """
        self.workflow(self.steps["ask"])
        self.g.decide()
        self.expect(self.g.ready("L"), 0)

    def lint(self, cmd=None):
        return self.cli("lint", "wf", *self.g.common("S"), *(["--cmd", cmd] if cmd else []))

    def diagnostic(self, text, code=1):
        script = self.g.kit / "lint.py"
        script.write_text("print(%r)\nraise SystemExit(%d)\n" % (text, code), encoding="utf-8")
        return self.lint('%s "%s"' % (gates.PY, script))

    def test_lint_passes_existing_changed_paths_and_logs_result(self):
        """AC3.
        The shell receives relative paths as individual arguments in the workdir.
        """
        self.workflow(LINT)
        self.expect(self.cli("validate"), 0)
        self.g.put("app.py", "x = 2\n")
        self.g.put("two words.py", "y = 3\n")
        (self.g.work / "tests/test_old.py").unlink()
        cmd = gates.PY + ' -c "import sys,os; assert sorted(sys.argv[1:]) == [\'app.py\', \'two words.py\']; assert os.path.isfile(\'app.py\')" {files}'
        self.expect(self.lint(cmd), 0)
        row = kit.read_log(self.g.task)[-1]
        self.assertEqual((row.get("check"), row["status"]), ("lint", "ok"))

    def test_lint_distinguishes_changed_lines_from_old_problems(self):
        """AC3.
        Four formats block changed lines, count older issues and respect successful commands.
        """
        self.workflow(LINT)
        self.g.put("app.py", "x = 1\ny = 2\n")
        self.g.put("tests/test_old.py", "def test_old():\n    assert x == 2\n")
        old = "app.py:1: previous\ntests/test_old.py:1:2: previous"
        for issue in ("app.py:2: fresh", "%s:2:3: fresh" % (self.g.work / "app.py"),
                      "tests/test_old.py(2,4): fresh", "%s\n  2:4  fresh" % (self.g.work / "app.py")):
            with self.subTest(issue=issue):
                out = self.expect(self.diagnostic(old + "\n" + issue), 12)
                self.assertIn("fresh", out)
                self.assertIn("2 older problem", out)
                self.assertEqual(kit.read_log(self.g.task)[-1].get("check"), "lint")
        self.assertIn("2 older problem", self.expect(self.diagnostic(old), 0))
        self.expect(self.diagnostic("app.py:2: fresh", 0), 0)

    def test_lint_reports_command_failures(self):
        """AC3.
        Unreadable failure output, missing executables and timeouts fail closed.
        """
        self.workflow(LINT)
        self.g.put("app.py", "x = 2\n")
        with self.subTest(error="unreadable"):
            self.assertRegex(self.expect(self.diagnostic("oops"), 12).lower(), "pars|read|recogn|no .*problem|output")
        with self.subTest(error="missing"):
            self.assertRegex(self.expect(self.lint("no-such-linter-xyz"), 12).lower(), "start|found|run|missing|recogn|launch")
        with self.subTest(error="timeout"):
            run = kit.run_shell
            with patch.object(kit, "run_shell", lambda cmd, workdir, log, timeout, env=None: run(cmd, workdir, log, 0.2, env)):
                self.assertRegex(self.expect(self.lint(gates.PY + ' -c "import time; time.sleep(2)"'), 12).lower(), "time.*out")

    def test_configured_missing_linters_are_named(self):
        """AC4.
        Each supported root configuration requires its own executable.
        """
        self.workflow(LINT)
        self.g.put("app.py", "x = 2\n")
        self.g.put("web.js", "f()\n")
        empty = self.g.kit / "empty"
        empty.mkdir()
        git, run = shutil.which("git"), subprocess.run

        def with_git(args, *a, **kw):
            if isinstance(args, list) and args[0] == "git":
                args = [git] + args[1:]
            return run(args, *a, **kw)

        configs = {"ruff": {"ruff.toml": "", ".ruff.toml": "", "pyproject.toml": "[tool.ruff.lint]"},
                   "flake8": {".flake8": "", "setup.cfg": "[flake8]", "tox.ini": "[flake8]"},
                   "eslint": {"eslint.config.mjs": "", ".eslintrc": "", ".eslintrc.json": "{}"}}
        for tool, files in configs.items():
            for name, text in files.items():
                with self.subTest(config=name), patch.dict(os.environ, PATH=str(empty)), patch.object(subprocess, "run", with_git):
                    self.g.put(name, text)
                    try:
                        self.assertIn(tool, self.expect(self.lint(), 12).lower())
                    finally:
                        (self.g.work / name).unlink()

    def test_auto_lint_selects_only_changed_supported_extensions(self):
        """AC4.
        Each tool receives only changed sources in its language.
        """
        self.workflow(LINT)
        web = ["view." + ext for ext in "js jsx ts tsx mjs cjs vue".split()]
        for name in web + ["new.py", "notes.txt"]:
            self.g.put(name, "x\n")
        for config, tool in (("ruff.toml", "ruff"), (".flake8", "flake8"), ("eslint.config.js", "eslint")):
            with self.subTest(tool=tool):
                self.g.put(config, "")
                try:
                    # Keep discovery and file selection real, substitute only the executable and shell.
                    def clean(cmd, workdir, log, timeout, env=None):
                        with open(log, "wb"):
                            pass
                        return 0

                    with patch.object(shutil, "which", return_value=tool), patch.object(kit, "run_shell", side_effect=clean) as shell:
                        self.expect(self.lint(), 0)
                    cmd = " ".join(call.args[0] for call in shell.call_args_list)
                    self.assertIn(tool, cmd)
                    for path in web + ["new.py", "notes.txt", "app.py", "test_old.py"]:
                        self.assertEqual(path in shlex.split(cmd),
                                         path in (web if tool == "eslint" else ["new.py"]), cmd)
                finally:
                    (self.g.work / config).unlink()

    def finish(self, expected):
        self.expect(self.g.check("green", "print('Ran 3 tests')"), 0)
        self.expect(self.g.run_step("review"), 0)
        return self.expect(self.g.ready(), expected)

    def test_no_linter_is_recorded_as_a_nonblocking_note(self):
        """AC4.
        No configuration prompts the lead to ask and still permits green and review.
        """
        self.workflow(LINT, "green", "review")
        self.g.put("app.py", "x = 2\n")
        out = self.expect(self.lint(), 0)
        self.assertIn("NO LINT", out)
        self.assertIn("ask", out.lower())
        self.assertIn("add", out.lower())
        self.assertEqual(kit.read_log(self.g.task)[-1].get("check"), "lint")
        self.assertIn("NO LINT", self.finish(0).partition("Notes")[2])

    def test_missing_failed_or_stale_lint_prevents_execution(self):
        """AC5.
        Green and review cannot launch before lint passes on this tree.
        """
        self.g.put("app.py", "x = 2\n")
        for state in ("missing", "failed", "stale"):
            self.workflow(LINT)
            if state == "failed":
                self.expect(self.diagnostic("app.py:1: broken"), 12)
            if state == "stale":
                self.expect(self.diagnostic("clean", 0), 0)
                self.expect(self.g.ready(), 0)
                self.g.put("app.py", "x = 3\n")
            with self.subTest(state=state, step="ready"):
                self.expect(self.g.ready(), 12)
            self.workflow(LINT, "green", "review")
            with self.subTest(state=state, step="green"):
                self.expect(self.g.check("green", "open('ran', 'w').close()"), 12)
                self.assertFalse((self.g.work / "ran").exists())
            with self.subTest(state=state, step="review"):
                self.expect(self.g.run_step("review"), 12)
                self.assertFalse((self.g.task / "c.md").exists())
        self.expect(self.diagnostic("clean", 0), 0)
        self.finish(0)

    def test_reasoned_skip_requires_person_only_at_ready(self):
        """AC5.
        A recorded skip unlocks commands but sends the merge decision to a person.
        """
        self.workflow(LINT, "green", "review")
        self.g.put("app.py", "x = 2\n")
        self.expect(self.log("lint", "skip"), 0)
        self.finish(11)

    def test_lint_outside_selected_level_does_not_block(self):
        """AC5.
        A large-only lint step does not restrict a small run.
        """
        self.workflow(dict(LINT, levels=["L"]), "green", "review")
        self.finish(0)

    def test_missing_reasons_name_each_new_test_even_without_linter(self):
        """AC6.
        Empty labels and unrelated strings cannot justify new functions or methods.
        """
        path = "tests/test_new.py"
        self.g.put(path, 'def testPlain():\n    """Bug:   """\n    assert True\n\n'
                         'class TestMore:\n    def test_method(self):\n        print("AC3")\n')
        for action in ("ready", "lint"):
            with self.subTest(action=action):
                self.workflow(LINT if action == "lint" else "ask", test_reasons=True)
                out = self.expect(self.lint() if action == "lint" else self.g.ready(), 12)
                for name in ("testPlain", "test_method"):
                    self.assertIn("%s: %s" % (path, name), out)

    def test_reasons_exemptions_and_existing_tests(self):
        """AC6.
        Accept documented additions, nested helpers, fixtures, edits, renames and moves.
        """
        self.workflow(LINT, test_reasons=True)
        self.g.put("tests/test_new.py", '''import pytest
def test_doc():
    """ac3"""
    assert 1

# Actor: staff
def test_actor():
    assert 2

class TestGroup:
    def test_bug(self):
        # bUg: rounding
        assert 3

    def test_mutant(self):
        """MUTANT: reversed"""
        assert 4

@pytest.fixture
def test_data():
    return 42

def helper():
    def test_nested():
        pass
''')
        for variant in ("edited", "renamed", "moved"):
            with self.subTest(variant=variant):
                old = "tests/test_old.py"
                if variant == "edited":
                    self.g.put(old, "def test_old():\n    assert x == 5\n")
                elif variant == "renamed":
                    self.g.put(old, "def test_renamed():\n    assert x == 1\n")
                else:
                    (self.g.work / old).unlink()
                    self.g.put("tests/test_moved.py", "def test_elsewhere():\n    assert x == 1\n")
                self.expect(self.lint(), 0)
                self.expect(self.g.ready(), 0)

    def test_unparseable_test_needs_a_person(self):
        """AC6.
        With no other gates, a syntax error requires human inspection.
        """
        self.workflow("ask", test_reasons=True)
        self.g.put("tests/test_new.py", "def test_broken(:\n")
        self.expect(self.g.ready(), 11)

    def test_lint_refuses_what_it_cannot_check(self):
        """AC3. Mutant: without these two checks it goes on, or stops with a Python error."""
        self.workflow("green")
        self.assertIn("lint step", self.expect(self.lint(), 2))
        self.workflow(LINT)
        with tempfile.TemporaryDirectory() as d:
            self.g.work = Path(d)
            self.assertIn("git repo", self.expect(self.lint(), 2))

    def test_lint_first_puts_back_a_file_an_interrupted_mutation_changed(self):
        """Mutant: without the repair, lint judges the deliberate fault instead of the code."""
        self.workflow(LINT)
        path = self.g.work / "app.py"
        kit.save_original(kit.git_root(self.g.work), "app.py", b"x = 99\n")
        path.write_bytes(b"x = 99\n")
        self.expect(self.lint(), 0)
        self.assertEqual(path.read_text(encoding="utf-8"), "x = 1\n")

    def test_tests_inside_if_and_try_need_a_reason_too(self):
        """Mutant: without the walk into these blocks, such tests are never looked at."""
        self.workflow(LINT, test_reasons=True)
        self.g.put("tests/test_new.py", "if True:\n    def test_in_if():\n        assert 1\n"
                                        "try:\n    import x\nexcept ImportError:\n    def test_in_except():\n        assert 2\n")
        out = self.expect(self.lint(), 12)
        self.assertIn("test_in_if", out)
        self.assertIn("test_in_except", out)

    def test_a_row_without_an_answer_cell_is_not_an_answer(self):
        """AC2. The question itself, in a row that is one cell short, must not count."""
        self.workflow(dict(self.steps["ask"], levels=["S"], answers=1))
        self.g.decide()
        (self.g.task / "decisions.md").write_text("## Asked\n| q | answer |\n|---|---|\n| Which size? |\n\n## Defaults\n- none\n", encoding="utf-8")
        self.expect(self.g.ready(), 12)


if __name__ == "__main__":
    unittest.main()
