"""Real two-UID integration test. Run only in an ephemeral Linux test VM as root.

The root test harness provisions fixtures; neither production process runs as root.
"""
import json
import os
from pathlib import Path
import pwd
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest

BASE = Path(__file__).resolve().parents[1]
REPO = "github.com/example/project"
OPENSSL = "/usr/bin/openssl"


@unittest.skipUnless(sys.platform == "linux" and os.geteuid() == 0
                     and os.environ.get("PWF_ONLINE_INTEGRATION") == "1",
                     "requires explicit ephemeral root fixture provisioning")
class OnlineIntegration(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="pwf-online-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.root.chmod(0o755)
        self.operator = pwd.getpwnam("nobody")
        self.witness = pwd.getpwnam("daemon")
        self.assertNotEqual(self.operator.pw_uid, self.witness.pw_uid)
        self.bin = self.root / "bin"
        self.bin.mkdir(mode=0o755)
        for name in ("online.py", "controller.py", "checkpoint.py"):
            shutil.copyfile(BASE / name, self.bin / name)
            (self.bin / name).chmod(0o644)
        self.control_dir = self.root / "control"
        self.witness_dir = self.root / "witness"
        self.run_dir = self.root / "run"
        for directory, user in ((self.control_dir, self.operator), (self.witness_dir, self.witness)):
            directory.mkdir(mode=0o700)
            os.chown(directory, user.pw_uid, user.pw_gid)
        self.run_dir.mkdir()
        os.chown(self.run_dir, self.witness.pw_uid, self.operator.pw_gid)
        self.run_dir.chmod(0o2750)
        self.endpoint = self.run_dir / "w.sock"
        self.keys = {}
        for role in ("approver", "verifier", "reviewer"):
            private = self.root / (role + ".pem")
            public = self.control_dir / (role + ".der")
            self.crypto("genpkey", "-algorithm", "ED25519", "-out", private)
            private.chmod(0o600)
            self.crypto("pkey", "-in", private, "-pubout", "-outform", "DER", "-out", public)
            os.chown(public, self.operator.pw_uid, self.operator.pw_gid)
            public.chmod(0o600)
            self.keys[role] = (private, public)
        self.start_server()

    def start_server(self):
        self.server = subprocess.Popen(
            self.command("online.py", "serve", "--socket", self.endpoint,
                         "--state-dir", self.witness_dir, "--controller-uid", self.operator.pw_uid),
            **self.as_user(self.witness), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE)
        self.addCleanup(self.stop_server, self.server)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            self.assertIsNone(self.server.poll(), "witness failed to start")
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as probe:
                probe.settimeout(.2)
                try:
                    probe.connect(str(self.endpoint))
                except (FileNotFoundError, ConnectionRefusedError):
                    pass
                else:
                    break
            time.sleep(.02)
        else:
            self.fail("witness did not listen within five seconds")

    def stop_server(self, server=None):
        server = self.server if server is None else server
        if server.poll() is None:
            server.terminate()
        try:
            server.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            server.kill()
            server.communicate()

    def test_normal_stop_allows_restart(self):
        self.stop_server()
        self.assertEqual(self.server.returncode, 0)
        self.assertFalse(self.endpoint.exists())
        self.start_server()
        self.register()

    def command(self, script, *args):
        return [sys.executable, "-I", "-B", str(self.bin / script), *map(str, args)]

    def as_user(self, user):
        return dict(user=user.pw_uid, group=user.pw_gid, extra_groups=[], cwd="/",
                    env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"})

    def crypto(self, *args):
        subprocess.run([OPENSSL, *map(str, args)], check=True, capture_output=True, timeout=5)

    def run_command(self, script, user, *args, ok=True):
        p = subprocess.run(self.command(script, *args), **self.as_user(user),
                           input=b"", capture_output=True, timeout=40)
        self.assertEqual(p.returncode == 0, ok, p.stderr.decode(errors="replace"))
        return p.stdout if ok else p

    def online(self, *args, ok=True, witness_uid=None, raw=False):
        result = self.run_command("online.py", self.operator, "operate",
                                  "--socket", self.endpoint, "--state-dir", self.control_dir,
                                  "--witness-uid", witness_uid if witness_uid is not None else self.witness.pw_uid,
                                  "--repo", REPO, "--id", "job", *args, ok=ok)
        return result if raw or not ok else json.loads(result)

    def local(self, *args, ok=True):
        result = self.run_command("controller.py", self.operator,
                                  "--state-dir", self.control_dir, "--id", "job", *args, ok=ok)
        return json.loads(result) if ok else result

    def witness_state(self):
        return json.loads(self.run_command("checkpoint.py", self.witness,
                          "--state-dir", self.witness_dir, "--repo", REPO, "--id", "job", "get"))

    def register(self):
        return self.online("register", "--scope-sha256", "a" * 64, "--check", "unit",
                           "--approver-key", self.keys["approver"][1],
                           "--verifier-key", self.keys["verifier"][1],
                           "--reviewer-key", self.keys["reviewer"][1])

    def sign(self, raw, role):
        receipt, signature = self.control_dir / "receipt.json", self.control_dir / "receipt.sig"
        receipt.write_bytes(raw)
        self.crypto("pkeyutl", "-sign", "-inkey", self.keys[role][0], "-rawin",
                    "-in", receipt, "-out", signature)
        for f in (receipt, signature):
            os.chown(f, self.operator.pw_uid, self.operator.pw_gid)
            f.chmod(0o600)
        return ("--receipt", receipt, "--signature", signature)

    def test_signed_lifecycle_and_peer_checks(self):
        self.register()
        self.assertEqual(self.online("status")["state"], "draft")
        self.online("status", witness_uid=12345, ok=False)
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(5)
            client.connect(str(self.endpoint))
            # Root harness is not the enrolled controller UID.
            request = json.dumps({"op": "get", "repo": REPO, "id": "job"}).encode("ascii")
            try:
                client.sendall(request)
                client.shutdown(socket.SHUT_WR)
            except BrokenPipeError:
                # The witness can send its denial before we finish the write.
                pass
            with client.makefile("rb") as stream:
                reply = stream.readline(1025)
            self.assertLessEqual(len(reply), 1024)
            self.assertTrue(reply.endswith(b"\n"))
            self.assertEqual(json.loads(reply), {"ok": False})
        self.online("approve", *self.sign(self.online("challenge", "approve", raw=True), "approver"))
        self.online("start")
        self.online("submit", "--revision", "b" * 40)
        raw = self.online("challenge", "verify", "--ci-run", "ci/run-1",
                          "--artifact-sha256", "c" * 64, raw=True)
        self.online("verify", *self.sign(raw, "verifier"))
        result = self.online("complete", *self.sign(self.online("challenge", "complete", raw=True), "reviewer"))
        self.assertEqual(result["state"], "completed")
        self.assertEqual(self.witness_state()["head"], result["head"])
        self.assertIsNone(self.witness_state()["pending"])
        self.online("cancel", ok=False)
        self.assertEqual(self.online("status")["head"], result["head"])
        self.assertIsNone(self.witness_state()["pending"])

    def test_second_cancel_preserves_witness_checkpoint(self):
        self.register()
        cancelled = self.online("cancel")
        self.assertEqual(cancelled["state"], "cancelled")
        self.online("cancel", ok=False)
        self.assertEqual(self.online("status")["head"], cancelled["head"])
        self.assertIsNone(self.witness_state()["pending"])

    def test_controller_rollback_refused(self):
        self.register()
        db = self.control_dir / "state.sqlite3"
        old = db.read_bytes()
        self.online("approve", *self.sign(self.online("challenge", "approve", raw=True), "approver"))
        self.assertEqual(self.witness_state()["generation"], 1)
        db.write_bytes(old)
        self.online("status", ok=False)
        self.online("challenge", "approve", ok=False)
        self.online("start", ok=False)
        self.assertEqual(self.local("status")["generation"], 0)

    def test_unavailable_witness_refused(self):
        state = self.register()
        self.assertEqual(self.online("status")["head"], state["head"])
        self.stop_server()
        self.online("status", ok=False)

    def test_pending_failure_never_silently_released(self):
        self.register()
        self.online("start", ok=False)  # impossible from draft
        self.assertEqual(self.witness_state()["pending"], "start")
        self.online("status", ok=False)
        self.online("reconcile", ok=False)
        self.assertEqual(self.local("status")["generation"], 0)

    def test_reconcile_after_local_commit(self):
        self.register()
        self.online("approve", *self.sign(self.online("challenge", "approve", raw=True), "approver"))
        state = self.witness_state()
        # Simulate crash between local commit and external witness commit.
        self.run_command("checkpoint.py", self.witness, "--state-dir", self.witness_dir,
                         "--repo", REPO, "--id", "job", "reserve", "--action", "start",
                         "--expect-head", state["head"])
        self.local("start", "--expect", state["generation"], "--expect-head", state["head"])
        self.online("status", ok=False)
        result = self.online("reconcile")
        self.assertEqual(result["state"], "executing")
        self.assertEqual(self.witness_state()["head"], result["head"])
        self.assertIsNone(self.witness_state()["pending"])


if __name__ == "__main__":
    unittest.main()
