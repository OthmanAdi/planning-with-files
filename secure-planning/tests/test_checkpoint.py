"""Witness state transitions use synthetic authenticated-controller responses."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

WITNESS = Path(__file__).resolve().parents[1] / "checkpoint.py"
REPO = "github.com/example/project"


@unittest.skipUnless(sys.platform == "linux" and os.geteuid() != 0, "Linux non-root witness")
class WitnessTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.state = self.root / "witness"
        self.state.mkdir(mode=0o700)
        self.initial = dict(repo=REPO, id="job", run_id="a" * 64, generation=0, head="b" * 64,
                            previous_head=None, last_action="register")

    def tearDown(self):
        self.temp.cleanup()

    def call(self, *args, data=None, ok=True):
        proc = subprocess.run([sys.executable, "-I", "-B", str(WITNESS), "--state-dir", str(self.state),
                               "--repo", REPO, "--id", "job", *args],
                              input=json.dumps(data).encode() if data is not None else b"", capture_output=True, timeout=5)
        self.assertEqual(proc.returncode == 0, ok, proc.stderr.decode())
        return json.loads(proc.stdout) if ok else proc

    def test_monotonic_successor_and_replay(self):
        self.call("enroll", data=self.initial)
        self.call("enroll", data=self.initial, ok=False)
        self.call("reserve", "--action", "approve", "--expect-head", "b" * 64)
        self.call("reserve", "--action", "approve", "--expect-head", "b" * 64, ok=False)
        self.assertEqual(self.call("get")["pending"], "approve")
        new = dict(self.initial, generation=1, head="c" * 64, previous_head="b" * 64, last_action="approve")
        for changed in (dict(previous_head="e" * 64), dict(generation=2), dict(run_id="d" * 64), dict(last_action="cancel")):
            self.call("commit", data=dict(new, **changed), ok=False)
        self.assertEqual(self.call("commit", data=new)["generation"], 1)
        self.call("commit", data=new, ok=False)
        self.call("reserve", "--action", "start", "--expect-head", "b" * 64, ok=False)
        self.assertEqual(self.call("reserve", "--action", "start", "--expect-head", "c" * 64)["pending"], "start")

    def test_unsafe_database_and_bad_enrollment(self):
        self.call("enroll", data=dict(self.initial, generation=True), ok=False)
        self.call("enroll", data=dict(self.initial, generation=1), ok=False)
        target = self.root / "outside"
        target.write_bytes(b"unchanged")
        (self.state / "checkpoint.sqlite3").symlink_to(target)
        self.call("enroll", data=self.initial, ok=False)
        self.assertEqual(target.read_bytes(), b"unchanged")


if __name__ == "__main__":
    unittest.main()
