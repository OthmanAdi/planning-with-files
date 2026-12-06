"""Linux regression coverage for the fork's upstream hardening pass."""
import concurrent.futures
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


@unittest.skipUnless(sys.platform == "linux" and shutil.which("sh"), "Linux hardening")
class ForkHardeningTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.project = self.root / "project"
        self.project.mkdir()
        self.outside = self.root / "outside"
        self.outside.write_bytes(b"unchanged")
        self.home = self.root / "home"
        self.home.mkdir()
        self.env = dict(os.environ, HOME=str(self.home),
                        XDG_CACHE_HOME=str(self.home / "cache"),
                        PWF_TRUSTED_PYTHON=sys.executable)
        for key in ("PLAN_ID", "PWF_PLAN_ROOT", "PLANNING_DISABLED", "PWF_SESSION_ID"):
            self.env.pop(key, None)

    def tearDown(self):
        self.tmp.cleanup()

    def run_script(self, script, *args):
        return subprocess.run(["sh", str(SCRIPTS / script), *args],
                              cwd=self.project, env=self.env,
                              capture_output=True, timeout=15)

    def test_snapshot_refuses_hardlinks_and_fifo(self):
        spec = importlib.util.spec_from_file_location("pwf_inject", SCRIPTS / "inject-plan.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        path = self.project / "task_plan.md"
        os.link(self.outside, path)
        self.assertIsNone(module.safe_snapshot(str(path), str(self.project), 1024))
        path.unlink()
        os.mkfifo(path)
        subprocess.run(
            [sys.executable, "-I", "-B", "-c",
             "import runpy, sys; snapshot = runpy.run_path(sys.argv[1])['safe_snapshot']; "
             "sys.exit(0 if snapshot(sys.argv[2], sys.argv[3], 1024) is None else 1)",
             str(SCRIPTS / "inject-plan.py"), str(path), str(self.project)],
            cwd=self.project, env=self.env, check=True, timeout=5,
        )
        self.assertEqual(self.outside.read_bytes(), b"unchanged")

    def test_init_refuses_dangling_symlink(self):
        target = self.root / "missing"
        (self.project / "task_plan.md").symlink_to(target)
        r = self.run_script("init-session.sh")
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse(target.exists())

    def test_init_refuses_linked_mode_sidecar(self):
        (self.project / ".mode").symlink_to(self.outside)
        r = self.run_script("init-session.sh", "--autonomous")
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(self.outside.read_bytes(), b"unchanged")

    def test_init_and_attest_private(self):
        r = self.run_script("init-session.sh", "--autonomous")
        self.assertEqual(r.returncode, 0, r.stderr)
        for name in ("task_plan.md", "findings.md", "progress.md",
                     ".mode", ".nonce", ".stop_blocks", ".plan-attestation"):
            self.assertEqual((self.project / name).stat().st_mode & 0o777, 0o600, name)
        self.assertEqual((self.project / ".plan-attestation").read_text().strip(),
                         hashlib.sha256((self.project / "task_plan.md").read_bytes()).hexdigest())

    def test_attest_refuses_symlink_destination(self):
        (self.project / "task_plan.md").write_text("# Plan\n")
        (self.project / ".plan-attestation").symlink_to(self.outside)
        r = self.run_script("attest-plan.sh")
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(self.outside.read_bytes(), b"unchanged")

    def test_ledger_refuses_links_and_fifo(self):
        (self.project / "task_plan.md").write_text("# Plan\n")
        path = self.project / "ledger-main.jsonl"
        path.symlink_to(self.outside)
        self.assertNotEqual(self.run_script("ledger-append.sh", "note", "test").returncode, 0)
        path.unlink()
        os.link(self.outside, path)
        self.assertNotEqual(self.run_script("ledger-append.sh", "note", "test").returncode, 0)
        path.unlink()
        os.mkfifo(path)
        self.assertNotEqual(self.run_script("ledger-append.sh", "note", "test").returncode, 0)
        self.assertEqual(self.outside.read_bytes(), b"unchanged")

    def test_ledger_concurrency_and_private_mode(self):
        (self.project / "task_plan.md").write_text("# Plan\n")
        def append(i):
            return self.run_script("ledger-append.sh", "note", str(i), "--agent", "main")
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(append, range(12)))
        self.assertTrue(all(r.returncode == 0 for r in results), results)
        ledger = self.project / "ledger-main.jsonl"
        rows = [json.loads(line) for line in ledger.read_text().splitlines()]
        self.assertEqual([row["tick"] for row in rows], list(range(1, 13)))
        self.assertEqual(ledger.stat().st_mode & 0o777, 0o600)
        self.assertTrue((self.project / ".ledger_lock").is_file())

    def test_ledger_refuses_ambiguous_plan(self):
        for name in ("a", "b"):
            plan = self.project / ".planning" / name
            plan.mkdir(parents=True)
            (plan / "task_plan.md").write_text("# Plan\n")
        r = self.run_script("ledger-append.sh", "note", "test")
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse((self.project / "ledger-main.jsonl").exists())


if __name__ == "__main__":
    unittest.main()
