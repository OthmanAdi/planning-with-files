"""Adversarial lifecycle tests; all key material is ephemeral and local."""
import concurrent.futures
from contextlib import redirect_stdout
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

CONTROL = Path(__file__).resolve().parents[1] / "controller.py"
SCOPE = "a" * 64
REVISION = "b" * 40
ARTIFACT = "c" * 64
OPENSSL = "/usr/bin/openssl"


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode("ascii") + b"\n"


@unittest.skipUnless(sys.platform == "linux" and os.geteuid() != 0, "Linux non-root secure profile")
class ControllerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.state = self.root / "control"
        self.state.mkdir(mode=0o700)
        self.keys = {}
        for role in ("approver", "verifier", "reviewer"):
            private = self.root / (role + ".pem")
            public = self.state / (role + ".der")
            self.crypto("genpkey", "-algorithm", "ED25519", "-out", private)
            self.crypto("pkey", "-in", private, "-pubout", "-outform", "DER", "-out", public)
            self.keys[role] = (private, public)

    def tearDown(self):
        self.tmp.cleanup()

    def crypto(self, *args):
        subprocess.run([OPENSSL, *map(str, args)], check=True, capture_output=True, timeout=5)

    def command(self, *args, job="test-job", state=None):
        base = [sys.executable, "-I", "-B", str(CONTROL), "--state-dir", str(state or self.state), "--id", job]
        args = list(map(str, args))
        if args[0] not in ("register", "status", "audit") and "--expect-head" not in args:
            current = subprocess.run(base + ["status"], capture_output=True, check=True, timeout=10)
            status = json.loads(current.stdout)
            args.extend(["--expect-head", status["head"]])
            if "--expect" not in args:
                args.extend(["--expect", str(status["generation"])])
        return base + args

    def control(self, *args, job="test-job", state=None, ok=True, raw=False):
        result = subprocess.run(self.command(*args, job=job, state=state), capture_output=True, timeout=10)
        self.assertEqual(result.returncode == 0, ok, result.stderr.decode(errors="replace"))
        if not ok:
            return result
        return result.stdout if raw else json.loads(result.stdout)

    def register(self, job="test-job", **kwargs):
        return self.control("register", "--scope-sha256", SCOPE, "--check", "unit", "--check", "security",
                            "--approver-key", self.keys["approver"][1], "--verifier-key", self.keys["verifier"][1],
                            "--reviewer-key", self.keys["reviewer"][1], "--repo", "github.com/m3asmi/planning-with-files", job=job, **kwargs)

    def challenge(self, action, job="test-job", **kwargs):
        fields = ("--ci-run", "ci/run-17", "--artifact-sha256", ARTIFACT) if action == "verify" else ()
        return self.control("challenge", action, *fields, job=job, raw=True, **kwargs)

    def sign(self, payload, role, name="receipt"):
        receipt = self.state / (name + ".json")
        signature = self.state / (name + ".sig")
        receipt.write_bytes(payload)
        self.crypto("pkeyutl", "-sign", "-inkey", self.keys[role][0], "-rawin", "-in", receipt, "-out", signature)
        return receipt, signature

    def apply(self, action, generation, pair, **kwargs):
        return self.control(action, "--expect", generation, "--receipt", pair[0], "--signature", pair[1], **kwargs)

    def approved(self):
        self.register()
        pair = self.sign(self.challenge("approve"), "approver")
        return self.apply("approve", 0, pair)

    def submitted(self):
        self.approved()
        self.control("start", "--expect", 1)
        return self.control("submit", "--expect", 2, "--revision", REVISION)

    def controller_module(self):
        spec = importlib.util.spec_from_file_location("controller", CONTROL)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_receipt_must_still_be_current_at_commit(self):
        initial = self.register()
        raw = self.challenge("approve")
        receipt, signature = self.sign(raw, "approver")
        expires = json.loads(raw)["expires_at"]
        argv = self.command("approve", "--receipt", receipt, "--signature", signature)
        module = self.controller_module()
        for times in ([expires - 1, expires], [expires - 1, expires - 1, expires]):
            with patch.object(sys, "argv", argv[3:]), patch.object(module.time, "time", side_effect=times):
                with self.assertRaisesRegex(ValueError, "receipt expired"):
                    module.main()
            self.assertEqual(self.control("status")["head"], initial["head"])

    def test_capacity_reserves_a_final_exportable_record(self):
        initial = self.approved()
        module = self.controller_module()
        database = self.state / "state.sqlite3"
        with sqlite3.connect(database) as db:
            used = db.execute("SELECT SUM(length(record)) FROM audit").fetchone()[0]
        limit = used + 2 * module.MAX_RECORD_BYTES
        with patch.object(module, "MAX_EXPORT_RECORD_BYTES", limit):
            output = io.StringIO()
            with patch.object(sys, "argv", self.command("start")[3:]), redirect_stdout(output):
                module.main()
            result = json.loads(output.getvalue())
            self.assertGreater(result["generation"], initial["generation"])
            self.assertTrue(result["terminal_only"])
            with patch.object(sys, "argv", self.command("block")[3:]):
                with self.assertRaisesRegex(ValueError, "reserved"):
                    module.main()
            with patch.object(sys, "argv", self.command("cancel")[3:]), redirect_stdout(io.StringIO()):
                module.main()
            with sqlite3.connect(database) as db:
                db.row_factory = sqlite3.Row
                row = db.execute("SELECT * FROM jobs").fetchone()
                exported = json.loads(module.export_audit(db, row, row["head"]))
            self.assertEqual(exported["records"][-1]["state"]["state"], "cancelled")

    def test_end_to_end_signed_workflow(self):
        self.register()
        self.control("start", "--expect", 0, ok=False)
        approved = self.apply("approve", 0, self.sign(self.challenge("approve"), "approver"))
        self.assertEqual(approved["state"], "approved")
        self.control("start", "--expect", 0, ok=False)
        self.control("start", "--expect", 1)
        self.control("submit", "--expect", 2, "--revision", REVISION)
        evidence = self.challenge("verify")
        result = self.apply("verify", 3, self.sign(evidence, "verifier"))
        self.assertEqual(result["evidence"], hashlib.sha256(evidence).hexdigest())
        self.assertEqual(result["ci_run"], "ci/run-17")
        self.assertEqual(result["artifact"], ARTIFACT)
        final = self.challenge("complete")
        self.assertEqual(json.loads(final)["evidence_sha256"], result["evidence"])
        result = self.apply("complete", 4, self.sign(final, "reviewer"))
        self.assertEqual(result["state"], "completed")
        self.control("cancel", "--expect", 5, ok=False)
        with sqlite3.connect(self.state / "state.sqlite3") as db:
            self.assertEqual(db.execute("SELECT count(*) FROM audit").fetchone()[0], 6)
            self.assertEqual(db.execute("SELECT count(receipt) FROM audit").fetchone()[0], 3)
        self.assertEqual((self.state / "state.sqlite3").stat().st_mode & 0o777, 0o600)

    def test_external_checkpoint_rejects_rollback(self):
        initial = self.register()
        path = self.state / "state.sqlite3"
        old_db = path.read_bytes()
        approved = self.apply("approve", 0, self.sign(self.challenge("approve"), "approver"))
        self.assertEqual(approved["previous_head"], initial["head"])
        self.assertEqual(self.control("audit", "--anchor", initial["head"])["entries"], 2)
        path.write_bytes(old_db)
        self.control("audit", "--anchor", approved["head"], ok=False)
        self.control("start", "--expect", 1, "--expect-head", approved["head"], ok=False)

    def test_audit_tampering_fails_closed(self):
        initial = self.register()
        pair = self.sign(self.challenge("approve"), "approver")
        with sqlite3.connect(self.state / "state.sqlite3") as db:
            db.execute("UPDATE audit SET record=?", (b"{}",))
        self.control("audit", ok=False)
        self.control("approve", "--expect", 0, "--expect-head", initial["head"],
                     "--receipt", pair[0], "--signature", pair[1], ok=False)

    def test_wrong_role_cannot_complete(self):
        self.submitted()
        self.apply("verify", 3, self.sign(self.challenge("verify"), "verifier"))
        final = self.challenge("complete")
        self.apply("complete", 4, self.sign(final, "approver"), ok=False)
        self.apply("complete", 4, self.sign(final, "verifier"), ok=False)
        self.apply("complete", 4, self.sign(final, "reviewer"))

    def test_wrong_role_cannot_approve_or_verify(self):
        self.register()
        payload = self.challenge("approve")
        self.apply("approve", 0, self.sign(payload, "verifier"), ok=False)
        self.apply("approve", 0, self.sign(payload, "approver"))
        self.control("start", "--expect", 1)
        self.control("submit", "--expect", 2, "--revision", REVISION)
        self.apply("verify", 3, self.sign(self.challenge("verify"), "approver"), ok=False)
        self.assertEqual(self.control("status")["state"], "verifying")

    def test_unsigned_and_corrupted_receipts_refused(self):
        self.register()
        self.control("approve", "--expect", 0, ok=False)
        pair = self.sign(self.challenge("approve"), "approver")
        sig = bytearray(pair[1].read_bytes())
        sig[0] ^= 1
        pair[1].write_bytes(sig)
        self.apply("approve", 0, pair, ok=False)
        self.assertEqual(self.control("status")["generation"], 0)

    def test_bound_fields_cannot_change_even_with_valid_signature(self):
        self.submitted()
        payload = json.loads(self.challenge("verify"))
        changes = {"scope_sha256": "f" * 64, "revision": "f" * 40, "job_id": "other", "nonce": "0" * 64,
                   "run_id": "0" * 64, "generation": True, "approval_sha256": None,
                   "results": {"unit": "passed", "security": "failed"}, "required_checks": ["unit"],
                   "verifier_key_sha256": "d" * 64, "reviewer_key_sha256": "d" * 64,
                   "repo": "github.com/other/repo", "previous_head": "0" * 64}
        for field, value in changes.items():
            with self.subTest(field=field):
                self.apply("verify", 3, self.sign(canonical({**payload, field: value}), "verifier"), ok=False)
        self.assertEqual(self.control("status")["generation"], 3)

    def test_replay_across_jobs_and_attempts(self):
        self.submitted()
        self.register(job="other")
        other = self.sign(self.challenge("approve", job="other"), "approver", "other")
        self.apply("approve", 0, other, ok=False)
        first = self.sign(self.challenge("verify"), "verifier", "first")
        self.control("reject", "--expect", 3)
        self.control("submit", "--expect", 4, "--revision", REVISION)
        self.apply("verify", 5, first, ok=False)
        new = self.sign(self.challenge("verify"), "verifier", "new")
        self.apply("verify", 5, new)
        self.apply("verify", 5, new, ok=False)

    def test_cross_job_approval_replay(self):
        self.register()
        self.register(job="other")
        pair = self.sign(self.challenge("approve"), "approver")
        self.apply("approve", 0, pair, job="other", ok=False)
        self.apply("approve", 0, pair)

    def test_expired_future_and_overlong_lifetimes(self):
        self.register()
        payload = json.loads(self.challenge("approve"))
        now = int(time.time())
        for issued, expires in [(now - 100, now - 1), (now + 60, now + 80), (now, now + 3601)]:
            with self.subTest(issued=issued, expires=expires):
                pair = self.sign(canonical({**payload, "issued_at": issued, "expires_at": expires}), "approver")
                self.apply("approve", 0, pair, ok=False)

    def test_noncanonical_duplicate_and_oversized_receipts(self):
        self.register()
        raw = self.challenge("approve")
        for bad in [b'{"action":"approve",' + raw[1:], raw + b" ", b"{" + b"x" * 16384, b'{"issued_at":NaN}']:
            pair = self.sign(bad, "approver")
            self.apply("approve", 0, pair, ok=False)

    def test_concurrent_receipt_consumption_one_winner(self):
        self.register()
        receipt, signature = self.sign(self.challenge("approve"), "approver")
        command = self.command("approve", "--expect", 0, "--receipt", receipt, "--signature", signature)
        def consume(_):
            return subprocess.run(command, capture_output=True, timeout=10).returncode
        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            self.assertEqual(sorted(pool.map(consume, range(4))), [0, 1, 1, 1])
        self.assertEqual(self.control("status")["generation"], 1)

    def test_public_keys_must_be_distinct_and_pinned(self):
        self.control("register", "--scope-sha256", SCOPE, "--check", "unit", "--approver-key", self.keys["approver"][1],
                     "--verifier-key", self.keys["approver"][1], "--reviewer-key", self.keys["reviewer"][1],
                     "--repo", "github.com/m3asmi/planning-with-files", ok=False)
        self.register()
        self.keys["approver"][1].write_bytes(self.keys["verifier"][1].read_bytes())
        self.apply("approve", 0, self.sign(self.challenge("approve"), "verifier"), ok=False)
        self.apply("approve", 0, self.sign(self.challenge("approve"), "approver"))

    def test_legacy_registry_refused_without_mutation(self):
        dbfile = self.state / "state.sqlite3"
        with sqlite3.connect(dbfile) as db:
            db.execute("CREATE TABLE jobs (id TEXT PRIMARY KEY)")
        dbfile.chmod(0o600)
        original = dbfile.read_bytes()
        self.register(ok=False)
        self.control("status", ok=False)
        self.assertEqual(dbfile.read_bytes(), original)

    def test_unversioned_user_table_with_sqlite_prefix_is_preserved(self):
        dbfile = self.state / "state.sqlite3"
        with sqlite3.connect(dbfile) as db:
            db.execute("CREATE TABLE sqliteCache (id INTEGER)")
        dbfile.chmod(0o600)
        original = dbfile.read_bytes()
        self.register(ok=False)
        self.assertEqual(dbfile.read_bytes(), original)

    def test_rejects_links_permissions_and_untrusted_ancestors(self):
        self.state.chmod(0o755)
        self.register(ok=False)
        self.state.chmod(0o700)
        self.root.chmod(0o777)
        self.register(ok=False)
        self.root.chmod(0o700)
        target = self.root / "outside"
        target.write_text("unchanged")
        (self.state / "state.sqlite3").symlink_to(target)
        self.register(ok=False)
        self.assertEqual(target.read_text(), "unchanged")

    def test_receipt_import_refuses_symlink_hardlink_and_fifo(self):
        self.register()
        receipt, signature = self.sign(self.challenge("approve"), "approver")
        target = self.root / "external.json"
        receipt.rename(target)
        receipt.symlink_to(target)
        self.apply("approve", 0, (receipt, signature), ok=False)
        receipt.unlink()
        os.link(target, receipt)
        self.apply("approve", 0, (receipt, signature), ok=False)
        receipt.unlink()
        os.mkfifo(receipt)
        self.apply("approve", 0, (receipt, signature), ok=False)
        self.assertEqual(self.control("status")["generation"], 0)


if __name__ == "__main__":
    unittest.main()
