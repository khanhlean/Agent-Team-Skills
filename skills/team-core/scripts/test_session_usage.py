"""The lead's own tokens, read from Claude Code transcripts."""
import datetime
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import session_usage as s
from test_kit import kit

SID = "11111111-2222-3333-4444-555555555555"
T0 = datetime.datetime(2026, 1, 5, 10, 0, 0)
PRICES = {"claude-x": {"in": 4.0, "cached": 0.2, "out": 20.0}, "claude-x-mini": {"in": 1.0, "cached": 0.1, "out": 2.0, "long_above": 100, "long_factor": 5}}


def answer(mid, second, out=1000, model="claude-x", **usage):
    when = (T0 + datetime.timedelta(seconds=second)).astimezone(datetime.timezone.utc)
    return {"type": "assistant", "timestamp": when.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            "message": {"id": mid, "model": model, "usage": dict({"input_tokens": 0, "output_tokens": out}, **usage)}}


def entry(second, step, **kw):
    return dict(dict(step=step, vendor=None, status="ok", session=SID, ts=(T0 + datetime.timedelta(seconds=second)).isoformat()), **kw)


class SessionUsage(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        env = patch.dict(os.environ, CLAUDE_CONFIG_DIR=str(self.home), CLAUDE_CODE_SESSION_ID=SID, TEAM_CORE_STATE=str(self.home / "state"))
        env.start()
        self.addCleanup(env.stop)

    def write(self, *rows, name=SID + ".jsonl"):
        p = self.home / "projects" / "some-folder" / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("\n".join(r if isinstance(r, str) else json.dumps(r) for r in rows), encoding="utf-8")

    def report(self, *entries):
        out = io.StringIO()
        log = kit.log_path(self.home / "task")
        log.write_text("\n".join(map(json.dumps, entries)), encoding="utf-8")
        cfg = kit.load()
        cfg["vendors"]["claude"]["session_prices"] = PRICES
        with redirect_stdout(out):
            kit.cmd_report(SimpleNamespace(task_dir=self.home / "task", lang="en", details=False), cfg)
        return out.getvalue()

    def test_report_gives_inline_steps_and_the_rest_to_the_lead(self):
        """Bug: every step the lead did itself was 'n/a', so the total left out the largest part."""
        self.write(answer("before", -50, 9000), answer("spec", 50, 2000), answer("code", 150, 3000), answer("end", 250, 5000), answer("later", 400, 9000))
        self.write(answer("sub", 160, 4000), name=SID + "/subagents/agent-1.jsonl")
        out = self.report(entry(0, "start"), entry(100, "tests", vendor="codex", tokens={"new": 1, "cached": 1, "out": 1}, usd=0.5),
                          entry(200, "code", vendor="claude", mode="inline"), entry(300, "ready"))
        self.assertIn("| Tests 1 | codex | 1 | 1 | 1 | 0.0 | 0.50 |", out)
        self.assertIn("| Code 1 | claude | 0 | 0 | 7.0K | 0.0 | 0.14 |", out)
        self.assertIn("| Lead, other work | claude | 0 | 0 | 7.0K | 0.0 | 0.14 |", out)
        self.assertIn("Total, 2 runs", out)
        self.assertIn("come from its session", out)
        self.assertNotIn("without token data", out)
        self.assertNotIn("without a list price", out)

    def test_other_leads_stay_without_numbers(self):
        """Bug: a guess or a zero must not stand where nothing is known."""
        os.environ.pop(s.ENV)
        out = self.report(entry(0, "start", session=None), entry(9, "code", vendor="codex", mode="inline", session=None))
        self.assertIn("| Code 1 | codex | n/a | n/a | n/a | 0.0 | n/a |", out)
        self.assertNotIn("Lead, other work", out)
        self.assertIn("not included", out)

    def test_only_the_session_and_task_of_the_entries_count(self):
        """Bug: looking at an old task from a new session, or using its folder again, charged unrelated work to it."""
        self.write(answer("old", 50, 9000), answer("gap", 150, 9000), answer("now", 900, 9000))
        old = [entry(0, "start", session=None), entry(100, "code", vendor="claude", mode="inline", session=None)]
        self.assertIn("| Code 1 | claude | n/a | n/a | n/a | 0.0 | n/a |", self.report(*old, entry(200, "start", session=None)))
        self.assertNotIn("18.0K", self.report(entry(0, "start"), entry(100, "ready"), entry(200, "start"), entry(300, "ready")))

    def test_a_missing_price_is_said_and_inline_work_counts_as_included(self):
        """Bug: an unknown price was added up as zero, and the note said the lead was left out."""
        self.write(answer("a", 50), answer("b", 150, model="claude-new"))
        out = self.report(entry(0, "start"), entry(100, "code", vendor="claude", mode="inline"), entry(200, "code", vendor="claude", mode="inline"))
        self.assertIn("| Code 2 | claude | 0 | 0 | 1.0K | 0.0 | n/a |", out)
        self.assertIn("1 row(s) without a list price: the USD total is too low", out)
        self.assertIn("come from its session", out)

    def test_an_answer_written_in_parts_counts_once(self):
        """Bug: a transcript repeats the usage on every line of one answer; broken and other lines are no reason to stop."""
        self.write(answer("a", 1, 10), answer("a", 3, 25), "{half", '{"type":"assistant","message":{"usage":null}}',
                   {"type": "user", "message": {"id": "u", "usage": {"output_tokens": 7}}}, answer("empty", 5, 0))
        found = s.messages(SID, PRICES)
        self.assertEqual([(m[0], m[1]["out"]) for m in found], [((T0 + datetime.timedelta(seconds=1)).timestamp(), 25)])

    def test_list_price(self):
        """Bug: cache writes, fast mode and long prompts have prices of their own."""
        full = dict(input_tokens=1000, cache_creation_input_tokens=3000, cache_read_input_tokens=10000, output_tokens=100,
                    cache_creation={"ephemeral_1h_input_tokens": 1000})
        x, mini = PRICES["claude-x"], PRICES["claude-x-mini"]
        self.assertAlmostEqual(s.cost(full, x) * 1e6, (1000 + 1.25 * 2000 + 2 * 1000) * 4 + 10000 * 0.2 + 100 * 20)
        self.assertAlmostEqual(s.cost(dict(full, speed="fast"), x), 2 * s.cost(full, x))
        self.assertAlmostEqual(s.cost({"input_tokens": 100}, mini) * 1e6, 100)
        self.assertAlmostEqual(s.cost({"input_tokens": 101}, mini) * 1e6, 505)
        self.assertIs(s.price_of("claude-x-mini-20260101", PRICES), mini)

    def test_a_model_without_a_price_gives_tokens_but_no_total(self):
        """Bug: leaving such an answer out would show a cost that is too low."""
        self.write(answer("a", 1), answer("b", 2, model="claude-new"))
        self.assertEqual(s.add_up(s.messages(SID, PRICES)), ({"new": 0, "cached": 0, "out": 2000}, None))

    def test_the_log_keeps_the_session(self):
        """Bug: a report made in a later session would look in the wrong transcript."""
        kit.append_log(self.home / "task", step="code")
        self.assertEqual(kit.read_log(self.home / "task")[-1]["session"], SID)

    def test_shipped_prices_cover_the_configured_model(self):
        """Bug: a new model in vendors.json without a price would end the lead's cost column."""
        v = kit.load()["vendors"]["claude"]
        self.assertIsNotNone(s.price_of(v["cmd"][v["cmd"].index("--model") + 1], v["session_prices"]))
        cfg = kit.load()
        cfg["vendors"]["claude"]["session_prices"]["claude-y"] = {"in": 1}
        self.assertIn("session_prices", "\n".join(kit.validate(cfg)))


if __name__ == "__main__":
    unittest.main()
