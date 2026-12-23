"""Tests for trigger_eval.py (pure functions: parse stream-json, score, summarize). Never calls the real claude."""
import argparse
import json
import sys
import tempfile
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

    def test_turns_and_files_are_checked(self):
        ok = {"id": "a", "prompt": "p", "expect": [], "turns": ["q"], "files": {"m/x.py": "a = 1"}}
        te.check_cases([ok])
        for bad in ({"turns": "q"}, {"turns": [" "]}, {"files": ["x"]}, {"files": {"../x": "a"}},
                    {"files": {"/etc/x": "a"}}, {"files": {"x": 1}}):
            with self.assertRaises(ValueError, msg=str(bad)):
                te.check_cases([dict(ok, **bad)])


FAKE = r"""#!%s
import json, os, sys
def out(**k): print(json.dumps(k), flush=True)
def say(*c): out(type="assistant", message={"content": list(c)})
def tool(n, **i): return {"type": "tool_use", "name": n, "input": i}
out(type="system", subtype="init", skills=["team-code"])
if "--input-format" not in sys.argv:
    say(tool("Skill", skill="team-code")); sys.exit()
for n, line in enumerate(sys.stdin, 1):
    text = json.loads(line)["message"]["content"][0]["text"]
    if text == "analyse":
        for _ in range(5): say(tool("Read", file_path="m/x.py"))
    elif text == "early": say(tool("Skill", skill="team-code"))
    elif text == "go": say(tool("Skill", skill="team-code"))
    elif text == "edit": say({"type": "text", "text": "small change"}, tool("Edit", file_path="m/x.py"))
    elif text == "git": say({"type": "text", "text": os.popen("git status --porcelain && git log --format=%%s").read()})
    elif text == "files": say({"type": "text", "text": open("m/x.py").read()})
    out(type="result", subtype="success", total_cost_usd=n / 10)
"""


@unittest.skipIf(sys.platform == "win32", "the fake CLI is a script with a shebang")
class Conversation(unittest.TestCase):
    def run_case(self, prompt, turns=(), expect=("team-code",), files=None):
        with tempfile.TemporaryDirectory() as d:
            fake = Path(d) / "claude"
            fake.write_text(FAKE % sys.executable, encoding="utf-8")
            fake.chmod(0o755)
            case = {"id": "c", "prompt": prompt, "expect": list(expect), "turns": list(turns), "files": files or {}}
            return te.run_case(str(fake), case, 1, argparse.Namespace(tools=te.SAFE_TOOLS, model=None, max_calls=3, timeout=20))

    def test_single_turn_still_works(self):
        self.assertEqual(self.run_case("anything")["outcome"], "hit")

    def test_only_the_last_turn_is_scored(self):
        r = self.run_case("go", ["analyse", "analyse"])
        self.assertEqual((r["outcome"], r["first_tool"]), ("hit", "Skill"))  # reads of earlier turns do not count
        self.assertAlmostEqual(r["cost_usd"], 0.2)                           # cost of the earlier turns is kept

    def test_editing_without_the_skill_is_a_miss(self):
        r = self.run_case("edit", ["analyse"])
        self.assertEqual((r["outcome"], r["first_tool"], r["reply"]), ("miss", "Edit", "small change"))

    def test_skill_already_called_earlier_cannot_be_scored(self):
        r = self.run_case("edit", ["early"])
        self.assertEqual(r["outcome"], "error")
        self.assertIn("earlier turn", r["error"])

    def test_case_files_are_in_the_working_directory(self):
        r = self.run_case("files", ["analyse"], expect=(), files={"m/x.py": "a = 1"})
        self.assertEqual((r["outcome"], r["reply"]), ("correct_none", "a = 1"))

    def test_case_files_are_a_clean_git_repo(self):
        # outside Git the AI first looks for a place to back files up, which hides whether it would call the skill
        self.assertEqual(self.run_case("git", ["analyse"], expect=(), files={"m/x.py": "a = 1"})["reply"], "init")


if __name__ == "__main__":
    unittest.main()
