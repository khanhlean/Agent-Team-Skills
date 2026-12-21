"""Tests for trigger_eval.py (pure functions: parse stream-json, score, summarize). Never calls the real claude."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import trigger_eval as te  # noqa: E402


def ev(kind, **kw):
    return json.dumps(dict(type=kind, **kw))


def tool(name, **inp):
    return ev("assistant", message={"content": [{"type": "tool_use", "name": name, "input": inp}]})


class Parse(unittest.TestCase):
    def test_loaded_skills_calls_and_cost(self):
        lines = [ev("system", subtype="init", skills=["team-ops", "tdd"]),
                 ev("assistant", message={"content": [{"type": "text", "text": "looking"}]}),
                 tool("Read", file_path="/x"),
                 tool("Skill", skill="team-ops", args="..."),
                 "not json",
                 ev("result", subtype="success", total_cost_usd=0.12)]
        p = te.parse_stream(lines)
        self.assertEqual(p["loaded"], ["team-ops", "tdd"])
        self.assertEqual(p["calls"], [("Read", None), ("Skill", "team-ops")])
        self.assertEqual(p["skills"], ["team-ops"])
        self.assertAlmostEqual(p["cost_usd"], 0.12)

    def test_plugin_prefixed_skill_name_is_kept(self):
        p = te.parse_stream([tool("Skill", skill="anthropic-skills:pdf")])
        self.assertEqual(p["skills"], ["anthropic-skills:pdf"])


class Score(unittest.TestCase):
    def test_outcomes(self):
        self.assertEqual(te.score(["team-ops"], ["team-ops"]), "hit")
        self.assertEqual(te.score(["team-ops", "team-core"], ["team-core"]), "hit")  # several skills accepted
        self.assertEqual(te.score(["team-ops"], []), "miss")
        self.assertEqual(te.score(["team-ops"], ["tdd"]), "wrong")
        self.assertEqual(te.score(["team-ops"], ["tdd", "team-ops"]), "wrong")  # only the FIRST skill called counts
        self.assertEqual(te.score([], []), "correct_none")
        self.assertEqual(te.score([], ["team-doc"]), "false_trigger")

    def test_expected_skill_not_loaded_is_its_own_outcome(self):
        self.assertEqual(te.score(["team-x"], [], loaded=["team-ops"]), "not_loaded")
        self.assertEqual(te.score(["team-x"], [], loaded=None), "miss")  # loaded list unknown: just a miss


class Summary(unittest.TestCase):
    def test_rates_per_expected_skill_and_overall(self):
        rows = [{"expect": ["team-ops"], "outcome": "hit"}, {"expect": ["team-ops"], "outcome": "miss"},
                {"expect": ["team-doc"], "outcome": "wrong"}, {"expect": [], "outcome": "false_trigger"},
                {"expect": [], "outcome": "correct_none"}, {"expect": ["team-ops"], "outcome": "error"}]
        s = te.summarize(rows)
        self.assertEqual(s["by_skill"]["team-ops"], {"n": 2, "hit": 1, "miss": 1, "wrong": 0, "not_loaded": 0, "errors": 1})
        self.assertEqual(s["overall"]["trigger_rate"], 1 / 3)       # 1 hit / 3 cases expecting a skill (errors excluded)
        self.assertEqual(s["overall"]["false_trigger_rate"], 1 / 2)  # 1 / 2 cases expecting no skill


class Cases(unittest.TestCase):
    def test_load_cases_rejects_duplicates_and_bad_rows(self):
        good = [{"id": "a", "prompt": "p", "expect": ["team-ops"]}, {"id": "b", "prompt": "q", "expect": []}]
        self.assertEqual(len(te.check_cases(good)), 2)
        with self.assertRaises(ValueError):
            te.check_cases(good + [{"id": "a", "prompt": "r", "expect": []}])
        with self.assertRaises(ValueError):
            te.check_cases([{"id": "c", "prompt": "", "expect": []}])

    def test_shipped_cases_are_valid(self):
        rows = te.read_cases(te.DEFAULT_CASES)
        te.check_cases(rows)
        self.assertGreaterEqual(len([r for r in rows if not r["expect"]]), 4)  # has negative cases


if __name__ == "__main__":
    unittest.main()
