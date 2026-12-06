import concurrent.futures
import errno
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

BASE = Path(__file__).resolve().parents[1]
AGENT = BASE / "skill/scripts/secure_plan.py"


@unittest.skipUnless(sys.platform == "linux", "Linux secure profile")
class SecureProfileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.workspace = self.root / "workspace"
        self.workspace.mkdir()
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

    def test_private_explicit_init(self):
        data = self.agent("init")
        self.assertEqual(set(data["files"]), {"task_plan.md", "findings.md", "progress.md"})
        self.assertEqual(self.plan.stat().st_mode & 0o777, 0o700)
        self.assertEqual((self.plan / "task_plan.md").stat().st_mode & 0o777, 0o600)
        self.agent("init", ok=False)
        self.run_cli([AGENT, "--workspace", self.workspace, "--plan-id", "../other"], "init", ok=False)

    def test_failed_template_write_allows_retry(self):
        spec = importlib.util.spec_from_file_location("secure_plan", AGENT)
        agent = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(agent)
        write = agent.new_file

        def write_with_full_disk(directory, name, data):
            if name == "progress.md":
                raise OSError(errno.ENOSPC, "disk full")
            write(directory, name, data)

        with patch.object(agent, "new_file", side_effect=write_with_full_disk):
            with self.assertRaises(OSError):
                with agent.plan_directory(str(self.workspace), "test-job", create=True):
                    self.fail("incomplete plan was opened")
        self.assertEqual(list(self.plan.parent.iterdir()), [])
        self.agent("init")

    def test_init_preserves_existing_empty_directory(self):
        self.plan.parent.mkdir(mode=0o700)
        self.plan.mkdir(mode=0o700)
        existing = self.plan.stat()
        self.agent("init", ok=False)
        self.assertEqual(self.plan.stat().st_ino, existing.st_ino)
        self.assertEqual(list(self.plan.iterdir()), [])

    def test_init_retries_workspace_sync_after_planning_directory_exists(self):
        spec = importlib.util.spec_from_file_location("secure_plan", AGENT)
        agent = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(agent)
        workspace = self.workspace.stat()
        fsync = os.fsync
        attempts = 0

        def sync_directory(fd):
            nonlocal attempts
            if os.path.samestat(workspace, os.fstat(fd)):
                attempts += 1
                if attempts == 1:
                    raise OSError(errno.EIO, "workspace sync failed")
            fsync(fd)

        with patch.object(agent.os, "fsync", side_effect=sync_directory):
            with self.assertRaisesRegex(OSError, "workspace sync failed"):
                with agent.plan_directory(str(self.workspace), "test-job", create=True):
                    self.fail("plan published before workspace sync")
            self.assertTrue(self.plan.parent.is_dir())
            self.assertFalse(self.plan.exists())
            with agent.plan_directory(str(self.workspace), "test-job", create=True):
                self.assertEqual(attempts, 2)

    def test_mountinfo_path_spelling(self):
        spec = importlib.util.spec_from_file_location("offline_sandbox", BASE / "offline_sandbox.py")
        sandbox = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(sandbox)
        line = "24 1 0:20 / /one\u2003two\\040three rw - tmpfs tmpfs rw\n"
        self.assertEqual(sandbox.mountpoint_from_line(line), Path("/one\u2003two three"))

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


if __name__ == "__main__":
    unittest.main()
