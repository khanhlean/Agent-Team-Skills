"""Worker continuity through the public kit commands, with local scripted vendors."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from test_kit import kit, make_kit, role_md, run_cli


FAKE = r"""
import json, re, sys
from pathlib import Path

root = Path(__file__).parent
vendor, field, mode, *args = sys.argv[1:]
pointer = args[-1]
match = re.search(r'from (.+) and follow', pointer)
prompt = Path(match[1]).read_text() if match else pointer
log = root / 'calls'
n = len(log.read_text().splitlines()) if log.exists() else 0
plan = json.loads((root / 'plan').read_text())
action = plan[n] if n < len(plan) else {}
session = args[0] if mode == 'resume' else 'worker-%s' % n
with log.open('a') as stream:
    print(json.dumps(dict(argv=sys.argv[1:], prompt=prompt,
                          files={p.name:p.read_text() for p in Path.cwd().glob('*.py')})), file=stream)
if action.get('edit'):
    Path(action['edit']).write_text('partial = 1\n')
if action.get('fail'):
    sys.exit(3)
out = Path(re.search('Output file: (.+)', prompt)[1].strip())
out.write_text('VERDICT: ' + action.get('verdict', 'PASS'))
if not action.get('omit'):
    print(json.dumps({field:session}))
print(json.dumps(action.get('usage', {})))
"""

FIELDS = {"claude": "session_id", "codex": "thread_id", "agy": "conversation_id"}


class RealConfig(unittest.TestCase):
    def test_shipped_session_adapters(self):
        """AC1: each CLI supplies its own session key, resume argv and cumulative metrics."""
        for name, field in FIELDS.items():
            with self.subTest(name=name):
                session = kit.load()["vendors"][name].get("session", {})
                self.assertEqual(session.get("field"), field)
                self.assertEqual(session.get("running"), ["usd" if name == "claude" else "tokens"])
                for token in ("{session}", "{prompt}"):
                    self.assertIn(token, " ".join(session["resume"]))

    def test_only_four_steps_opt_in(self):
        """AC2: only code has a two-round limit and the three checking steps exclude XL."""
        steps = kit.load()["workflows"]["code"]["steps"]
        self.assertEqual({s["id"]: s["resume"] for s in steps if "resume" in s},
                         {"code": {"max": 2}, "review": {"new_levels": ["XL"]},
                          "security": {"new_levels": ["XL"]}, "break": {"new_levels": ["XL"]}})

    def test_validate_rejects_incomplete_sessions(self):
        """AC1: validation catches a missing field or either required argv placeholder."""
        for missing in ("field", "{session}", "{prompt}"):
            with self.subTest(missing=missing):
                cfg = kit.load()
                session = {"field": "thread_id", "resume": ["{bin}", "{session}", "{prompt}"]}
                if missing == "field":
                    del session[missing]
                else:
                    session["resume"].remove(missing)
                cfg["vendors"]["codex"]["session"] = session
                self.assertTrue(any("session" in e and "codex" in e for e in kit.validate(cfg)))


class Resume(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = root = Path(tmp.name).resolve()  # Windows: the engine prints the long form of RUNNER~1
        self.kit, self.work, self.task = root / "kit", root / "work", root / "task"
        self.kit.mkdir()
        self.work.mkdir()
        (root / "worker.py").write_text(FAKE)
        self.plan()
        roles = {"writer": role_md("writer", access="write-code"),
                 "tester": role_md("tester", access="write-tests"),
                 "judge": role_md("judge", extra="must_differ_from: [writer, tester]\nverdict: true\n")
                 + "End with VERDICT: PASS\n"}
        steps = [{"id": "code", "role": "writer", "output": "code.md", "resume": {"max": 2}},
                 {"id": "tests", "role": "tester", "output": "tests.md"}]
        steps.extend(dict(id=name, role="judge", output=name + ".md", fresh=True,
                          resume={"new_levels": ["XL"]}) for name in ("review", "security", "break"))
        make_kit(self.kit, roles, steps)
        path = self.kit / "workflows" / "wf.json"
        wf = json.loads(path.read_text())
        for level in ("XS", "M", "XL"):
            wf["levels"][level] = level
            wf["effort"][level] = "high"
        path.write_text(json.dumps(wf))
        self.configure()

    def configure(self, field="thread_id", running="tokens", enabled=True):
        path = self.kit / "vendors.json"
        vendors = json.loads(path.read_text())
        for name, v in vendors.items():
            prefix = ["{bin}", str(self.root / "worker.py"), name, field, "{access}"]
            v.update(cmd=prefix + ["new", "{prompt}"], delegate={"driverKind": "drv", "model": "{model}", "options": {}},
                     effort={e: {"model": "local"} for e in kit.EFFORTS},
                     transcripts={"format": "codex", "paths": [str(self.root / (name + ".jsonl"))]},
                     usage_fields={k: [k] for k in ("new", "cached", "out")},
                     price_per_mtok={"new": 10, "cached": 1, "out": 100}, cost_json_field="cost")
            if enabled:
                v["session"] = dict(field=field, running=[running],
                                    resume=prefix + ["resume", "{session}", "{prompt}"])
            else:
                v.pop("session", None)
        path.write_text(json.dumps(vendors))

    def plan(self, *actions):
        (self.root / "plan").write_text(json.dumps(actions))

    def calls(self):
        return [json.loads(line) for line in (self.root / "calls").read_text().splitlines()]

    def cli(self, *args, expected=0):
        try:
            rc, out = run_cli("--kit", str(self.kit), *args, "--task-dir", str(self.task))
        except SystemExit as exc:
            self.fail("CLI rejected %s (exit %s)" % (args, exc.code))
        self.assertEqual(rc, expected, out)
        return out

    def step(self, name="code", *extra, level="L", expected=0):
        return self.cli("run", "wf", name, "--level", level, "--workdir", str(self.work), *extra, expected=expected)

    def git_init(self):
        subprocess.run(["git", "init", "-q", str(self.work)], check=True)

    def assert_new(self):
        self.assertEqual(self.calls()[-1]["argv"][2], "new")
        self.assertIn("Do it.", self.calls()[-1]["prompt"])
        self.assertIs(kit.read_log(self.task)[-1].get("resumed"), False)

    def test_json_lines_session_is_saved(self):
        """AC1: keep each configured id even when usage arrives in a later event."""
        for i, field in enumerate(FIELDS.values()):
            with self.subTest(field=field):
                self.configure(field)
                self.step("tests")
                self.assertEqual(kit.read_log(self.task)[-1].get("worker_session"), "worker-%d" % i)

    def test_coder_rotates_then_resumes_new_session(self):
        """AC2: after two continuations restart and count from zero with the replacement."""
        for _ in range(5):
            self.step()
        self.assertEqual([c["argv"][2:-1] for c in self.calls()],
                         [["new"], ["resume", "worker-0"], ["resume", "worker-0"], ["new"], ["resume", "worker-3"]])

    def test_reviewers_resume_except_at_xl(self):
        """AC3: each checking step retains its own session through L and starts fresh at XL."""
        for name in ("review", "security", "break"):
            self.step(name, level="XS")
        for level in ("XS", "S", "M", "L", "XL"):
            for i, name in enumerate(("review", "security", "break")):
                with self.subTest(level=level, step=name):
                    self.step(name, level=level)
                    if level == "XL":
                        self.assert_new()
                    else:
                        self.assertEqual(self.calls()[-1]["argv"][2:-1], ["resume", "worker-%d" % i])

    def test_no_id_starts_new(self):
        """AC4: a successful result without an id cannot be resumed."""
        self.plan({"omit": True})
        self.step()
        self.step()
        self.assert_new()

    def test_adapter_without_session_starts_new(self):
        """AC4: a legacy vendor stays fresh even if its output contains an id."""
        self.configure(enabled=False)
        self.step()
        self.step()
        self.assert_new()

    def test_no_step_opt_in_starts_new(self):
        """AC4: the test writer starts new even with a session-aware vendor."""
        self.step("tests")
        self.step("tests")
        self.assert_new()

    def test_force_new_overrides_session(self):
        """AC4: explicit --new bypasses a usable session."""
        self.step()
        self.step("code", "--new")
        self.assert_new()

    def test_changed_vendor_starts_new(self):
        """AC4: an override must never pass another vendor's session."""
        self.step()
        self.step("code", "--vendor", "bad", "--reason", "switch")
        self.assertEqual(self.calls()[-1]["argv"][0], "bad")
        self.assert_new()

    def test_reviewer_cannot_resume_after_becoming_author(self):
        """AC4: an earlier reviewer now responsible for code must be replaced."""
        self.step("review")
        self.step()
        self.step("review")
        self.assertEqual(self.calls()[-1]["argv"][0], "bad")
        self.assert_new()

    def test_failure_invalidates_older_success(self):
        """AC4: after both attempts fail the previous session is no longer eligible."""
        self.plan({}, {"fail": True}, {"fail": True})
        self.step()
        self.step(expected=kit.EXIT_FAIL)
        self.step()
        self.assert_new()

    def test_dry_run_previews_resume_without_spending_round(self):
        """AC2: preview shows the exact session and leaves history untouched."""
        self.step()
        before = kit.read_log(self.task)
        self.assertIn("resume worker-0", self.step("code", "--dry-run"))
        self.assertEqual(kit.read_log(self.task), before)
        self.assertEqual(len(self.calls()), 1)

    def test_feedback_only_prompt(self):
        """AC5: repeat only feedback, output destination and rule reminder."""
        context = self.root / "context"
        context.write_text("Original requirements")
        self.step("code", "--context", str(context))
        context.write_text("Fix rounding")
        self.step("code", "--context", str(context))
        prompt = self.calls()[-1]["prompt"]
        for part in ("## Next round", "Fix rounding", str(self.task / "code.md")):
            self.assertIn(part, prompt)
        self.assertRegex(prompt.lower(), "rule|instruction|constraint")
        self.assertNotIn("Do it.", prompt)
        self.assertNotIn("Original requirements", prompt)

    def test_failed_resume_uses_second_attempt_for_fresh_vendor(self):
        """AC6: a lost session costs one attempt and the fallback gets the whole task."""
        self.plan({}, {"fail": True})
        self.step()
        self.step()
        self.assertEqual([(e["vendor"], e["attempt"], e["status"], e.get("resumed"))
                          for e in kit.read_log(self.task)[1:]], [("good", 1, "fail", True), ("bad", 2, "ok", False)])
        self.assertEqual(self.calls()[1]["argv"][2:-1], ["resume", "worker-0"])
        self.assert_new()

    def test_partial_edits_visible_to_replacement(self):
        """AC7: both writer types pass actual files and an inspection reminder to the next vendor."""
        self.git_init()
        for step, filename in (("code", "app.py"), ("tests", "test_app.py")):
            with self.subTest(step=step):
                self.plan(*([{}] * len(kit.read_log(self.task))), {"fail": True, "edit": filename})
                self.step(step)
                call = self.calls()[-1]
                self.assertEqual(call["files"].get(filename), "partial = 1\n")
                self.assertIn("## Unfinished work", call["prompt"])
                self.assertIn(filename, call["prompt"])
                self.assertRegex(call["prompt"].lower(), "check|inspect|review")
                self.assertEqual(kit.read_log(self.task)[-2].get("left_edits"), [filename])

    def test_failed_author_is_not_independent(self):
        """AC8: the failed editor and successful replacement are both excluded from review."""
        self.git_init()
        self.plan({"fail": True, "edit": "app.py"})
        self.step()
        out = self.step("review", "--vendor", "good", "--reason", "check", expected=kit.EXIT_USAGE)
        self.assertIn("must_differ_from", out)
        self.assertEqual(len(self.calls()), 2)

    def test_running_tokens_charge_only_delta_and_accept_reset(self):
        """AC9: subtract the preceding raw token totals, price the delta and respect a counter reset."""
        totals = [dict(new=n, cached=c, out=o) for n, c, o in
                  [(1000, 500, 100), (3000, 1500, 600), (100, 50, 10)]]
        self.plan(*[dict(usage=t) for t in totals])
        for _ in totals:
            self.step()
        _, second, third = kit.read_log(self.task)
        self.assertEqual(second["tokens"], dict(new=2000, cached=1000, out=500))
        self.assertEqual(second["usd"], 0.071)
        self.assertEqual(second["totals"]["tokens"], totals[1])
        self.assertEqual(third["tokens"], totals[2])

    def test_only_cost_accumulates_for_claude(self):
        """AC9: keep per-turn tokens unchanged and subtract cost only while it increases."""
        self.configure("session_id", "usd")
        self.plan(*[dict(usage=dict(cost=c, new=n, cached=0, out=10)) for c, n in [(1, 100), (1.5, 200), (0.25, 50)]])
        for _ in range(3):
            self.step()
        _, second, third = kit.read_log(self.task)
        self.assertEqual((second["cost_usd"], second["usd"], second["tokens"]["new"]), (0.5, 0.5, 200))
        self.assertEqual(second["totals"]["usd"], 1.5)
        self.assertEqual((third["cost_usd"], third["usd"]), (0.25, 0.25))

    def delegate(self, name="code", kind="DELEGATE"):
        out = self.step(name, "--delegate", expected=13)
        lines = [line for line in out.splitlines() if line.startswith(("DELEGATE: ", "CONTINUE: "))]
        self.assertEqual(len(lines), 1, out)
        self.assertTrue(lines[0].startswith(kind + ": "), out)
        return json.loads(lines[0].split(": ", 1)[1])

    def finish(self, name="code", thread="child", verdict="PASS", expected=0):
        (self.task / (name + ".md")).write_text("round %d\nVERDICT: %s" % (len(kit.read_log(self.task)), verdict))
        extra = ["--thread", thread] if thread else []
        return self.cli("finish", "--step", name, "--ref", "task-ref", *extra, expected=expected)

    def test_continue_targets_child_and_checks_verdict(self):
        """AC10: send feedback to the child thread and still reject a failing verdict."""
        self.delegate("review")
        self.finish("review")
        self.assertEqual(kit.read_log(self.task)[-1].get("worker_session"), "child")
        call = self.delegate("review", "CONTINUE")
        self.assertEqual(call["threadId"], "child")
        self.assertTrue(call["clientRequestId"])
        self.assertRegex(call["message"], r"\(call [^)]+\)$")
        self.assertIn("verdict FAIL", self.finish("review", verdict="FAIL", expected=kit.EXIT_BLOCKED))
        self.assertIs(kit.read_log(self.task)[-1]["resumed"], True)

    def test_missing_thread_cannot_resume_task_ref(self):
        """AC10: a task reference alone cannot identify a child session."""
        self.delegate()
        self.finish(thread=None)
        self.delegate()
        self.assertIs(kit.read_log(self.task)[-1].get("resumed"), False)

    def test_transport_switch_starts_new_in_both_directions(self):
        """AC10: CLI and delegated sessions never cross transport boundaries."""
        self.step()
        self.delegate()
        self.finish()
        self.step()
        self.assert_new()

    def test_failed_continuation_hands_edits_to_next_delegate(self):
        """AC6: after quota loss the second delegate gets full rules and the unfinished files."""
        self.git_init()
        self.delegate()
        self.finish()
        self.delegate(kind="CONTINUE")
        (self.work / "app.py").write_text("partial = 1\n")
        self.cli("finish", "--step", "code", "--ref", "retry", "--thread", "child",
                 "--failed", "quota", expected=kit.EXIT_FAIL)
        replacement = self.delegate()
        prompt, = [p for p in self.task.glob("code.*.prompt.md") if str(p) in replacement["task"]]
        text = prompt.read_text()
        for part in ("Do it.", "## Unfinished work", "app.py"):
            self.assertIn(part, text)
        self.assertEqual((self.work / "app.py").read_text(), "partial = 1\n")
        self.finish(thread="replacement")
        last = kit.read_log(self.task)[-1]
        self.assertEqual((last["vendor"], last["attempt"], last["resumed"]), ("bad", 2, False))

    def test_delegated_transcript_charges_only_new_tokens(self):
        """AC9: a continued child transcript includes the earlier turn in its running count."""
        events = [{"type": "turn_context", "payload": {"model": "local"}}]
        for kind, n in (("DELEGATE", 1000), ("CONTINUE", 1500)):
            call = self.delegate(kind=kind)
            events.extend([{"type": "response_item", "payload": {"type": "message", "role": "user",
                                                                  "content": call.get("task") or call["message"]}},
                           {"type": "event_msg", "payload": {"type": "token_count", "info": {
                               "total_token_usage": {"input_tokens": n, "output_tokens": 100}}}}])
            (self.root / "good.jsonl").write_text("\n".join(map(json.dumps, events)))
            self.finish()
        entry = kit.read_log(self.task)[-1]
        self.assertEqual(entry["tokens"], dict(new=500, cached=0, out=0))
        self.assertEqual(entry["usd"], 0.005)

    def test_report_distinguishes_rounds(self):
        """AC11: the report and log identify only the second run as resumed."""
        self.step()
        self.step()
        report = self.cli("report")
        self.assertIn(" 2 (resumed) | good", report)
        self.assertNotIn(" 1 (resumed)", report)
        self.assertEqual([e.get("resumed") for e in kit.read_log(self.task)], [False, True])

    def test_locked_tests_still_block_resumed_coder(self):
        """AC11: a resumed coder cannot overwrite a locked test."""
        self.git_init()
        (self.work / "test_app.py").write_text("assert True\n")
        self.plan({}, {"edit": "test_app.py"})
        self.step()
        self.assertIn("locked tests", self.step(expected=kit.EXIT_BLOCKED))
        self.assertEqual(self.calls()[-1]["argv"][2], "resume")

    def test_resumed_review_must_still_be_fresh(self):
        """AC11: ready rejects edits after the latest passing resumed review."""
        self.git_init()
        self.step("review")
        self.step("review")
        (self.work / "app.py").write_text("changed = True\n")
        out = self.cli("ready", "wf", "--level", "L", "--workdir", str(self.work),
                       "--base", kit.EMPTY_TREE, expected=kit.EXIT_BLOCKED)
        self.assertIn("review: files changed after this review", out)
        self.assertEqual(self.calls()[-1]["argv"][2], "resume")
