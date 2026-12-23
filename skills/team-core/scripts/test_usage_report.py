import copy
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import kit  # noqa: E402

os.environ.pop("CLAUDE_CODE_SESSION_ID", None)  # never read the transcript of the session that runs the tests

# Shapes copied from real CLI output (2026-12-22): claude -p json, codex exec --json, agy json
CLAUDE = json.dumps({"total_cost_usd": 0.35, "usage": {"input_tokens": 12, "cache_creation_input_tokens": 32336,
                     "cache_read_input_tokens": 247736, "output_tokens": 1867}})
CODEX = "\n".join(["not json", json.dumps({"type": "turn.started"}),
                   json.dumps({"type": "turn.completed", "usage": {"input_tokens": 29689, "cached_input_tokens": 24236,
                               "cache_write_input_tokens": 0, "output_tokens": 103, "reasoning_output_tokens": 0}})])
AGY = json.dumps({"status": "ok", "usage": {"input_tokens": 69121, "output_tokens": 12439, "thinking_tokens": 8482,
                  "cache_read_tokens": 547526, "total_tokens": 81560}})


class ReadUsage(unittest.TestCase):
    def setUp(self):
        self.v = kit.load()["vendors"]
        self.tmp = tempfile.TemporaryDirectory()
        self.p = Path(self.tmp.name) / "o.log"

    def tearDown(self):
        self.tmp.cleanup()

    def read(self, vendor, text):
        self.p.write_text(text, encoding="utf-8")
        return kit.read_usage(self.v[vendor], self.p)

    def test_new_tokens_exclude_cached_ones_for_every_vendor(self):
        self.assertEqual(self.read("claude", CLAUDE)["tokens"], {"new": 32348, "cached": 247736, "out": 1867})
        self.assertEqual(self.read("codex", CODEX)["tokens"], {"new": 5453, "cached": 24236, "out": 103})
        self.assertEqual(self.read("agy", AGY)["tokens"], {"new": 69121, "cached": 547526, "out": 12439})

    def test_usd_is_reported_or_computed_from_list_price(self):
        c = self.read("claude", CLAUDE)
        self.assertEqual((c["cost_usd"], c["usd"]), (0.35, 0.35))
        x = self.read("codex", CODEX)
        self.assertIsNone(x["cost_usd"])
        self.assertAlmostEqual(x["usd"], (5453 * 8 + 24236 * 0.4 + 103 * 40) / 1e6, places=4)

    def test_unreadable_output_gives_none_not_zero(self):
        for text in ("", "plain text", "{}", json.dumps({"usage": {}}), json.dumps({"usage": None}), "[1]"):
            for vendor in ("claude", "codex", "agy"):
                self.assertEqual(self.read(vendor, text), {"cost_usd": None, "tokens": None, "usd": None}, (vendor, text))
        self.assertIsNone(kit.read_usage({}, self.p)["tokens"])

    def test_bad_usage_config_is_rejected(self):
        cfg = copy.deepcopy(kit.load())
        cfg["vendors"]["agy"]["usage_fields"] = {"new": []}
        cfg["vendors"]["codex"]["price_per_mtok"] = {"new": "8"}
        errs = "\n".join(kit.validate(cfg))
        self.assertIn("usage_fields", errs)
        self.assertIn("price_per_mtok", errs)


def run(step, vendor, new, cached, out, usd, status="ok", attempt=1, **kw):
    return dict(step=step, role=step, vendor=vendor, status=status, attempt=attempt, seconds=60, usd=usd,
                tokens=None if new is None else {"new": new, "cached": cached, "out": out}, **kw)


class Report(unittest.TestCase):
    def report(self, entries, **kw):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"TEAM_CORE_STATE": os.path.join(d, "state")}):
            for e in entries:
                kit.append_log(d, **e)
            f = io.StringIO()
            with redirect_stdout(f):
                kit.cmd_report(SimpleNamespace(**dict(dict(task_dir=d, lang="en", details=False), **kw)), kit.load())
            return f.getvalue()

    ROWS = [run("tests", "codex", 49000, 1905000, 8600, 1.5), run("code", "claude", 188000, 1474000, 24300, 2.3),
            run("security", "agy", None, None, None, None), run("code", "claude", 126000, 1256000, 11000, 1.2)]

    def test_table_rounds_and_total(self):
        out = self.report(self.ROWS)
        self.assertIn("| Tests 1 | codex | 49K | 1,905K | 8.6K | 1.0 | 1.50 |", out)
        self.assertIn("| Code 2 | claude | 126K | 1,256K | 11.0K | 1.0 | 1.20 |", out)
        self.assertIn("| Security 1 | agy | n/a | n/a | n/a | 1.0 | n/a |", out)
        self.assertIn("| **Total, 4 runs** |  | ~363K | ~4.6M | ~43.9K | 4.0 | ~5.00 |", out)
        self.assertIn("1 run(s) without token data", out)

    def test_where_the_money_goes(self):
        out = self.report(self.ROWS)
        self.assertIn("Most expensive: Code 1 (46%)", out)
        self.assertIn("Repeated rounds: 1.20 USD (24%)", out)
        self.assertIn("claude 70%", out)

    def test_failed_attempts_are_labelled_and_counted(self):
        out = self.report([run("tests", "codex", 1000, 0, 100, 1.0, status="fail"), run("tests", "claude", 1000, 0, 100, 3.0, attempt=2)])
        self.assertIn("| Tests 1 (failed) | codex |", out)
        self.assertIn("| Tests 1 | claude |", out)
        self.assertIn("Failed attempts: 1.00 USD (25%)", out)
        self.assertNotIn("Repeated rounds", out)

    def test_vietnamese(self):
        out = self.report(self.ROWS, lang="vi")
        self.assertIn("| Lượt | AI | Đọc mới | Đọc lại từ cache | Viết ra |", out)
        self.assertIn("| Test 1 | codex | 49K | 1.905K | 8,6K | 1,0 | 1,50 |", out)
        self.assertIn("| Bảo mật 1 | agy | không có |", out)
        self.assertIn("~4,6 triệu", out)

    def test_skipped_and_old_entries(self):
        out = self.report([dict(step="calibrate", role="judge_calibrator", vendor=None, status="skip", reason="answers not touched"),
                           dict(step="code", role="coder", vendor="claude", status="ok", seconds=60, cost_usd=0.5)])
        self.assertIn("Skipped: calibrate (answers not touched)", out)
        self.assertIn("| Code 1 | claude | n/a | n/a | n/a | 1.0 | 0.50 |", out)

    def test_empty_log(self):
        self.assertIn("0 runs", self.report([]))


if __name__ == "__main__":
    unittest.main()
