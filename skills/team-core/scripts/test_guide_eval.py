"""Tests for guide_eval.py, without calling an AI."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import guide_eval as g  # noqa: E402
import kit  # noqa: E402
from test_kit import run_cli  # noqa: E402,F401  (points TEAM_CORE_STATE to a temp folder)

CASES = [{"id": "a", "question": "?", "must": ["one", "two"]}, {"id": "b", "question": "?", "must": [r"^S\b"]}]


class GuideEval(unittest.TestCase):
    def test_every_pattern_must_match(self):
        """Mutant: with any() instead of all(), half an answer passes."""
        self.assertEqual(g.grade(CASES, {"a": "ONE and two", "b": "S"}), [])
        self.assertEqual(g.grade(CASES, {"a": "one", "b": "size S"}), ["a", "b"])

    def test_unreadable_answers_stop_the_run(self):
        """Bug: a reply in another shape was graded 0 right, as if the guides were bad."""
        self.assertEqual(g.read_answers("- **a**: x\nmore\n`b`: y", CASES), {"a": "x\nmore", "b": "y"})
        with self.assertRaises(SystemExit):
            g.read_answers("a: x\nnothing else", CASES)

    def test_main_counts_per_version_and_adds_up_the_cost(self):
        """Mutant: wrong totals or a lost cost went unnoticed."""
        reply = {"result": "a: one two\nb: XL", "total_cost_usd": 0.25}
        with tempfile.TemporaryDirectory() as d, patch.object(kit, "resolve_bin", return_value="claude"), \
                patch.object(g.subprocess, "run") as run, patch("builtins.print") as out:
            run.return_value.stdout = json.dumps(reply)
            for skill in g.GUIDES:
                (Path(d) / skill).mkdir()
                (Path(d) / skill / "SKILL.md").write_text("guide of " + skill, encoding="utf-8")
            cases = Path(d) / "c.jsonl"
            cases.write_text("\n".join(map(json.dumps, CASES)), encoding="utf-8")
            g.main(["--skills", "x=" + d, "--cases", str(cases), "--repeat", "2"])
            self.assertTrue(all("guide of " + s in run.call_args.kwargs["input"] for s in g.GUIDES))
            del reply["total_cost_usd"]  # a CLI that gives no cost
            run.return_value.stdout = json.dumps(reply)
            g.main(["--skills", "x=" + d, "--cases", str(cases)])
        lines = [c.args[0] for c in out.call_args_list]
        self.assertEqual(lines[:2] + lines[-1:], ["x: 2/4 right, missed: b x2", "USD (list price): 0.50", "USD (list price): 0.00"])

    def test_without_the_cli_it_says_so(self):
        """Mutant: without this check the run ends in a Python error."""
        with patch.object(kit, "resolve_bin", return_value=None), self.assertRaisesRegex(SystemExit, "not found"):
            g.main(["--skills", "x=."])

    def test_a_broken_pattern_in_a_case_file_costs_nothing(self):
        """Bug: the patterns were looked at only after the answers were paid for."""
        with tempfile.TemporaryDirectory() as d, patch.object(kit, "resolve_bin", return_value="claude"), patch.object(g, "ask") as ask:
            cases = Path(d) / "c.jsonl"
            cases.write_text(json.dumps({"id": "a", "question": "?", "must": ["x", "("]}), encoding="utf-8")
            with self.assertRaisesRegex(SystemExit, "a: "):
                g.main(["--skills", "x=" + d, "--cases", str(cases)])
            ask.assert_not_called()

    def test_shipped_cases_are_usable(self):
        """Bug: a pattern or id mistyped in the file shows up only after the calls are paid for."""
        cases = [json.loads(ln) for ln in g.CASES.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(len({c["id"] for c in cases}), len(cases))
        for c in cases:
            for rx in c["must"]:
                g.re.compile(rx)


if __name__ == "__main__":
    unittest.main()
