import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]


class TaskflowTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.record = Path(directory.name) / "task.json"
        self.data = json.loads((ROOT / ".codex/examples/task.json").read_text())
        self.save()

    def save(self):
        self.record.write_text(json.dumps(self.data), encoding="utf-8")

    def cli(self, command, *args):
        return subprocess.run([sys.executable, "-B", str(ROOT / ".codex/tools/taskflow.py"),
                               command, str(self.record), *args], capture_output=True,
                              text=True, timeout=10)

    def plan(self):
        result = self.cli("plan")
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def handoff(self, token, worker="fixture", active=0, quota="available", extra=()):
        return self.cli("handoff", worker, "--plan-id", token, "--active", str(active), "--quota", quota, *extra)

    def test_resume_persistent_record(self):
        self.data["next"] = "Review diff and run tests"
        self.save()
        result = self.cli("resume")
        self.assertEqual(result.returncode, 0, result.stderr)
        resumed = json.loads(result.stdout)
        self.assertEqual(resumed["next"], "Review diff and run tests")
        self.assertEqual(resumed["id"], "sample")
        self.assertNotIn("children", resumed)

    def test_exact_plan_renders_only_one_worker(self):
        plan = self.plan()
        self.assertEqual(plan["child_count"], 2)
        result = self.handoff(plan["plan_id"])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("fixtures/sample.json", result.stdout)
        self.assertNotIn("test_taskflow", result.stdout)
        self.assertNotIn("tests/test_fixture.py", result.stdout)
        self.assertNotIn("synthetic-test-approval", result.stdout)

    def test_changed_goal_invalidates_plan(self):
        token = self.plan()["plan_id"]
        self.data["children"][0]["goal"] = "Broader replacement goal"
        self.save()
        self.assertIn("scope changed", self.handoff(token).stderr)

    def test_progress_update_does_not_change_scope(self):
        token = self.plan()["plan_id"]
        self.data["progress"] = "Tests running"
        self.save()
        self.assertEqual(token, self.plan()["plan_id"])

    def test_unknown_worker(self):
        token = self.plan()["plan_id"]
        self.assertIn("worker not in", self.handoff(token, worker="extra").stderr)

    def test_plan_shows_capacity_and_quota_without_launching(self):
        self.assertEqual(self.plan()["dispatch"]["status"], "needs_active_count")
        for active, quota, expected in (
            (1, "unknown", "within_standing_limit"),
            (2, "available", "needs_owner_approval"),
            (0, "exhausted", "pause_quota"),
        ):
            with self.subTest(active=active, quota=quota):
                result = self.cli("plan", "--active", str(active), "--quota", quota)
                self.assertEqual(result.returncode, 0, result.stderr)
                dispatch = json.loads(result.stdout)["dispatch"]
                self.assertEqual(dispatch["status"], expected)
                self.assertEqual(dispatch["projected_total"], active + 2)

    def test_three_concurrent_need_no_one_off_approval(self):
        result = self.handoff(self.plan()["plan_id"], active=1, quota="unknown")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_session_cap_requires_exact_owner_exception(self):
        token = self.plan()["plan_id"]
        self.assertIn("above the standing limit", self.handoff(token, active=2).stderr)
        ref = ("--approval-ref", "synthetic-test-approval")
        for total in ("3", "5"):
            self.assertIn("above the standing limit",
                          self.handoff(token, active=2, extra=(*ref, "--approved-total", total)).stderr)
        result = self.handoff(token, active=2, extra=(*ref, "--approved-total", "4"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("synthetic-test-approval", result.stdout)

    def test_platform_quota_blocks_even_an_approved_exception(self):
        result = self.handoff(self.plan()["plan_id"], active=2, quota="exhausted",
                              extra=("--approval-ref", "synthetic-test-approval", "--approved-total", "4"))
        self.assertIn("platform quota exhausted", result.stderr)
        self.assertEqual(result.stdout, "")

    def test_handoff_requires_current_capacity_and_quota_inputs(self):
        token = self.plan()["plan_id"]
        self.assertNotEqual(self.cli("handoff", "fixture", "--plan-id", token).returncode, 0)
        self.assertIn("nonnegative", self.handoff(token, active=-1).stderr)

    def test_parent_escape_rejected(self):
        for path in ("tools/edit.py", "../other", "/outside", "Fixtures/alt.json", "fixtures-old/x"):
            with self.subTest(path=path):
                self.data["children"][0]["write_paths"] = [path]
                self.save()
                self.assertNotEqual(self.cli("plan").returncode, 0)

    def test_nested_and_case_overlap_rejected(self):
        self.data["write_paths"].append("Fixtures")
        self.data["children"][1]["write_paths"] = ["Fixtures"]
        self.save()
        self.assertIn("scopes overlap", self.cli("plan").stderr)

    def test_recursion_rejected(self):
        self.data["children"][0]["children"] = []
        self.save()
        self.assertIn("recursive delegation", self.cli("plan").stderr)

    def test_leader_only_needs_no_children(self):
        del self.data["children"]
        self.save()
        self.assertEqual(self.plan()["child_count"], 0)
        self.assertEqual(self.cli("resume").returncode, 0)

    @unittest.skipUnless(shutil.which("git"), "Git required for workspace smoke test")
    def test_git_worktree_preserves_main_checkout(self):
        root = self.record.parent / "repo"
        root.mkdir()

        def git(*args):
            return subprocess.check_output(["git", "-C", str(root), *args], text=True,
                                           stderr=subprocess.STDOUT, timeout=10).strip()

        git("init", "-b", "main")
        source = root / "sample.txt"
        source.write_text("original", encoding="utf-8")
        git("add", "sample.txt")
        git("-c", "user.email=fixture@example.invalid", "-c", "user.name=Test",
            "-c", "commit.gpgsign=false", "commit", "-m", "Seed")
        base = git("rev-parse", "HEAD")
        work = root.parent / "topic"
        git("worktree", "add", "-b", "topic/fixture", str(work), base)
        (work / "sample.txt").write_text("changed", encoding="utf-8")
        self.assertEqual(source.read_text(encoding="utf-8"), "original")
        self.assertEqual(git("branch", "--show-current"), "main")
        self.assertEqual(git("status", "--porcelain"), "")
