"""Local task commands with disposable repositories and engine state."""
import os
import subprocess
import sys
import unittest
from unittest.mock import patch

import test_gates as gates
from test_kit import kit, run_cli

WF = "workflows/wf.json"


def python(code):
    return '%s -c "%s"' % (gates.PY, code)


OK = python("print('Ran 2 tests')")
FAIL = python("raise SystemExit(3)")


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args], text=True).strip()


def snapshot(root):
    files = {p.relative_to(root): p.read_bytes() for p in root.rglob("*")
             if ".git" not in p.relative_to(root).parts and p.is_file()}
    return files, git(root, "ls-files", "-s"), git(root, "show-ref", "--head"), git(root, "worktree", "list")


class TaskCommands(unittest.TestCase):
    def setUp(self):
        self.g = gates.Gates()
        self.addCleanup(self.g.doCleanups)
        self.g.setUp()
        self.repo, self.task = self.g.work, self.g.task
        home = self.repo.parent / "home"
        self.tree = home / ".team-core/worktrees/work-topic-one"
        self.tasks = self.repo.parent / "tasks"
        env = patch.dict(os.environ, TEAM_CORE_TASKS=str(self.tasks), HOME=str(home), USERPROFILE=str(home))
        env.start()
        self.addCleanup(env.stop)
        self.prefix = ("--kit", str(self.g.kit))

    def cli(self, *args, rc=0):
        try:
            actual, out = run_cli(*self.prefix, *map(str, args))
        except SystemExit as exc:
            self.fail("argparse rejected %s (exit %s)" % (args[0], exc.code))
        self.assertEqual(actual, rc, out)
        return out

    def start(self, *args, level="S", name="topic/one", repo=None, rc=0):
        return self.cli("start", "wf", "--level", level, "--repo", repo or self.repo,
                        "--name", name, *args, rc=rc)

    def begin(self, *args):
        return self.start("--task-dir", self.task, *args)

    def task_cli(self, cmd, *args, rc=0):
        return self.cli(cmd, *args, "--task-dir", self.task, rc=rc)

    def checks(self, *names):
        self.g.edit(WF, steps=[dict(id=n, lead=n, check=n) for n in names])

    def test_default_paths_and_local_head(self):
        """AC1.
        Slash-safe defaults create a linked branch and print both paths and the full base.
        """
        out = self.start()
        task = self.tasks / "wf/work/topic-one"
        self.assertTrue(task.is_dir())
        for value in (str(task.resolve()), str(self.tree.resolve()), self.g.base):  # a temp folder may have a second name
            self.assertIn(value, out)
        self.assertEqual(git(self.tree, "branch", "--show-current"), "topic/one")
        self.assertEqual(git(self.repo, "rev-parse", "topic/one"), self.g.base)
        self.assertIn(self.tree.resolve().as_posix(), git(self.repo, "worktree", "list", "--porcelain"))

    @unittest.skipIf(os.name == "nt" or getattr(os, "geteuid", lambda: 1)() == 0, "needs folder permissions that count")
    def test_start_works_when_the_folder_of_the_repo_is_read_only(self):
        """Bug: a repo in /opt could not be started, the worktree went beside it."""
        shared = self.repo.parent / "shared"
        shared.mkdir()
        git(self.repo, "clone", "-q", ".", str(shared / "work"))
        shared.chmod(0o555)
        self.addCleanup(shared.chmod, 0o755)
        self.start(repo=shared / "work")
        self.assertTrue(self.tree.is_dir())

    def test_start_names_the_way_out_when_the_place_is_taken(self):
        """Actor: someone with two repos of the same name, whose worktrees now share one folder."""
        self.start()
        twin = self.repo.parent / "twin" / "work"
        git(self.repo, "clone", "-q", ".", str(twin))
        before = snapshot(twin)
        self.assertIn("--path", self.start(repo=twin, rc=2))
        path = self.repo.parent / "other"
        self.assertIn("--task-dir", self.start("--path", path, repo=twin, rc=2))
        self.assertEqual((snapshot(twin), path.exists()), (before, False))
        self.start("--path", path, "--task-dir", self.task, repo=twin)
        self.assertEqual([kit.read_start(t)["workdir"] for t in (self.tasks / "wf/work/topic-one", self.task)],
                         [str(self.tree.resolve()), str(path.resolve())])

    @unittest.skipIf(os.name == "nt", "links need a privilege on Windows")
    def test_start_does_not_follow_a_link_that_leads_nowhere(self):
        """Actor: someone whose link at that place points to a removed disk; the worktree must not appear behind it."""
        self.tree.parent.mkdir(parents=True)
        self.tree.symlink_to(self.repo.parent / "gone")
        self.assertIn("--path", self.start(rc=2))
        self.assertTrue(self.tree.is_symlink() and not self.tree.exists())
        self.assertEqual(git(self.repo, "branch", "--list", "topic/one"), "")

    def test_a_worktree_beside_the_repo_can_still_be_finished(self):
        """Actor: someone who started a task before the default place changed."""
        self.checks("green")
        beside = self.repo.parent / "work-topic-one"
        self.begin("--path", beside)
        (beside / "app.py").write_text("changed = 1\n")
        self.task_cli("check", "wf", "green", "--cmd", OK)
        self.task_cli("ready", "wf")
        self.task_cli("bring-back")
        self.assertEqual(git(self.repo, "show", ":app.py"), "changed = 1")
        git(self.repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "done")
        self.task_cli("cleanup")
        self.assertFalse(beside.exists())
        self.assertEqual(git(self.repo, "branch", "--list", "topic/one"), "")

    def test_fetched_default_offline_fallback_and_explicit_ref(self):
        """AC1.
        Fetch refreshes origin HEAD, a failed fetch keeps it usable and an explicit ref wins.
        """
        remote = self.repo.parent / "remote"
        git(self.repo, "clone", "-q", ".", str(remote))
        git(self.repo, "remote", "add", "origin", str(remote))
        git(self.repo, "fetch", "-q", "origin")
        git(self.repo, "remote", "set-head", "origin", "-a")
        git(remote, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "--allow-empty", "-qm", "new")
        tip = git(remote, "rev-parse", "HEAD")
        for name, args, base in [("online", [], tip), ("offline", [], tip), ("explicit", ["--from", "HEAD"], self.g.base)]:
            with self.subTest(name=name):
                if name == "offline":
                    git(self.repo, "remote", "set-url", "origin", str(remote / "missing"))
                path = self.repo.parent / ("custom " + name)
                out = self.start("--path", path, *args, name=name)
                self.assertEqual("not from what" in out, name != "explicit", out)  # says so when the checkout has something else
                self.assertEqual(git(path, "rev-parse", "HEAD"), base)

    def test_invalid_start_creates_nothing(self):
        """AC1.
        Invalid inputs leave the task, worktree and refs untouched.
        """
        for kw in [dict(repo=self.g.kit), dict(name=git(self.repo, "branch", "--show-current")),
                   dict(level="X"), dict()]:
            with self.subTest(kw=kw):
                path = self.g.kit if not kw else self.tree
                before = snapshot(self.repo), set(self.repo.parent.iterdir())
                self.start("--task-dir", self.task, "--path", path, rc=2, **kw)
                self.assertEqual((snapshot(self.repo), set(self.repo.parent.iterdir())), before)

    def test_saved_arguments_survive_empty_task_and_allow_overrides(self):
        """AC2.
        External state supplies level, lead and checkout to plan, run, log and check.
        """
        role = self.g.kit / "roles/checker.md"
        role.write_text(role.read_text().replace("[writer]", "[lead]"))
        self.begin("--lead", "good")
        self.task.rename(self.task.with_name("original"))
        self.task.mkdir()
        self.assertIn("level S", self.task_cli("plan", "wf"))
        self.assertIn("level L", self.task_cli("plan", "wf", "--level", "L"))
        for extra, vendor in [([], "bad"), (["--lead", "bad"], "good")]:
            self.task_cli("run", "wf", "review", *extra)
            self.assertEqual(kit.read_log(self.task)[-1]["vendor"], vendor)
        self.task_cli("log", "--workflow", "wf", "--step", "code", "--reason", "manual", "--vendor", "good")
        self.assertEqual(kit.read_log(self.task)[-1]["level"], "S")
        (self.tree / "marker").touch()
        for extra, expected in [([], True), (["--workdir", self.repo], False)]:
            cmd = python("import pathlib; assert pathlib.Path('marker').exists() == %s" % expected)
            self.task_cli("check", "wf", "green", "--cmd", cmd, *extra)

    def test_without_start_required_arguments_stay_required(self):
        """AC2.
        Each formerly mandatory option still causes a usage error when omitted alone.
        """
        opts = {"--level": "S", "--base": self.g.base, "--workdir": str(self.repo)}
        for cmd, tail, keys in [("plan", [], ["--level"]), ("run", ["code"], ["--workdir"]),
                                ("check", ["green", "--cmd", OK], ["--level", "--workdir"]),
                                ("lint", [], opts), ("mutate", ["--cmd", OK], opts), ("ready", [], opts)]:
            for missing in keys:
                with self.subTest(cmd=cmd, missing=missing), self.assertRaises(SystemExit) as err:
                    args = [v for k in keys if k != missing for v in (k, opts[k])]
                    if cmd != "plan":
                        args.extend(["--task-dir", str(self.task)])
                    run_cli(*self.prefix, cmd, "wf", *tail, *args)
                self.assertEqual(err.exception.code, 2)

    def test_verify_follows_green_at_every_level(self):
        """AC3.
        Every shipped code level runs the verify gate immediately after green.
        """
        wf = kit.load()["workflows"]["code"]
        for level in wf["levels"]:
            with self.subTest(level=level):
                steps = list(kit.steps_at(wf, level))
                pos = [s["id"] for s in steps].index("green")
                self.assertEqual([(s["id"], s.get("check")) for s in steps[pos+1:pos+2]], [("verify", "verify")])

    def test_verify_discovery_and_notes(self):
        """AC3.
        Scripts run in priority order at the root and missing scripts leave a nonblocking note.
        """
        self.checks("verify")
        self.cli("validate")
        scripts = ["scripts/verify.py", "verify.py"]
        if os.name != "nt":
            scripts += ["scripts/verify.sh", "verify.sh"]
        for i, name in enumerate(scripts):
            code = ("import sys, pathlib\nassert sys.executable == %r and pathlib.Path('app.py').exists()\n"
                    "print('winner%d')\n" % (sys.executable, i)) if name.endswith(".py") else "echo winner%d\n" % i
            path = self.repo / name
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(code.encode())
        for i, name in enumerate(scripts + [None]):
            with self.subTest(script=name):
                out = self.cli("verify", "wf", *self.g.common("S"))
                self.assertEqual(kit.read_log(self.task)[-1]["check"], "verify")
                notes = self.cli("ready", "wf", *self.g.common("S")).partition("Notes:")[2]
                self.assertIn("winner%d" % i if name else "NO VERIFY", notes)
                if name:
                    (self.repo / name).unlink()
                else:
                    self.assertIn("NO VERIFY", out)

    def test_ready_requires_current_verify_or_reason(self):
        """AC3.
        Explicit commands override scripts, errors and stale results block, skips need a person.
        """
        self.checks("verify")
        self.begin()
        (self.tree / "verify.py").write_text("raise SystemExit(1)")
        self.task_cli("ready", "wf", rc=12)
        self.task_cli("verify", "wf", "--cmd", python("print('first'); print('final'); print()"))
        notes = self.task_cli("ready", "wf").partition("Notes:")[2]
        self.assertIn("final", notes)
        self.assertNotIn("first", notes)
        (self.tree / "new").touch()
        self.task_cli("ready", "wf", rc=12)
        self.task_cli("verify", "wf", "--cmd", FAIL, rc=12)
        self.task_cli("ready", "wf", rc=12)

        def timeout(cmd, workdir, log, limit, *args):
            log.write_text("")
            return "timeout"

        with patch.object(kit, "run_shell", side_effect=timeout):
            self.task_cli("verify", "wf", "--cmd", OK, rc=12)
        self.assertEqual(kit.read_log(self.task)[-1]["status"], "fail")
        self.task_cli("ready", "wf", rc=12)
        self.task_cli("log", "--workflow", "wf", "--step", "verify", "--status", "skip", "--reason", "offline")
        self.task_cli("ready", "wf", rc=11)

    def test_a_skip_covers_only_the_files_of_that_moment(self):
        """Bug: a skipped lint or verify stayed skipped after more files changed."""
        self.checks("lint", "verify")
        self.begin()
        for step in ("lint", "verify"):
            with self.subTest(step=step):
                self.checks(step)
                self.task_cli("log", "--workflow", "wf", "--step", step, "--status", "skip", "--reason", "offline")
                self.task_cli("ready", "wf", rc=11)
                (self.tree / ("after_%s.py" % step)).touch()
                self.assertIn("files changed", self.task_cli("ready", "wf", rc=12))

    def test_checks_replay_commands_and_default_to_full_for_mutation(self):
        """AC4.
        A missing full command prevents even lint, then all four commands replay in order.
        """
        order = ["lint", "green", "verify", "mutation"]
        self.checks(*order)
        self.begin()
        self.task_cli("checks", "wf", "--lint-cmd", OK, rc=2)
        self.assertFalse([e for e in kit.read_log(self.task) if e.get("check")])
        cmds = [python("print('%s')" % name) for name in order]
        args = ["--lint-cmd", cmds[0], "--cmd", cmds[1], "--verify-cmd", cmds[2]]
        for extra in [args, ["--narrow", cmds[3]], []]:
            with self.subTest(extra=extra):
                start = len(kit.read_log(self.task))
                self.task_cli("checks", "wf", *extra)
                entries = kit.read_log(self.task)[start:]
                self.assertEqual([e.get("check") for e in entries], order)
                self.assertEqual([e.get("cmd") for e in entries], cmds[:3] + [cmds[1]] if extra == args else cmds)

    def test_checks_stop_at_first_failure(self):
        """AC4.
        Each failing gate is named and prevents every later gate from running.
        """
        order = ["lint", "green", "verify", "mutation"]
        self.checks(*order)
        for i, name in enumerate(order):
            with self.subTest(name=name):
                start = len(kit.read_log(self.task))
                args = [v for j, flag in enumerate(["--lint-cmd", "--cmd", "--verify-cmd", "--narrow"])
                        for v in (flag, FAIL if i == j else OK)]
                out = self.cli("checks", "wf", *self.g.common("S"), *args, rc=12)
                self.assertIn(name, out.lower())
                self.assertEqual([e.get("check") for e in kit.read_log(self.task)[start:]], order[:i+1])

    def test_level_without_green_needs_no_full_command(self):
        """AC4.
        Only steps enabled at the saved level run.
        """
        self.g.edit(WF, steps=[dict(id="green", check="green", lead="test", levels=["L"]),
                               dict(id="lint", check="lint", lead="lint")])
        self.begin()
        self.task_cli("checks", "wf", "--lint-cmd", OK)
        self.assertEqual([e["check"] for e in kit.read_log(self.task) if e.get("check")], ["lint"])

    def test_lint_and_mutate_use_saved_base_unless_overridden(self):
        """AC2.
        Committed edits remain visible against the saved base and disappear against HEAD.
        """
        self.checks("lint", "mutation")
        self.begin()
        (self.tree / "app.py").write_text("x = 2 > 1\n")
        git(self.tree, "commit", "-qam", "comparison")
        for extra, count in [([], 1), (["--base", "HEAD"], 0)]:
            with self.subTest(extra=extra):
                cmd = python("import sys; assert len(sys.argv) == %d" % (count + 1)) + " {files}"
                self.task_cli("lint", "wf", "--cmd", cmd, *extra)
                self.task_cli("mutate", "wf", "--cmd", OK, *extra, rc=12 if count else 0)
                self.assertEqual(bool(kit.read_log(self.task)[-1]["ran"]), bool(count))

    def approved_tree(self):
        self.checks("green")
        self.begin()
        (self.tree / "app.py").write_bytes(b"x = 2\n")
        (self.tree / "a new.bin").write_bytes(b"\x00\xff")
        self.task_cli("check", "wf", "green", "--cmd", OK)
        self.task_cli("ready", "wf")

    def test_bring_back_stages_entire_delta_excluding_task(self):
        """AC5.
        A person decision permits staged, committed, deleted and new binary edits without a commit.
        """
        (self.repo / "windows").write_bytes(b"old\r\n")
        git(self.repo, "add", "windows")
        git(self.repo, "commit", "-qm", "endings")
        head = git(self.repo, "rev-parse", "HEAD")
        self.checks("green")
        self.g.edit(WF, auto_merge=["L"])
        self.task = self.tree / "task"
        self.begin()
        (self.task / "private").touch()
        (self.tree / "app.py").write_bytes(b"x = 2\r\n")
        git(self.tree, "commit", "-qam", "committed")
        (self.tree / "windows").write_bytes(b"new\n")
        git(self.tree, "add", "windows")
        (self.tree / "tests/test_old.py").unlink()
        (self.tree / "new.bin").write_bytes(b"\x00\xff")
        self.task_cli("check", "wf", "green", "--cmd", OK)
        self.task_cli("ready", "wf", rc=11)
        self.g.put("unrelated", "keep")
        self.task_cli("bring-back", rc=11)
        out = self.task_cli("bring-back", "--approved")
        for name in ("app.py", "windows", "new.bin"):
            self.assertEqual((self.repo / name).read_bytes(), (self.tree / name).read_bytes())
        for name in ("windows", "app.py"):
            self.assertIn(name, out)
        self.assertFalse((self.repo / "tests/test_old.py").exists())
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), head)
        self.assertEqual(git(self.repo, "diff", "--cached", "--name-only").splitlines(),
                         ["app.py", "new.bin", "tests/test_old.py", "windows"])
        self.assertEqual(git(self.repo, "diff"), "")
        self.assertEqual(git(self.repo, "status", "--porcelain", "--", "unrelated"), "?? unrelated")
        self.assertFalse((self.repo / "task").exists())

    def test_bring_back_requires_latest_ready_for_same_files(self):
        """AC5.
        Absent, stale or superseded approval leaves the checkout intact.
        """
        self.checks("green")
        self.begin()
        before = snapshot(self.repo)
        path = self.tree / "new"
        path.write_bytes(b"one")
        self.task_cli("bring-back", rc=12)
        self.assertEqual(snapshot(self.repo), before)
        self.task_cli("check", "wf", "green", "--cmd", OK)
        self.task_cli("ready", "wf")
        path.write_bytes(b"two")
        self.task_cli("bring-back", rc=12)
        self.assertEqual(snapshot(self.repo), before)
        path.write_bytes(b"one")
        self.task_cli("check", "wf", "green", "--cmd", FAIL, rc=12)
        self.task_cli("ready", "wf", rc=12)
        self.task_cli("bring-back", rc=12)
        self.assertEqual(snapshot(self.repo), before)

    def test_conflicts_never_partially_apply(self):
        """AC5.
        Overlap in untracked files, workdir, index or committed context preserves all bytes and refs.
        """
        self.approved_tree()
        binary = self.repo / "a new.bin"
        binary.write_bytes(b"mine")
        for state in ("untracked", "dirty", "staged", "committed"):
            with self.subTest(state=state):
                if state == "dirty":
                    binary.unlink()
                    self.g.put("app.py", "mine")
                elif state == "staged":
                    git(self.repo, "add", "app.py")
                elif state == "committed":
                    git(self.repo, "commit", "-qm", "conflict")
                before = snapshot(self.repo)
                self.task_cli("bring-back", rc=12)
                self.assertEqual(snapshot(self.repo), before)

    def test_cleanup_requires_all_bytes_and_deletions_then_keeps_report(self):
        """AC6.
        Partial copies and missed deletions block removal until every file matches the checkout.
        """
        self.approved_tree()
        (self.tree / "tests/test_old.py").unlink()
        self.g.put("unrelated", "keep")
        (self.repo / "app.py").write_bytes(b"x = 2\n")
        (self.repo / "a new.bin").write_bytes(b"\x00\xfe")
        before = snapshot(self.repo), snapshot(self.tree)
        out = self.task_cli("cleanup", rc=12)
        for name in ("a new.bin", "test_old.py"):
            self.assertIn(name, out)
        self.assertEqual((snapshot(self.repo), snapshot(self.tree)), before)
        (self.repo / "a new.bin").write_bytes(b"\x00\xff")
        (self.repo / "tests/test_old.py").unlink()
        files, index = snapshot(self.repo)[:2]
        log = kit.read_log(self.task)
        self.task_cli("cleanup")
        self.assertFalse(self.tree.exists())
        self.assertEqual(git(self.repo, "branch", "--list", "topic/one"), "")
        self.assertEqual(snapshot(self.repo)[:2], (files, index))
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), self.g.base)
        self.assertTrue(self.task.is_dir())
        self.assertEqual(kit.read_log(self.task)[:len(log)], log)
        self.task_cli("report")

    def test_cleanup_needs_another_ref_and_clean_tree(self):
        """AC6.
        An unshared commit is unsafe and even a reachable commit cannot protect uncommitted work.
        """
        for ref in ("refs/heads/saved", "refs/remotes/origin/saved"):
            with self.subTest(ref=ref):
                self.task = self.repo.parent / ref.split("/")[1]
                self.begin()
                (self.tree / "app.py").write_text(ref)
                git(self.tree, "commit", "-qam", "unique")
                tip = git(self.tree, "rev-parse", "HEAD")
                self.assertIn("app.py", self.task_cli("cleanup", rc=12))
                git(self.repo, "update-ref", ref, tip)
                extra = self.tree / "precious"
                extra.write_bytes(b"only copy")
                before = snapshot(self.tree)
                self.assertIn("precious", self.task_cli("cleanup", rc=12))
                self.assertEqual(snapshot(self.tree), before)
                extra.unlink()
                self.task_cli("cleanup")
                self.assertFalse(self.tree.exists())
                self.assertEqual(git(self.repo, "rev-parse", ref), tip)
                self.assertEqual(git(self.repo, "rev-parse", "HEAD"), self.g.base)

    def test_cleanup_protects_nested_task(self):
        """AC6.
        A task inside the worktree must survive even when HEAD is shared.
        """
        self.task = self.tree / "task"
        self.begin()
        before = snapshot(self.tree)
        self.task_cli("cleanup", rc=12)
        self.assertEqual(snapshot(self.tree), before)

    def test_cleanup_rejects_main_checkout(self):
        """AC6.
        A main checkout replacing the saved linked worktree must survive.
        """
        self.begin()
        git(self.repo, "worktree", "move", str(self.tree), str(self.repo.parent / "moved"))
        git(self.repo, "clone", "-q", ".", str(self.tree))
        before = snapshot(self.repo), snapshot(self.tree)
        self.task_cli("cleanup", rc=2)
        self.assertEqual((snapshot(self.repo), snapshot(self.tree)), before)

    def test_commands_on_a_task_without_a_worktree_say_why(self):
        """Mutant: without these checks the commands end in a Python error."""
        for cmd in ("bring-back", "cleanup"):
            self.assertIn("kit.py start", self.task_cli(cmd, rc=2))
        self.begin()
        git(self.repo, "worktree", "move", str(self.tree), str(self.repo.parent / "moved"))
        for cmd in ("bring-back", "cleanup"):
            self.assertIn("is gone", self.task_cli(cmd, rc=2))
        git(self.repo, "worktree", "move", str(self.repo.parent / "moved"), str(self.tree))
        kit.save_start(self.task, repo=str(self.g.kit))
        for cmd in ("bring-back", "cleanup"):
            self.assertIn("checkout %s is gone" % self.g.kit, self.task_cli(cmd, rc=2))

    def test_start_says_what_is_wrong(self):
        """Mutant: without the check Git fails a moment later, with a message that does not help."""
        self.assertIn("is not a git repo", self.start(repo=self.g.kit, rc=2))
        self.assertIn("branch topic/old exists", (git(self.repo, "branch", "topic/old"), self.start(name="topic/old", rc=2))[1])

    def test_start_again_does_not_forget_a_live_worktree(self):
        """Bug: a second start for the same task folder would leave the first worktree without its clean-up."""
        self.begin()
        self.start("--task-dir", self.task, name="topic/two", rc=2)
        self.task_cli("cleanup")
        self.start("--task-dir", self.task, name="topic/two")

    @unittest.skipIf(os.name == "nt", "no executable bit on Windows")
    def test_cleanup_sees_a_lost_executable_bit(self):
        """AC6. Same bytes, but the change was the mode: that is work too."""
        self.begin()
        (self.tree / "app.py").chmod(0o755)
        self.assertIn("app.py", self.task_cli("cleanup", rc=12))

    def test_cleanup_refuses_a_worktree_switched_to_another_branch(self):
        """AC6. The branch it would delete is not the one that was checked."""
        self.begin()
        git(self.tree, "switch", "-qc", "other")
        self.assertIn("other", self.task_cli("cleanup", rc=12))
        self.assertTrue(self.tree.exists())

    def refuses_cleanup(self, name):
        before = snapshot(self.repo), snapshot(self.tree)
        self.assertIn(name, self.task_cli("cleanup", rc=12))
        self.assertEqual((snapshot(self.repo), snapshot(self.tree)), before)

    def test_cleanup_sees_work_that_is_only_staged_or_only_committed(self):
        """Bug: with the file on disk back at the base, cleanup saw no change and deleted the only copy."""
        self.begin()
        app = self.tree / "app.py"
        old = app.read_bytes()
        app.write_bytes(b"staged\n")
        git(self.tree, "add", "app.py")
        app.write_bytes(old)
        self.refuses_cleanup("app.py")
        git(self.tree, "commit", "-qm", "only here")
        self.refuses_cleanup("app.py")
        git(self.repo, "branch", "saved", "topic/one")
        git(self.tree, "checkout", "-q", "--", "app.py")
        self.task_cli("cleanup")

    def test_cleanup_names_ignored_files_before_they_are_gone(self):
        """Bug: a local settings file or database that Git ignores was deleted first and mentioned afterwards."""
        (self.repo / ".gitignore").write_text("*.env\n__pycache__/\nbuild/\n")
        git(self.repo, "add", ".gitignore")
        git(self.repo, "commit", "-qm", "ignore")
        self.begin()
        for name in ("__pycache__/a.pyc", "same.env", "local.env", "build/x"):
            (self.tree / name).parent.mkdir(exist_ok=True)
            (self.tree / name).write_text("only copy")
        (self.repo / "same.env").write_text("only copy")
        out = self.task_cli("cleanup", rc=12)
        self.assertIn("local.env", out)
        self.assertIn("build/ (1 file)", out)
        self.assertNotIn("same.env", out)
        self.assertNotIn("__pycache__", out)
        self.assertTrue((self.tree / "local.env").exists())
        self.task_cli("cleanup", "--drop-ignored")
        self.assertFalse(self.tree.exists())

    def test_bring_back_puts_everything_back_when_it_fails_half_way(self):
        """Bug: an error after the first written file left the checkout half changed."""
        self.approved_tree()
        self.g.put("unrelated", "keep")
        before, real = snapshot(self.repo), kit.git_bytes

        def fails(root, *args, **kw):
            if args[0] == "apply" and "--check" not in args:
                (self.repo / "app.py").write_bytes(b"x = 2\n")
                (self.repo / "a new.bin").write_bytes(b"\x00")
                raise kit.KitError("disk full")
            return real(root, *args, **kw)

        self.task_cli("bring-back", rc=11)
        with patch.object(kit, "git_bytes", side_effect=fails):
            self.assertIn("disk full", self.task_cli("bring-back", "--approved", rc=12))
        self.assertEqual(snapshot(self.repo), before)

    def test_a_failed_bring_back_keeps_what_the_user_saved_meanwhile(self):
        """Bug: putting the files back also overwrote a file the user saved after the check, and left new folders behind."""
        self.checks("green")
        self.begin()
        for name in ("app.py", "deep/er/new.txt", "new.txt"):
            (self.tree / name).parent.mkdir(parents=True, exist_ok=True)
            (self.tree / name).write_bytes(b"approved\n")
        self.task_cli("check", "wf", "green", "--cmd", OK)
        self.task_cli("ready", "wf")
        real = kit.git_bytes

        def fails(root, *args, **kw):
            if args[0] == "apply" and "--check" not in args:
                (self.repo / "app.py").write_bytes(b"typed by the user\n")
                (self.repo / "new.txt").write_bytes(b"")
                (self.repo / "deep/er").mkdir(parents=True)
                (self.repo / "deep/er/new.txt").write_bytes(b"appro")
                raise kit.KitError("app.py: does not match index")
            return real(root, *args, **kw)

        with patch.object(kit, "git_bytes", side_effect=fails):
            out = self.task_cli("bring-back", rc=12)
        self.assertEqual((self.repo / "app.py").read_bytes(), b"typed by the user\n")
        self.assertTrue((self.repo / "new.txt").exists())
        self.assertFalse((self.repo / "deep").exists())
        self.assertRegex(out, r"look at these yourself: app\.py, new\.txt")

    def test_bring_back_refuses_a_change_made_while_it_reads(self):
        """Bug: an edit between the check of the files and the patch was staged without approval."""
        self.approved_tree()
        before, real = snapshot(self.repo), kit.git_bytes

        def edits(root, *args, **kw):
            if args[0] == "read-tree":
                (self.tree / "app.py").write_bytes(b"x = 3\n")
            return real(root, *args, **kw)

        with patch.object(kit, "git_bytes", side_effect=edits):
            self.task_cli("bring-back", rc=12)
        self.assertEqual(snapshot(self.repo), before)

    @unittest.skipIf(os.name == "nt", "needs an executable bit and symbolic links")
    def test_mode_and_type_are_part_of_what_was_approved(self):
        """Bug: after 'ready', chmod +x or a link with the same text as the file still counted as approved."""
        self.approved_tree()
        app = self.tree / "app.py"
        app.chmod(0o755)
        self.task_cli("bring-back", rc=12)
        app.unlink()
        app.symlink_to("x = 2\n")
        self.task_cli("bring-back", rc=12)

    def test_a_new_start_inherits_no_approval_and_no_command(self):
        """Bug: with a reused task folder the old 'ready' and the old test command counted for the new branch."""
        self.approved_tree()
        self.task_cli("checks", "wf", "--cmd", OK)
        self.task_cli("ready", "wf")
        self.task_cli("bring-back")
        self.task_cli("cleanup")
        git(self.repo, "reset", "-q", "--hard")
        self.begin()
        (self.tree / "app.py").write_bytes(b"x = 2\n")
        (self.tree / "a new.bin").write_bytes(b"\x00\xff")
        self.task_cli("bring-back", rc=12)
        self.assertIn("--cmd", self.task_cli("checks", "wf", rc=2))
        self.task_cli("ready", "wf", rc=12)
        self.assertIn("|", self.task_cli("report"))

    def test_a_ready_that_ends_in_an_error_takes_the_approval_back(self):
        """Bug: 'ready' with a mistyped level stopped with an error and left the earlier approval standing."""
        self.approved_tree()
        self.task_cli("ready", "wf", "--level", "typo", rc=2)
        self.task_cli("bring-back", rc=12)
        self.task_cli("ready", "wf")
        with patch.object(kit, "load", side_effect=kit.KitError("broken config")):
            self.task_cli("ready", "wf", rc=2)
        self.task_cli("bring-back", rc=12)
        self.task_cli("ready", "wf")
        self.task_cli("bring-back")

    def test_bring_back_asks_before_it_joins_uncommitted_work(self):
        """Bug: with other work uncommitted in the checkout (another workflow may be running) the change was staged without asking."""
        def edit():
            (self.repo / "tests/test_old.py").write_bytes(b"theirs\n")

        def new_file():
            self.g.put("their notes.txt", "x")

        def staged():
            self.g.put("staged.txt", "x")
            git(self.repo, "add", "staged.txt")
        self.approved_tree()
        for name, change in (("tests/test_old.py", edit), ("their notes.txt", new_file), ("staged.txt", staged)):
            with self.subTest(name):
                change()
                before = snapshot(self.repo)
                out = self.task_cli("bring-back", "--approved", rc=11)  # a yes to something else, or to nothing, does not count
                self.assertIn(name, out)
                self.assertIn("--approved", out)
                self.assertEqual(snapshot(self.repo), before)
        self.task_cli("bring-back", rc=11)
        self.task_cli("bring-back", "--approved")
        self.assertEqual((self.repo / "app.py").read_bytes(), b"x = 2\n")
        self.assertEqual((self.repo / "tests/test_old.py").read_bytes(), b"theirs\n")

    def test_bring_back_asks_again_when_the_same_file_was_edited_again(self):
        """Bug: a yes must not cover what another workflow writes after the question, even in a file already listed."""
        self.approved_tree()
        self.g.put("theirs.txt", "one")
        self.task_cli("bring-back", rc=11)
        self.g.put("theirs.txt", "two")
        self.task_cli("bring-back", "--approved", rc=11)
        self.task_cli("bring-back", "--approved")

    def test_bring_back_asks_again_when_only_the_staged_part_changed(self):
        """Bug: 'git add -p' by another workflow after the question left status, size and time as they were, so the old yes still counted."""
        self.approved_tree()
        old = self.repo / "tests/test_old.py"
        old.write_bytes(b"one\n")
        git(self.repo, "add", "tests/test_old.py")
        old.write_bytes(b"both\n")
        self.task_cli("bring-back", rc=11)
        blob = subprocess.check_output(["git", "-C", str(self.repo), "hash-object", "-w", "--stdin"], input=b"two\n").decode().strip()
        git(self.repo, "update-index", "--cacheinfo", "100644,%s,tests/test_old.py" % blob)
        before = snapshot(self.repo)
        self.task_cli("bring-back", "--approved", rc=11)
        self.assertEqual(snapshot(self.repo), before)

    def test_bring_back_asks_again_when_an_edit_kept_size_and_time(self):
        """Bug: an edit of the same size with its old time put back was covered by the earlier yes."""
        self.approved_tree()
        self.g.put("theirs.txt", "one")
        at = (self.repo / "theirs.txt").stat()
        self.task_cli("bring-back", rc=11)
        self.g.put("theirs.txt", "two")
        os.utime(self.repo / "theirs.txt", ns=(at.st_atime_ns, at.st_mtime_ns))
        self.task_cli("bring-back", "--approved", rc=11)

    def test_bring_back_asks_again_when_more_commits_count_as_unpushed(self):
        """Bug: a remote branch that went away after the question made commits unpushed, and the earlier yes covered them unseen."""
        git(self.repo, "remote", "add", "origin", str(self.repo.parent / "gone.git"))
        git(self.repo, "update-ref", "refs/remotes/origin/work", "HEAD")
        self.approved_tree()
        self.g.put("theirs.txt", "x")
        self.assertNotIn("not pushed", self.task_cli("bring-back", rc=11).split("- ", 1)[1])
        git(self.repo, "update-ref", "-d", "refs/remotes/origin/work")
        self.assertIn("- not pushed: ", self.task_cli("bring-back", "--approved", rc=11))

    def test_bring_back_asks_again_when_a_repo_inside_changed(self):
        """Bug: the checkout shows a changed submodule, or a new repo inside it, as one line, so further edits in there kept the earlier yes."""
        sub_src = self.repo.parent / "sub_src"
        for path in (sub_src, self.repo / "new repo"):  # the second one has no commit
            path.mkdir()
            git(path, "init", "-q")
            (path / "s.py").write_bytes(b"x = 1\n")
        git(sub_src, "add", "s.py")
        git(sub_src, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "sub")
        git(self.repo, "-c", "protocol.file.allow=always", "submodule", "-q", "add", str(sub_src), "sub")
        git(self.repo, "commit", "-qm", "sub")
        self.approved_tree()
        for name in ("sub/s.py", "new repo/s.py"):
            with self.subTest(name):
                (self.repo / name).write_bytes(b"x = 2\n")
                self.task_cli("bring-back", rc=11)
                (self.repo / name).write_bytes(b"x = 3\n")
                self.task_cli("bring-back", "--approved", rc=11)
        self.task_cli("bring-back", "--approved")

    @unittest.skipIf(os.name == "nt", "needs symbolic links")
    def test_a_link_to_a_repo_is_only_a_link(self):
        """Bug: a link to another repo was followed: work over there took the yes back, and links to the checkout itself were read in circles."""
        other = self.repo.parent / "other"
        other.mkdir()
        git(other, "init", "-q")
        self.approved_tree()
        (self.repo / "link").symlink_to(other)
        self.task_cli("bring-back", rc=11)
        (other / "elsewhere.txt").write_bytes(b"x")
        self.task_cli("bring-back", "--approved")

    def test_bring_back_asks_when_the_checkout_has_unpushed_commits(self):
        """Bug: commits that no remote has may belong to a workflow under way; pushed ones, or a repo without a remote, need no question."""
        remote = self.repo.parent / "remote.git"
        subprocess.check_call(["git", "init", "-q", "--bare", str(remote)])
        git(self.repo, "remote", "add", "origin", str(remote))
        git(self.repo, "push", "-q", "origin", "HEAD")
        self.approved_tree()
        self.g.put("theirs.txt", "x")
        git(self.repo, "add", "theirs.txt")
        git(self.repo, "commit", "-qm", "their half-done work")
        before = snapshot(self.repo)
        self.assertIn("their half-done work", self.task_cli("bring-back", rc=11))
        self.assertEqual(snapshot(self.repo), before)
        git(self.repo, "push", "-q", "origin", "HEAD")
        self.task_cli("bring-back")

    def test_a_yes_does_not_open_a_real_block(self):
        """Bug: --approved is for the question only; an overlapping uncommitted file stays blocked."""
        self.approved_tree()
        (self.repo / "app.py").write_bytes(b"theirs\n")
        before = snapshot(self.repo)
        for args in ((), ("--approved",)):
            self.task_cli("bring-back", *args, rc=12)
        self.assertEqual(snapshot(self.repo), before)

    def test_bring_back_does_not_half_apply_on_untracked_path_collision(self):
        """AC5: bring-back must exit 12 and leave R unchanged when the change does not apply."""
        self.checks("green")
        self.begin()
        (self.tree / "app.py").write_bytes(b"x = 2\n")
        (self.tree / "sub").mkdir()
        (self.tree / "sub/new.txt").write_bytes(b"hello\n")
        self.task_cli("check", "wf", "green", "--cmd", OK)
        self.task_cli("ready", "wf")
        (self.repo / "sub").write_bytes(b"user file\n")
        before = snapshot(self.repo)
        self.task_cli("bring-back", rc=11)
        self.task_cli("bring-back", "--approved", rc=12)
        self.assertEqual(snapshot(self.repo), before)

    def test_cleanup_refuses_staged_uncommitted_change(self):
        """AC6: cleanup must exit 12 and remove nothing when the worktree has staged uncommitted work."""
        self.begin()
        staged = self.tree / "staged_only.py"
        staged.write_bytes(b"precious = 1\n")
        git(self.tree, "add", "staged_only.py")
        staged.unlink()
        before = snapshot(self.repo), snapshot(self.tree)
        out = self.task_cli("cleanup", rc=12)
        self.assertIn("staged_only.py", out)
        self.assertTrue(self.tree.exists())
        self.assertEqual((snapshot(self.repo), snapshot(self.tree)), before)

    def test_cleanup_refuses_untracked_file_inside_submodule(self):
        """AC6: cleanup must exit 12 and remove nothing when a submodule in the worktree has uncommitted files."""
        sub_src = self.repo.parent / "sub_src"
        sub_src.mkdir()
        git(sub_src, "init", "-q")
        (sub_src / "s.txt").write_text("sub1\n")
        git(sub_src, "add", "s.txt")
        git(sub_src, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "sub init")
        git(self.repo, "-c", "protocol.file.allow=always", "submodule", "-q", "add", str(sub_src), "sub")
        git(self.repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "add sub")
        self.begin()
        git(self.tree, "-c", "protocol.file.allow=always", "submodule", "-q", "update", "--init")
        (self.tree / "sub/untracked.txt").write_text("precious\n")
        self.task_cli("cleanup", rc=12)
        self.assertTrue((self.tree / "sub/untracked.txt").is_file())

    @unittest.skipIf(os.name == "nt", "no executable bit on Windows")
    def test_verify_and_bring_back_reject_mode_change_after_check(self):
        """AC3, AC5: ready and bring-back must exit 12 when a file's executable bit changes after verify/ready."""
        self.checks("verify")
        self.begin()
        app = self.tree / "app.py"
        app.write_bytes(b"x = 2\n")
        self.task_cli("verify", "wf", "--cmd", OK)
        self.task_cli("ready", "wf")
        app.chmod(0o755)
        self.task_cli("ready", "wf", rc=12)
        before = snapshot(self.repo)
        self.task_cli("bring-back", rc=12)
        self.assertEqual(snapshot(self.repo), before)

    def test_bring_back_handles_directory_replaced_by_file(self):
        """AC5: bring-back must copy and stage a change that deletes a directory's file and replaces the directory with a file."""
        self.checks("green")
        self.begin()
        (self.tree / "tests/test_old.py").unlink()
        (self.tree / "tests").rmdir()
        (self.tree / "tests").write_bytes(b"now a file\n")
        self.task_cli("check", "wf", "green", "--cmd", OK)
        self.task_cli("ready", "wf")
        self.task_cli("bring-back", rc=0)
        self.assertTrue((self.repo / "tests").is_file())
        self.assertEqual((self.repo / "tests").read_bytes(), b"now a file\n")
        self.assertEqual(git(self.repo, "diff", "--cached", "--name-only").splitlines(), ["tests", "tests/test_old.py"])

    @unittest.skipIf(os.name == "nt", "symbolic links need extra permissions on Windows")
    def test_bring_back_handles_directory_replaced_by_symlink(self):
        """AC5: bring-back must copy and stage a change that replaces a tracked directory with a symlink."""
        self.checks("green")
        self.begin()
        (self.tree / "tests/test_old.py").unlink()
        (self.tree / "tests").rmdir()
        (self.tree / "tests").symlink_to("app.py")
        self.task_cli("check", "wf", "green", "--cmd", OK)
        self.task_cli("ready", "wf")
        self.task_cli("bring-back", rc=0)
        self.assertTrue((self.repo / "tests").is_symlink())
        self.assertEqual(os.readlink(self.repo / "tests"), "app.py")

    def test_bring_back_removes_new_directories_when_apply_fails_half_way(self):
        """AC5: bring-back must exit 12 and leave R unchanged (including no leftover new directories) when apply fails."""
        self.checks("green")
        self.begin()
        (self.tree / "aaa_dir/sub").mkdir(parents=True)
        (self.tree / "aaa_dir/sub/new.py").write_bytes(b"x = 2\n")
        (self.tree / "zsub").mkdir()
        (self.tree / "zsub/new.txt").write_bytes(b"hello\n")
        self.task_cli("check", "wf", "green", "--cmd", OK)
        self.task_cli("ready", "wf")
        (self.repo / "zsub").write_bytes(b"user file\n")
        before = snapshot(self.repo)
        self.task_cli("bring-back", rc=11)
        self.task_cli("bring-back", "--approved", rc=12)
        self.assertEqual(snapshot(self.repo), before)
        self.assertFalse((self.repo / "aaa_dir").exists())

    def test_cleanup_allows_clean_submodule_with_python_cache(self):
        """AC6: cleanup must remove a clean worktree when its submodule only has ignored cache files like __pycache__."""
        sub_src = self.repo.parent / "sub_src"
        sub_src.mkdir()
        git(sub_src, "init", "-q")
        (sub_src / ".gitignore").write_text("__pycache__/\n")
        (sub_src / "s.py").write_text("x = 1\n")
        git(sub_src, "add", ".gitignore", "s.py")
        git(sub_src, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "sub init")
        git(self.repo, "-c", "protocol.file.allow=always", "submodule", "-q", "add", str(sub_src), "sub")
        git(self.repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "add sub")
        self.begin()
        git(self.tree, "-c", "protocol.file.allow=always", "submodule", "-q", "update", "--init")
        (self.tree / "sub/__pycache__").mkdir()
        (self.tree / "sub/__pycache__/s.cpython-314.pyc").write_bytes(b"\x00\x01")
        self.task_cli("cleanup", rc=0)
        self.assertFalse(self.tree.exists())

    def test_bring_back_handles_file_replaced_by_directory(self):
        """AC5: bring-back must copy and stage a change that replaces a tracked file with a directory."""
        self.checks("green")
        self.begin()
        (self.tree / "app.py").unlink()
        (self.tree / "app.py").mkdir()
        (self.tree / "app.py/mod.py").write_bytes(b"x = 2\n")
        self.task_cli("check", "wf", "green", "--cmd", OK)
        self.task_cli("ready", "wf")
        self.task_cli("bring-back", rc=0)
        self.assertTrue((self.repo / "app.py/mod.py").is_file())
        self.assertEqual((self.repo / "app.py/mod.py").read_bytes(), b"x = 2\n")

    def test_cleanup_refuses_submodule_with_unpushed_local_branch(self):
        """AC6: cleanup must exit 12 and remove nothing when a submodule has an unpushed local branch that exists only in the worktree."""
        sub_src = self.repo.parent / "sub_src"
        sub_src.mkdir()
        git(sub_src, "init", "-q")
        (sub_src / "s.py").write_text("x = 1\n")
        git(sub_src, "add", "s.py")
        git(sub_src, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "sub init")
        git(self.repo, "-c", "protocol.file.allow=always", "submodule", "-q", "add", str(sub_src), "sub")
        git(self.repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "add sub")
        self.begin()
        git(self.tree, "-c", "protocol.file.allow=always", "submodule", "-q", "update", "--init")
        sub_wt = self.tree / "sub"
        git(sub_wt, "checkout", "-q", "-b", "wip")
        (sub_wt / "s.py").write_text("x = 999\n")
        git(sub_wt, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "wip commit")
        wip_sha = git(sub_wt, "rev-parse", "HEAD").strip()
        git(sub_wt, "checkout", "-q", "--detach", "HEAD~1")
        out = self.task_cli("cleanup", rc=12)
        self.assertIn("sub", out)
        self.assertTrue(self.tree.exists())
        chk = subprocess.run(["git", "-C", str(sub_wt), "cat-file", "-t", wip_sha], capture_output=True, text=True)
        self.assertEqual(chk.returncode, 0)

    @unittest.skipIf(os.name == "nt", "symbolic links need extra permissions on Windows")
    def test_failed_bring_back_preserves_user_file_when_worktree_has_symlink(self):
        """AC5: undo_apply must not delete a regular file the user saved in R when the worktree has a symlink to a file whose content starts with the same bytes."""
        self.checks("green")
        self.begin()
        (self.tree / "big.txt").write_bytes(b"hello world\n")
        (self.tree / "foo").symlink_to("big.txt")
        self.task_cli("check", "wf", "green", "--cmd", OK)
        self.task_cli("ready", "wf")
        real = kit.git_bytes

        def race(root, *args, **kw):
            if args[0] == "apply" and "--check" not in args:
                (self.repo / "foo").write_bytes(b"hello")
            return real(root, *args, **kw)

        with patch.object(kit, "git_bytes", side_effect=race):
            out = self.task_cli("bring-back", rc=12)
        self.assertTrue((self.repo / "foo").is_file() and not (self.repo / "foo").is_symlink())
        self.assertEqual((self.repo / "foo").read_bytes(), b"hello")
        self.assertIn("foo", out)

    def test_failed_bring_back_restores_a_file_that_became_a_folder(self):
        """Bug: the old file could not come back because the new folder still stood in its place."""
        self.checks("green")
        self.begin()
        (self.tree / "app.py").unlink()
        (self.tree / "app.py").mkdir()
        (self.tree / "app.py/mod.py").write_bytes(b"x = 2\n")
        (self.tree / "zsub").mkdir()
        (self.tree / "zsub/new.txt").write_bytes(b"hello\n")
        self.task_cli("check", "wf", "green", "--cmd", OK)
        self.task_cli("ready", "wf")
        (self.repo / "zsub").write_bytes(b"user file\n")
        before = snapshot(self.repo)
        self.task_cli("bring-back", rc=11)
        self.assertNotIn("look at these", self.task_cli("bring-back", "--approved", rc=12))
        self.assertEqual(snapshot(self.repo), before)


if __name__ == "__main__":
    unittest.main()
