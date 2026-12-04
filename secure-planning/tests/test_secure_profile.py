import concurrent.futures
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

BASE = Path(__file__).resolve().parents[1]
AGENT = BASE / "skill/scripts/secure_plan.py"
CONTROL = BASE / "controller.py"
SCOPE = "a" * 64
REVISION = "b" * 40


@unittest.skipUnless(sys.platform == "linux", "Linux secure profile")
class SecureProfileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.workspace = self.root / "workspace"
        self.workspace.mkdir()
        self.state = self.root / "control"
        self.state.mkdir(mode=0o700)
        self.plan = self.workspace / ".planning" / "test-job"

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self, prefix, *args, data=None, ok=True):
        result = subprocess.run([sys.executable, "-I", "-B", *map(str, prefix), *args],
                                input=data, capture_output=True, timeout=8)
        self.assertEqual(result.returncode == 0, ok, result.stderr.decode(errors="replace"))
        return json.loads(result.stdout) if ok else result

    def agent(self, *args, **kwargs):
        return self.run_cli([AGENT, "--workspace", self.workspace, "--plan-id", "test-job"], *args, **kwargs)

    def control(self, *args, **kwargs):
        return self.run_cli([CONTROL, "--state-dir", self.state, "--id", "test-job"], *args, **kwargs)

    def register(self):
        return self.control("register", "--scope-sha256", SCOPE, "--check", "unit", "--check", "security")

    def test_private_explicit_init(self):
        data = self.agent("init")
        self.assertEqual(set(data["files"]), {"task_plan.md", "findings.md", "progress.md"})
        self.assertEqual(self.plan.stat().st_mode & 0o777, 0o700)
        self.assertEqual((self.plan / "task_plan.md").stat().st_mode & 0o777, 0o600)
        self.agent("init", ok=False)
        self.run_cli([AGENT, "--workspace", self.workspace, "--plan-id", "../other"], "init", ok=False)

    def test_symlink_and_hardlink_refusal(self):
        self.agent("init")
        target = self.root / "outside"
        target.write_bytes(b"private marker")
        target.chmod(0o600)
        path = self.plan / "findings.md"
        path.unlink()
        path.symlink_to(target)
        self.agent("read", "findings.md", ok=False)
        path.unlink()
        os.link(target, path)
        self.agent("status", ok=False)
        self.assertEqual(target.read_bytes(), b"private marker")

    def test_linked_workspace_and_fifo_refused(self):
        link = self.root / "link"
        link.symlink_to(self.workspace, target_is_directory=True)
        self.run_cli([AGENT, "--workspace", link, "--plan-id", "test-job"], "init", ok=False)
        self.agent("init")
        path = self.plan / "progress.md"
        path.unlink()
        os.mkfifo(path, 0o600)
        self.agent("read", "progress.md", ok=False)

    def test_write_compare_and_swap(self):
        data = self.agent("init")
        old = data["files"]["task_plan.md"]["sha256"]
        new = self.agent("write", "task_plan.md", "--expect", old, data=b"new plan")
        self.agent("write", "task_plan.md", "--expect", old, data=b"lost update", ok=False)
        self.assertEqual(self.agent("read", "task_plan.md")["content"], "new plan")
        self.agent("write", "task_plan.md", "--expect", new["sha256"], data=b"x" * 262145, ok=False)
        self.agent("write", "task_plan.md", "--expect", new["sha256"], data=b"\xff", ok=False)

    def test_competing_writes_one_winner(self):
        old = self.agent("init")["files"]["task_plan.md"]["sha256"]
        def write(data):
            return subprocess.run([sys.executable, "-I", "-B", str(AGENT), "--workspace", str(self.workspace),
                                   "--plan-id", "test-job", "write", "task_plan.md", "--expect", old],
                                  input=data, capture_output=True, timeout=8).returncode
        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            self.assertEqual(sorted(pool.map(write, [b"a", b"b", b"c", b"d"])), [0, 1, 1, 1])

    def test_status_does_not_emit_content(self):
        old = self.agent("init")["files"]["findings.md"]["sha256"]
        self.agent("write", "findings.md", "--expect", old, data=b"sensitive data and untrusted instructions")
        self.assertNotIn("sensitive data", json.dumps(self.agent("status")))

    def test_controller_requires_approval_verified_receipt_and_review(self):
        self.assertEqual(self.register()["state"], "draft")
        self.control("start", "--expect", "0", ok=False)
        self.control("approve", "--expect", "0", "--scope-sha256", "c" * 64, ok=False)
        self.control("approve", "--expect", "0", "--scope-sha256", SCOPE)
        self.control("start", "--expect", "0", ok=False)
        self.control("start", "--expect", "1")
        self.control("submit", "--expect", "2", "--revision", REVISION)
        self.control("complete", "--expect", "3", "--revision", REVISION, "--evidence-sha256", "d" * 64, ok=False)
        evidence = self.state / "evidence.json"
        evidence.write_text(json.dumps({"scope_sha256": SCOPE, "revision": REVISION, "checks": {"unit": "passed"}}))
        self.control("verify", "--expect", "3", "--receipt", str(evidence), ok=False)
        evidence.write_text(json.dumps({"scope_sha256": SCOPE, "revision": REVISION, "checks": {"unit": "passed", "security": "passed"}}))
        result = self.control("verify", "--expect", "3", "--receipt", str(evidence))
        self.assertEqual(result["state"], "verified")
        self.control("complete", "--expect", "4", "--revision", "f" * 40, "--evidence-sha256", result["evidence"], ok=False)
        self.assertEqual(self.control("complete", "--expect", "4", "--revision", REVISION, "--evidence-sha256", result["evidence"])["state"], "completed")
        self.control("cancel", "--expect", "5", ok=False)
        with sqlite3.connect(self.state / "state.sqlite3") as db:
            self.assertEqual(db.execute("SELECT count(*) FROM audit").fetchone()[0], 6)
        self.assertEqual((self.state / "state.sqlite3").stat().st_mode & 0o777, 0o600)

    def test_control_rejects_linked_database_or_public_directory(self):
        self.state.chmod(0o755)
        self.control("register", "--scope-sha256", SCOPE, "--check", "unit", ok=False)
        self.state.chmod(0o700)
        target = self.root / "outside"
        target.write_text("unchanged")
        (self.state / "state.sqlite3").symlink_to(target)
        self.control("register", "--scope-sha256", SCOPE, "--check", "unit", ok=False)
        self.assertEqual(target.read_text(), "unchanged")


if __name__ == "__main__":
    unittest.main()
