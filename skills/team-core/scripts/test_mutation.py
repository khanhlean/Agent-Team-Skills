"""Tests for mutation testing, the Actors section, actor tests and the test_breaker step."""
import ast
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import kit  # noqa: E402
import mutation  # noqa: E402
from test_gates import DECISIONS, PY, Gates  # noqa: E402
from test_kit import role_md, run_cli  # noqa: E402

APP = '''def can_pay(user, amount, limit):
    if not user.is_manager:
        raise PermissionError("no")
    check(user)
    return amount <= limit and amount > 0
'''


def texts(source, lines=None):
    lines = lines or range(1, len(source.splitlines()) + 1)
    return {m["new"] for m in mutation.python_mutants(source, set(lines))}


class PythonMutants(unittest.TestCase):
    def test_each_kind(self):
        got = {(m["kind"], m["line"]) for m in mutation.python_mutants(APP, set(range(1, 6)))}
        for want in (("not", 2), ("raise", 3), ("call", 4), ("compare", 5), ("bool", 5)):
            self.assertIn(want, got)

    def test_every_mutant_is_valid_python_and_differs(self):
        src = APP + "x = [1, True]\ny = a + b * c - d / 2\nz = a in b or a is None\nassert_ = not (a or b) and c\n"
        found = mutation.python_mutants(src, set(range(1, 12)))
        self.assertGreater(len(found), 12)
        for m in found:
            self.assertNotEqual(m["source"], src)
            ast.parse(m["source"])

    def test_only_changed_lines(self):
        self.assertEqual({m["line"] for m in mutation.python_mutants(APP, {5})}, {5})

    def test_accents_and_windows_line_ends_survive(self):
        src = 'tên = "đơn"; ok = a == b\r\nx = 1\r\n'
        m = next(m for m in mutation.python_mutants(src, {1}) if m["kind"] == "compare")
        self.assertEqual(m["source"], 'tên = "đơn"; ok = (a != b)\r\nx = 1\r\n')

    def test_docstrings_fstrings_and_broken_files(self):
        self.assertEqual(texts('"""doc"""\nx = f"{a == b}"\n'), set())
        self.assertEqual(mutation.python_mutants("def (:\n", {1}), [])

    def test_only_statement_of_a_block_stays_valid(self):
        for m in mutation.python_mutants("def f():\n    raise ValueError(\n        'x')\n", {2}):
            ast.parse(m["source"])

    def test_pick_takes_the_riskiest_first_and_spreads_over_files(self):
        items = [{"kind": k, "path": p, "line": i} for i, (k, p) in enumerate(
            [("number", "a.py"), ("raise", "a.py"), ("raise", "a.py"), ("raise", "b.py"), ("compare", "b.py")])]
        got = [(m["kind"], m["path"]) for m in mutation.pick(items, 3)]
        self.assertEqual(sorted(got[:2]), [("raise", "a.py"), ("raise", "b.py")])
        self.assertEqual(got[2], ("raise", "a.py"))


class Rules(unittest.TestCase):
    def odoo(self, path, text):
        rules = kit.load()["stacks"]["odoo"]["mutations"]
        return [m["new"] for m in mutation.rule_mutants(path, text, set(range(1, 99)), rules)]

    def test_odoo_access_rights_and_rules(self):
        row = "access_x,x,model_x,base.group_user,1,0,0,0\n"
        got = self.odoo("m/security/ir.model.access.csv", "id,name,model_id:id,group_id:id,perm_read,perm_write,perm_create,perm_unlink\n" + row)
        self.assertEqual(got, ["access_x,x,model_x,base.group_user,1,1,1,1"])
        got = self.odoo("m/security/rules.xml", "<field name=\"domain_force\">[('company_id','in',company_ids)]</field>\n")
        self.assertEqual(got, ["<field name=\"domain_force\">[(1,'=',1)]</field>"])

    def test_odoo_20_access_file(self):
        head = "id,name,model_id,group_id/id,operation,domain\n"
        got = self.odoo("m/security/ir.access.csv", head + "a_x,X,x.model,base.group_user,r,\n")
        self.assertEqual(got, ["a_x,X,x.model,base.group_user,crud,"])
        got = self.odoo("m/security/ir.access.csv", head + "a_x,X,x.model,base.group_user,crud,\"[('company_id', 'in', company_ids)]\"\n")
        self.assertEqual(got, ["a_x,X,x.model,base.group_user,crud,"])

    def test_domains_over_several_lines(self):
        rules = kit.load()["stacks"]["odoo"]["mutations"]
        csv = "id,name\na_x,X,x.model,base.group_user,crud,\"[\n    '|',\n    ('user_id', '=', user.id)]\"\nb,B,y,g,r\n"
        got = mutation.rule_mutants("m/security/ir.access.csv", csv, {4}, rules)  # only the last line of the domain changed
        self.assertEqual([m["source"] for m in got], ["id,name\na_x,X,x.model,base.group_user,crud,\nb,B,y,g,r\n"])
        self.assertEqual([m["new"] for m in mutation.rule_mutants("m/security/ir.access.csv", csv, {5}, rules)], ["b,B,y,g,crud"])
        xml = "<record>\n<field name=\"domain_force\">[\n  ('a', '=', 1)]</field>\n</record>\n"
        got = mutation.rule_mutants("m/security/r.xml", xml, {3}, rules)
        self.assertEqual([m["source"] for m in got], ["<record>\n<field name=\"domain_force\">[(1,'=',1)]</field>\n</record>\n"])

    def test_odoo_20_access_file_calls_the_security_review(self):
        cfg = kit.load()
        for role in ("security_reviewer", "test_breaker"):
            self.assertIn("*ir.access.csv", cfg["stacks"]["odoo"]["when"][role]["paths"])
        rx = cfg["stacks"]["odoo"]["floor"]["diff_regex"]
        row = "+a_x,X,x.model,base.group_user,%s\n"
        self.assertTrue(any(re.search(x, row % "cru,\"[('user_id', '=', user.id)]\"", re.M) for x in rx))
        self.assertFalse(any(re.search(x, row % "r,", re.M) for x in rx))


class Mutate(Gates):
    """Uses the fake kit of Gates, with a mutation and a break step added."""

    def setUp(self):
        super().setUp()
        wf = json.loads((self.kit / "workflows/wf.json").read_text(encoding="utf-8"))
        steps = {s["id"]: s for s in wf["steps"]}
        mut = {"id": "mutation", "lead": "mutate", "check": "mutation", "levels": ["L"]}
        self.edit("workflows/wf.json", steps=[steps[i] for i in ("ask", "tests", "red", "code", "green")] + [mut, steps["review"]])

    def leave_fault(self, text):
        """What an interrupted run leaves behind: a fault in app.py and the original in the journal."""
        kit.save_original(self.work, "app.py", text.encode())
        (self.work / "app.py").write_bytes(text.encode())

    def put_tests(self, body):
        self.put("tests/run.py", "import sys\nsys.path.insert(0, '.')\nimport app\n" + body)

    def mutate(self, *extra):
        return run_cli("--kit", str(self.kit), "mutate", "wf", *(self.common("L") + ["--cmd", PY + " tests/run.py"] + list(extra)))

    def report(self):
        return json.loads((self.task / "mutation.json").read_text(encoding="utf-8"))

    def explain(self, mid):
        return run_cli("--kit", str(self.kit), "explain", "--task-dir", str(self.task), "--mutant", mid, "--reason", "same result")

    def finish(self, app, body):
        """Everything but the mutation step, all passing."""
        self.decide()
        self.run_step("tests", "L")
        self.put_tests(body)
        self.check("red", "raise SystemExit(1)", "L")
        self.run_step("code", "L", write={"app.py": app})
        self.check("green", "print('Ran 3 tests')", "L")

    # the inherited tests build a workflow without a mutation result: not repeated here
    def test_survivors_and_restore(self):
        self.put("app.py", "x = 1\ndef allowed(role):\n    return role == 'manager'\n")
        before = (self.work / "app.py").stat().st_mtime_ns
        self.put_tests("assert app.allowed('manager')\n")
        rc, out = self.mutate()
        self.assertEqual(rc, 0, out)
        self.assertEqual([m["survived"] for m in self.report()["mutants"]], [False])
        self.put_tests("app.allowed('manager')\n")
        rc, out = self.mutate()
        self.assertEqual(rc, kit.EXIT_BLOCKED, out)
        self.assertIn("app.py:3", out)
        self.assertEqual((self.work / "app.py").stat().st_mtime_ns, before)
        self.assertIn("== 'manager'", (self.work / "app.py").read_text(encoding="utf-8"))

    def test_code_must_pass_before_mutating(self):
        self.put("app.py", "x = 1 + 1\n")
        self.put_tests("assert app.x == 3\n")
        rc, out = self.mutate()
        self.assertEqual(rc, kit.EXIT_BLOCKED)
        self.assertIn("without any change", out)

    def test_tests_are_not_mutated_and_max_is_respected(self):
        self.put("app.py", "\n".join("v%d = %d + 1" % (i, i) for i in range(9)) + "\n")
        self.put_tests("assert 1 == 1\n")
        self.mutate("--max", "4")
        rep = self.report()
        self.assertEqual(len(rep["mutants"]), 4)
        self.assertGreater(rep["possible"], 4)
        self.assertEqual({m["path"] for m in rep["mutants"]}, {"app.py"})

    def test_interrupted_run_is_repaired(self):
        self.put("app.py", "x = 2\n")
        self.leave_fault("x = 3\n")
        self.check("green", "pass")
        self.assertEqual((self.work / "app.py").read_text(encoding="utf-8"), "x = 2\n")

    def test_ready_needs_a_current_mutation_run(self):
        app = "x = 1\ndef size(a):\n    return a > 3\n"
        self.finish(app, "assert app.size(4) and not app.size(3)\n")
        self.run_step("review", "L")
        rc, out = self.ready("L")
        self.assertEqual(rc, kit.EXIT_BLOCKED)
        self.assertIn("mutation", out)
        self.mutate()
        self.assertEqual(self.ready("L")[0], 0, self.ready("L")[1])

    def test_survivor_needs_a_test_or_a_reason(self):
        self.finish("x = 1\ndef size(a):\n    return a > 3\n", "app.size(4)\n")
        self.run_step("review", "L")
        self.mutate()
        self.assertEqual(self.ready("L")[0], kit.EXIT_BLOCKED)
        self.assertEqual(self.explain("m99")[0], kit.EXIT_USAGE)
        for m in self.report()["mutants"]:
            self.assertEqual(self.explain(m["id"])[0], 0)
        rc, out = self.ready("L")
        self.assertEqual(rc, 0, out)
        self.assertIn("same result", out)
        self.mutate()  # the reason belongs to the change, not to one run
        self.assertEqual(self.ready("L")[0], 0)

    def test_explained_permission_survivor_needs_a_person(self):
        self.finish("x = 1\ndef check_access(a):\n    return a > 3\n", "app.check_access(4)\n")
        self.run_step("review", "L")
        self.mutate()
        for m in self.report()["mutants"]:
            self.assertTrue(m["sensitive"])
            self.explain(m["id"])
        self.assertEqual(self.ready("L")[0], kit.EXIT_ASK)

    def test_other_languages_go_to_a_person(self):
        self.finish("x = 1\n", "pass\n")
        self.put("web/app.js", "let a = 1\n")
        self.check("green", "print('Ran 3 tests')", "L")
        self.mutate()
        self.run_step("review", "L")
        rc, out = self.ready("L")
        self.assertEqual(rc, kit.EXIT_ASK, out)
        self.assertIn("web/app.js", out)

    # gaps found by running 'kit.py mutate' on this change
    def test_mutate_refuses_bad_arguments(self):
        self.put_tests("pass\n")
        self.assertEqual(self.mutate("--max", "0")[0], kit.EXIT_USAGE)
        with tempfile.TemporaryDirectory() as d:
            rc, out = run_cli("--kit", str(self.kit), "mutate", "wf", "--level", "L", "--workdir", d, "--task-dir", str(self.task),
                              "--base", "HEAD", "--cmd", "true")
        self.assertEqual(rc, kit.EXIT_USAGE)
        self.assertIn("needs a git repo", out)

    def test_files_changed_during_the_run_make_it_invalid(self):
        self.put("app.py", "x = 2\n")
        self.put_tests("open('extra.txt', 'a').write('x')\n")
        rc, out = self.mutate()
        self.assertEqual(rc, kit.EXIT_USAGE, out)
        self.assertIn("files changed during the run", out)

    def test_a_run_still_in_progress_is_left_alone(self):
        self.put("app.py", "x = 2\n")
        with kit.only_mutation(self.work):
            self.leave_fault("x = 3\n")
            for rc, out in (self.check("green", "pass"), self.mutate()):
                self.assertEqual(rc, kit.EXIT_USAGE)
                self.assertIn("still running", out)
        self.assertEqual((self.work / "app.py").read_text(encoding="utf-8"), "x = 3\n")

    def test_stopping_the_run_is_not_swallowed(self):
        real, calls = subprocess.Popen.wait, []

        def wait(p, timeout=None):
            calls.append(timeout)
            if len(calls) == 1:
                raise KeyboardInterrupt
            return real(p, timeout)
        subprocess.Popen.wait = wait
        try:
            with self.assertRaises(KeyboardInterrupt):
                kit.run_shell(PY + " -c pass", self.work, Path(self.tmp.name) / "log", 60)
        finally:
            subprocess.Popen.wait = real

    def test_endless_mutant_is_stopped_with_its_children(self):
        flag = Path(self.tmp.name) / "alive"
        self.put("slow.py", "import time\ntime.sleep(4)\nopen(%r, 'w').write('x')\n" % str(flag))
        self.assertEqual(kit.run_shell(PY + " slow.py", self.work, Path(self.tmp.name) / "log", 1), "timeout")
        time.sleep(4)
        self.assertFalse(flag.exists())

    def test_dead_run_is_repaired(self):
        self.put("app.py", "x = 2\n")
        code = ("import os, sys; sys.path.insert(0, %r); import kit; from pathlib import Path; w = Path(%r); lock = kit.only_mutation(w); "
                "lock.__enter__(); kit.save_original(w, 'app.py', b'x = 3\\n'); (w / 'app.py').write_bytes(b'x = 3\\n'); os._exit(1)")
        subprocess.run([sys.executable, "-c", code % (str(Path(kit.__file__).parent), str(self.work))], timeout=30)
        self.assertEqual((self.work / "app.py").read_text(encoding="utf-8"), "x = 3\n")
        self.assertEqual(self.check("green", "pass")[0], 0)
        self.assertEqual((self.work / "app.py").read_text(encoding="utf-8"), "x = 2\n")

    def test_access_file_without_a_fitting_rule_goes_to_a_person(self):
        (self.kit / "stacks").mkdir()
        (self.kit / "stacks/web.json").write_text(json.dumps({"name": "web", "detect": ["app.py"], "mutations": [
            {"paths": ["*.xml"], "regex": "allow", "replace": "deny"}]}), encoding="utf-8")
        (self.kit / "stacks/web.md").write_text("## all\nnotes\n", encoding="utf-8")
        self.put("security/rules.xml", "<rule>\n</rule>\n")
        self.put("views/a.xml", "<view/>\n")
        self.put_tests("pass\n")
        self.assertEqual(self.mutate()[0], 0)
        self.assertEqual(self.report()["not_covered"], ["security/rules.xml"])

    # Actors
    def need_actors(self):
        wf = json.loads((self.kit / "workflows/wf.json").read_text(encoding="utf-8"))
        wf["steps"][0].update(needs=["decisions.md", "spec.md"], sections={"spec.md": ["Actors"]})
        self.edit("workflows/wf.json", steps=wf["steps"])
        (self.kit / "stacks").mkdir(exist_ok=True)
        (self.kit / "stacks/web.json").write_text(json.dumps({"name": "web", "detect": ["app.py"], "actor_tests": r"as_user\("}), encoding="utf-8")
        (self.kit / "stacks/web.md").write_text("## all\nnotes\n", encoding="utf-8")

    def spec(self, text):
        self.decide()
        (self.task / "spec.md").write_text(text, encoding="utf-8")

    def test_spec_needs_actors(self):
        self.need_actors()
        self.spec("# Spec\n")
        rc, out = self.run_step("tests", "L")
        self.assertEqual(rc, kit.EXIT_BLOCKED)
        self.assertIn("Actors", out)
        self.spec("# Spec\n## Actors\n| a | b |\n")
        self.assertEqual(self.run_step("tests", "L")[0], 0)

    def test_no_test_as_a_normal_user_goes_to_a_person(self):
        self.need_actors()
        for actors, body, want in (("| pay | manager | staff |", "assert app.x == 1\n", kit.EXIT_ASK),
                                   ("| pay | manager | staff |", "# as_user('staff')\nassert app.x == 1\n", kit.EXIT_ASK),
                                   ("| pay | manager | staff |", "as_user = str\nas_user('staff')\nassert app.x == 1\n", 0),
                                   ("| pay | manager | staff |", "assert app.x == 1  # as_user('staff')\n", kit.EXIT_ASK),
                                   ("None", "assert app.x == 1\n", kit.EXIT_ASK),
                                   ("None of the staff may pay", "assert app.x == 1\n", kit.EXIT_ASK),
                                   ("None: internal helper", "assert app.x == 1\n", 0)):
            self.spec("# Spec\n## Actors\n%s\n" % actors)
            self.finish("x = 1  # same\n", body)
            self.mutate()
            self.run_step("review", "L")
            rc, out = self.ready("L")
            self.assertEqual(rc, want, out)

    # breaker
    def add_breaker(self):
        (self.kit / "roles/breaker.md").write_text(
            role_md("breaker", access="write-tests", vendors="[bad, good]", prefer="bad", extra="verdict: true\n") + "End with VERDICT: PASS\n", encoding="utf-8")
        wf = json.loads((self.kit / "workflows/wf.json").read_text(encoding="utf-8"))
        wf["steps"].insert(-1, {"id": "break", "role": "breaker", "output": "b.md", "levels": ["L"], "always_levels": ["L"],
                                "when": {"paths": ["*security/*"]}})
        self.edit("workflows/wf.json", steps=wf["steps"])

    def test_breaker_adds_tests_that_stay_locked(self):
        self.add_breaker()
        self.finish("x = 1\ny = 2\n", "assert app.y == 2\n")
        rc, out = self.run_step("break", "L", write={"tests/test_break_y.py": "assert y > 5\n"}, last="VERDICT: FAIL")
        self.assertEqual(rc, kit.EXIT_BLOCKED, out)
        self.assertIn("tests/test_break_y.py", kit.read_lock(self.task))
        rc, out = self.run_step("code", "L", write={"tests/test_break_y.py": "assert True\n"})
        self.assertEqual(rc, kit.EXIT_BLOCKED, out)
        self.assertIn("test_break_y", out)

    def alone(self, **act):
        ctx = Path(self.tmp.name) / "ctx.md"
        ctx.write_text("x", encoding="utf-8")
        os.environ["GATE_ACT"] = json.dumps(act)
        return run_cli("--kit", str(self.kit), "run", "--role", "breaker", "--effort", "medium", "--workdir", str(self.work),
                       "--task-dir", str(self.task), "--context", str(ctx))

    def test_breaker_outside_a_workflow(self):
        """It is held to the same access, but leaves the lock of the workflow alone."""
        self.add_breaker()
        rc, out = self.alone(write={"tests/test_break_y.py": "assert 1\n"})
        self.assertEqual((rc, kit.read_lock(self.task)), (0, {}), out)
        rc, out = self.alone(write={"tests/test_old.py": "assert 1\n"})
        self.assertEqual(rc, kit.EXIT_BLOCKED, out)
        self.assertIn("test_old", out)

    def test_breaker_must_not_change_existing_tests(self):
        self.add_breaker()
        self.finish("x = 1\ny = 2\n", "assert app.y == 2\n")
        rc, out = self.run_step("break", "L", write={"tests/test_old.py": "pass\n"})
        self.assertEqual(rc, kit.EXIT_BLOCKED, out)

    def test_passing_breaker_keeps_red_and_lock_valid(self):
        self.add_breaker()
        self.finish("x = 1\ny = 2\n", "assert app.y == 2\nassert app.x == 1\n")
        self.mutate()
        self.assertEqual(self.run_step("break", "L")[0], 0)
        self.run_step("review", "L")
        rc, out = self.ready("L")
        self.assertEqual(rc, 0, out)


    # found by the role test_breaker
    def test_actors_section_with_subheading_is_accepted(self):
        """AC1: a filled '## Actors' section structured with '###' subheadings must not be blocked as missing."""
        self.need_actors()
        self.spec("# Spec\n\n## Actors\n\n### Internal\n| Action | Allowed | Refused |\n| --- | --- | --- |\n| Pay | Manager | Staff |\n")
        rc, out = self.run_step("tests", "L")
        self.assertEqual(rc, 0, "filled '## Actors' with '###' subheading was wrongly blocked:\n" + out)

    def test_breaker_appending_to_existing_test_file_must_be_blocked(self):
        """AC7: test_breaker may add test files, not change existing ones, and the tests stay locked."""
        self.add_breaker()
        self.finish("x = 1\ny = 2\n", "assert app.y == 2\n")
        old_text = (self.work / "tests/test_old.py").read_text(encoding="utf-8")
        rc, out = self.run_step("break", "L", write={"tests/test_old.py": old_text + "\ndef test_injected():\n    assert True\n"})
        self.assertEqual(rc, kit.EXIT_BLOCKED, "test_breaker modified existing tests/test_old.py but was not blocked:\n" + out)

    def test_concurrent_mutate_does_not_corrupt_source_file(self):
        """AC3: two 'kit.py mutate' runs started at the same time must still leave app.py restored."""
        original = "x = 1\ndef ok(a):\n    return a > 0\n"
        self.put("app.py", original)
        # Slow enough (~0.6s) that process 2 finishes its baseline pass while process 1 has a mutant on disk.
        self.put_tests("import time\ntime.sleep(0.6)\nassert app.ok(1)\n")
        cmd = [sys.executable, str(Path(kit.__file__).resolve()), "--kit", str(self.kit), "mutate", "wf",
               *self.common("L"), "--cmd", '"%s" tests/run.py' % sys.executable]
        env = dict(os.environ)
        p1 = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env)
        time.sleep(0.35)
        p2 = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env)
        out1, _ = p1.communicate(timeout=30)
        out2, _ = p2.communicate(timeout=30)
        after = (self.work / "app.py").read_text(encoding="utf-8")
        self.assertEqual(after, original, "app.py was corrupted!\np1(%s):\n%s\np2(%s):\n%s" % (p1.returncode, out1, p2.returncode, out2))

    def test_unchanged_code_must_pass_even_with_zero_mutants(self):
        """AC3: 'The unchanged code must pass first' must block when tests fail, even if 0 mutants are generated."""
        self.put("app.py", "x = 1\nMSG = 'changed'\n")
        self.put_tests("assert app.MSG == 'original'\n")
        rc, out = self.mutate()
        self.assertEqual(rc, kit.EXIT_BLOCKED, "mutate passed with failing tests when 0 mutants were found:\n" + out)

    def test_explained_survivor_in_payment_file_goes_to_person(self):
        """AC5: explained survivor in permission or money code (e.g. payment.py) must go to a person (EXIT_ASK)."""
        self.decide()
        self.run_step("tests", "L")
        self.put("tests/run.py", "import sys\nsys.path.insert(0, '.')\nimport payment\npayment.ok(5)\n")
        self.check("red", "raise SystemExit(1)", "L")
        self.run_step("code", "L", write={"payment.py": "def ok(x):\n    return x > 3\n"})
        self.check("green", "print('Ran 1 test')", "L")
        self.mutate()
        for m in self.report()["mutants"]:
            if m["survived"]:
                self.explain(m["id"])
        self.run_step("review", "L")
        rc, out = self.ready("L")
        self.assertEqual(rc, kit.EXIT_ASK, "explained survivor in payment.py did not go to a person:\n" + out)

    def test_breaker_may_register_its_test(self):
        self.put("tests/__init__.py", "import a\n")
        self.add_breaker()
        self.finish("x = 1\ny = 2\n", "assert app.y == 2\n")
        rc, out = self.run_step("break", "L", write={"tests/__init__.py": "import a\nimport b\n"})
        self.assertEqual(rc, 0, out)
        rc, out = self.run_step("break", "L", write={"tests/__init__.py": "import b\n"})
        self.assertEqual(rc, kit.EXIT_BLOCKED, out)

    # found by the review
    def test_another_task_repairs_the_same_worktree(self):
        self.put("app.py", "x = 2\n")
        self.leave_fault("x = 3\n")
        self.task = self.task.parent / "other_task"
        self.check("green", "pass")
        self.assertEqual((self.work / "app.py").read_text(encoding="utf-8"), "x = 2\n")

    def test_a_log_file_of_the_project_is_not_taken(self):
        self.put("kit_log.jsonl", "{}\n")
        self.put("app.py", "x = 2\n")
        self.put_tests("pass\n")
        self.ready("L")
        self.mutate()
        self.assertEqual((self.work / "kit_log.jsonl").read_text(encoding="utf-8"), "{}\n")

    def test_edits_after_an_interrupted_run_are_kept(self):
        self.put("app.py", "x = 2\n")
        self.leave_fault("x = 3\n")
        self.put("app.py", "x = 4\n")
        rc, out = self.check("green", "pass")
        self.assertEqual(rc, kit.EXIT_USAGE)
        self.assertIn("app.py", out)
        self.assertEqual((self.work / "app.py").read_text(encoding="utf-8"), "x = 4\n")

    @unittest.skipUnless(os.name == "posix", "making a link needs extra rights on Windows")
    def test_links_are_not_followed(self):
        target = Path(self.tmp.name) / "outside.py"
        target.write_text("y = 1 + 1\n", encoding="utf-8")
        os.symlink(target, self.work / "link.py")
        self.put_tests("import os\nassert open(%r).read() == 'y = 1 + 1\\n'\n" % str(target))
        self.mutate()
        rep = self.report()
        self.assertEqual((rep["mutants"], rep["not_covered"]), ([], ["link.py"]))

    @unittest.skipUnless(os.name == "posix", "making a link needs extra rights on Windows")
    def test_file_replaced_by_a_link_during_the_run(self):
        target = Path(self.tmp.name) / "outside.py"
        target.write_text("x = 1 + 1\n", encoding="utf-8")
        self.put("app.py", "x = 1 + 1\n")
        self.put_tests("import os\nassert open(%r).read() == 'x = 1 + 1\\n'\nif not os.path.islink('app.py'):\n"
                       "    os.remove('app.py')\n    os.symlink(%r, 'app.py')\n" % (str(target), str(target)))
        rc, out = self.mutate()
        self.assertEqual(rc, kit.EXIT_USAGE, out)
        self.assertEqual(target.read_text(encoding="utf-8"), "x = 1 + 1\n")
        self.assertFalse(kit.journal_path(self.work).exists())

    def test_breaker_must_not_add_code_or_empty_init(self):
        self.add_breaker()
        self.finish("x = 1\ny = 2\n", "assert app.y == 2\n")
        rc, out = self.run_step("break", "L", write={"helper.py": "z = 2\n"})
        self.assertEqual(rc, kit.EXIT_BLOCKED, out)
        self.assertIn("helper.py", out)
        init = self.work / "tests/__init__.py"
        for new in ("", "import b\n"):
            self.put("tests/__init__.py", "import a\n")
            subprocess.run(["git", "-C", str(self.work), "add", "tests/__init__.py"], check=True)
            subprocess.run(["git", "-C", str(self.work), "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "init", "--allow-empty"], check=True)
            rc, out = self.alone(write={"tests/__init__.py": new})
            self.assertEqual((rc, "__init__.py" in out), (kit.EXIT_BLOCKED, True), out)
            self.assertTrue(init.exists())

    def test_breaker_must_not_change_new_code_or_run_code_in_init(self):
        self.put("tests/__init__.py", "")
        self.add_breaker()
        self.finish("x = 1\ny = 2\n", "assert app.y == 2\n")
        self.put("fresh.py", "z = 1\n")
        rc, out = self.run_step("break", "L", write={"fresh.py": "z = 2\n"})
        self.assertEqual(rc, kit.EXIT_BLOCKED, out)
        self.assertIn("fresh.py", out)
        rc, out = self.run_step("break", "L", write={"tests/__init__.py": "import app\napp.y = 2\n"})
        self.assertEqual(rc, kit.EXIT_BLOCKED, out)

    def test_rule_of_a_stack_can_be_sensitive(self):
        rules = kit.load()["stacks"]["odoo"]["mutations"]
        xml = "<field name=\"domain_force\">[('user_id', '=', user.id)]</field>\n"
        self.assertEqual([m["sensitive"] for m in mutation.rule_mutants("m/security/r.xml", xml, {1}, rules)], [True])
        self.finish("x = 1\n", "pass\n")
        (self.kit / "stacks").mkdir()
        (self.kit / "stacks/web.json").write_text(json.dumps({"name": "web", "detect": ["app.py"], "mutations": [
            {"paths": ["*.xml"], "regex": "mine", "replace": "all", "sensitive": True}]}), encoding="utf-8")
        (self.kit / "stacks/web.md").write_text("## all\nnotes\n", encoding="utf-8")
        self.put("a.xml", "<x>mine</x>\n")
        self.check("green", "print('Ran 3 tests')", "L")
        self.mutate()
        self.explain("m1")
        self.run_step("review", "L")
        self.assertEqual(self.ready("L")[0], kit.EXIT_ASK)

    def test_unknown_source_types_go_to_a_person(self):
        for name in ("a.kts", "b.scala", "c.lua", "d.dart", "e.nim", "Dockerfile", "notes.md", "data.json", "LICENSE", ".gitignore"):
            self.put(name, "x\n")
        self.put_tests("pass\n")
        self.mutate()
        self.assertEqual(self.report()["not_covered"], ["Dockerfile", "a.kts", "b.scala", "c.lua", "d.dart", "e.nim"])

    def test_timeouts_are_reported(self):
        self.finish("x = 1\ndef size(a):\n    return a > 3\n", "assert app.size(4) and not app.size(3)\n")
        self.run_step("review", "L")
        real = kit.run_shell
        kit.run_shell = lambda cmd, workdir, log, timeout, env=None: (
            "timeout" if "a > 3" not in (self.work / "app.py").read_text(encoding="utf-8") else real(cmd, workdir, log, timeout, env))
        try:
            self.assertIn("TIMEOUT", self.mutate()[1])
        finally:
            kit.run_shell = real
        rc, out = self.ready("L")
        self.assertEqual(rc, kit.EXIT_ASK, out)
        self.assertIn("timeout", out)

    def test_subheadings_alone_are_not_an_answer(self):
        self.need_actors()
        self.spec("# Spec\n## Actors\n### Internal\n### Portal\n## Next\ntext\n")
        self.assertEqual(self.run_step("tests", "L")[0], kit.EXIT_BLOCKED)

    def test_python_with_bom_or_broken_syntax(self):
        self.put("app.py", "\ufeffx = 1\ndef ok(a):\n    return a > 0\n")
        self.put("new.py", "def f(:\n")
        self.put_tests("assert app.ok(1) and not app.ok(0)\n")
        self.mutate()
        rep = self.report()
        self.assertTrue(rep["mutants"])
        self.assertEqual(rep["not_covered"], ["new.py"])
        self.assertTrue((self.work / "app.py").read_text(encoding="utf-8").startswith("\ufeffx = 1"))


for _name in [n for n in dir(Gates) if n.startswith("test_") and n not in Mutate.__dict__]:
    setattr(Mutate, _name, None)  # run the Gates tests once, in test_gates.py

del Gates  # or the loader would run them here a second time


class Shipped(unittest.TestCase):
    def test_validate_rejects_broken_mutation_config(self):
        cfg = kit.load()
        next(s for s in cfg["workflows"]["code"]["steps"] if s["id"] == "grill")["sections"] = {"other.md": ["X"]}
        cfg["stacks"]["odoo"]["mutations"] = [{"paths": ["*.xml"]}, {"paths": ["*.xml"], "regex": "(", "replace": ""}]
        errs = "\n".join(kit.validate(cfg))
        for needle in ("sections must map", "each mutation needs", "mutations: invalid"):
            self.assertIn(needle, errs)

    def test_odoo_actor_tests(self):
        rx = kit.load()["stacks"]["odoo"]["actor_tests"]
        for line, want in (("self.order.with_user(self.staff).action_confirm()", True), ("self.authenticate('staff', 'staff')", True),
                           ("@users('staff')", True), ("self.authenticate('admin', 'admin')", False),
                           ("order.with_user(1)", False), ("order.with_user(", False), ("order.with_user(self.admin_user)", False), ("Form(rec.with_user(self.staff))", True),
                           ("order.with_user(self.env.ref('base.user_admin'))", False), ("order.with_user(SUPERUSER_ID)", False),
                           ("self.order.action_confirm()", False), ("order.with_user(self.administrator_assistant)", True)):
            self.assertEqual(bool(re.search(rx, line)), want, line)

    def test_sensitive_words(self):
        for text in ("raise AccessError('x')", "if user.has_group('sale.manager'):", "amount_total = 1", "checkPermission(x)", "company_id"):
            self.assertTrue(mutation.is_sensitive(text), text)
        for text in ("n = hit.group(1)", "author = 1", "size = 2", "bright = 3"):
            self.assertFalse(mutation.is_sensitive(text), text)

    def test_code_workflow(self):
        cfg = kit.load()
        steps = {s["id"]: s for s in cfg["workflows"]["code"]["steps"]}
        order = list(steps)
        self.assertLess(order.index("green"), order.index("mutation"))
        self.assertLess(order.index("mutation"), order.index("break"))
        self.assertLess(order.index("break"), order.index("review"))
        self.assertEqual(steps["mutation"]["levels"], ["M", "L", "XL"])
        self.assertEqual((steps["break"]["levels"], steps["break"]["always_levels"]), (["M", "L", "XL"], ["L", "XL"]))
        self.assertEqual((steps["architecture"]["levels"], steps["architecture"]["always_levels"]), (["L", "XL"], ["XL"]))
        self.assertEqual(steps["approve"]["sections"], {"spec.md": ["Actors"]})

    def test_roles(self):
        roles = kit.load()["roles"]
        self.assertEqual(roles["debugger"]["prefer"], "codex")
        self.assertEqual(set(roles["test_breaker"]["must_differ_from"]), {"coder", "test_writer"})
        self.assertEqual((roles["test_breaker"]["prefer"], roles["test_breaker"]["access"]), ("agy", "write-tests"))

    def test_writer_instructions(self):
        body = kit.load()["roles"]["test_writer"]["body"]
        for needle in ("Actors table", "refused actor is refused", "run as the actor", "at most two of these", "Property-based", "Differential",
                       "Metamorphic", "Never add a dependency"):
            self.assertIn(needle, body)

    def test_small_sizes_cost_no_extra_call(self):
        wf = kit.load()["workflows"]["code"]
        for level in ("XS", "S"):
            sure = [s["id"] for s in wf["steps"] if "role" in s and level in s.get("levels", [level]) and not s.get("when")]
            self.assertEqual(sure, ["code", "review"])


if __name__ == "__main__":
    unittest.main()
