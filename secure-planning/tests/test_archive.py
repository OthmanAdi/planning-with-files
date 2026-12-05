"""V6 real signed lifecycle, independent anchor and mock S3 retention tests."""
import base64
from datetime import datetime, timedelta, timezone
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest

BASE = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("archive", BASE / "audit_archive.py")
archive = importlib.util.module_from_spec(spec)
spec.loader.exec_module(archive)


class FakeS3:
    bucket, owner, region = "test-bucket", "123456789012", "us-east-1"

    def __init__(self, raw, until, fail=None):
        self.raw, self.until, self.fail, self.calls = raw, until, fail, []
        self.sum = base64.b64encode(hashlib.sha256(raw).digest()).decode("ascii")

    def preflight(self):
        if self.fail == "preflight":
            raise ValueError("Object Lock absent")

    def call(self, action, *args):
        self.calls.append((action, args))
        if action == "put-object":
            assert args[args.index("--if-none-match") + 1] == "*"
            assert args[args.index("--object-lock-mode") + 1] == "COMPLIANCE"
            assert Path(args[args.index("--body") + 1]).read_bytes() == self.raw
            return {"VersionId": "null" if self.fail == "version" else "version-1", "ChecksumSHA256": self.sum}
        assert args[args.index("--version-id") + 1] == "version-1"
        if action == "head-object":
            return {"VersionId": "version-1", "ContentLength": len(self.raw),
                    "ChecksumSHA256": "wrong" if self.fail == "checksum" else self.sum,
                    "ObjectLockMode": "GOVERNANCE" if self.fail == "mode" else "COMPLIANCE",
                    "ServerSideEncryption": None if self.fail == "encryption" else "AES256",
                    "ObjectLockRetainUntilDate": (self.until - timedelta(days=1)
                                                  if self.fail == "retention" else self.until).isoformat()}
        if action == "get-object":
            Path(args[-1]).write_bytes(b"wrong" if self.fail == "readback" else self.raw)
            return {"VersionId": "version-1", "ChecksumSHA256": self.sum,
                    "ServerSideEncryption": None if self.fail == "get-encryption" else "AES256"}
        raise AssertionError(action)


class BucketPreflightTests(unittest.TestCase):
    def test_private_versioned_bucket_required(self):
        from unittest.mock import Mock
        from copy import deepcopy
        flags = ("BlockPublicAcls", "IgnorePublicAcls", "BlockPublicPolicy", "RestrictPublicBuckets")
        replies = {
            "get-object-lock-configuration": {"ObjectLockConfiguration": {"ObjectLockEnabled": "Enabled"}},
            "get-bucket-versioning": {"Status": "Enabled"},
            "get-public-access-block": {"PublicAccessBlockConfiguration": dict.fromkeys(flags, True)},
            "get-bucket-ownership-controls": {"OwnershipControls": {"Rules": [
                {"ObjectOwnership": "BucketOwnerEnforced"}]}},
        }
        obj = object.__new__(archive.S3)
        obj.call = Mock(side_effect=lambda action, *args: replies[action])
        obj.preflight()
        self.assertEqual(obj.call.call_count, 4)
        for flag in flags:
            bad = deepcopy(replies)
            bad["get-public-access-block"]["PublicAccessBlockConfiguration"][flag] = False
            obj.call = Mock(side_effect=lambda action, *args: bad[action])
            with self.subTest(flag=flag), self.assertRaises(ValueError):
                obj.preflight()
        for action, value in (
            ("get-object-lock-configuration", {}),
            ("get-bucket-versioning", {"Status": "Suspended"}),
            ("get-public-access-block", {}),
            ("get-bucket-ownership-controls", {"OwnershipControls": {"Rules": [
                {"ObjectOwnership": "ObjectWriter"}]}}),
        ):
            bad = dict(replies, **{action: value})
            obj.call = Mock(side_effect=lambda command, *args: bad[command])
            with self.subTest(action=action), self.assertRaises(ValueError):
                obj.preflight()


@unittest.skipUnless(sys.platform == "linux" and os.geteuid() != 0, "non-root Linux")
class ArchiveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.root = Path(cls.tmp.name)
        cls.state = cls.root / "control"
        cls.state.mkdir(mode=0o700)
        cls.scope, cls.evidence = b"reviewed scope\n", b"CI evidence fixture\n"
        cls.scope_sha, cls.evidence_sha = archive.digest(cls.scope), archive.digest(cls.evidence)
        cls.keys = {}
        for role in archive.ROLES.values():
            private = cls.root / (role + ".pem")
            public = cls.state / (role + ".der")
            cls.crypto("genpkey", "-algorithm", "ED25519", "-out", private)
            cls.crypto("pkey", "-in", private, "-pubout", "-outform", "DER", "-out", public)
            cls.keys[role] = private, public
        cls.initial = cls.call("register", "--repo", "github.com/example/project",
                               "--scope-sha256", cls.scope_sha, "--check", "unit",
                               *[part for r, pair in cls.keys.items() for part in ("--" + r + "-key", pair[1])])
        cls.signed("approve")
        cls.mutate("start")
        cls.mutate("submit", "--revision", "b" * 40)
        cls.signed("verify", "--ci-run", "ci/run-1", "--artifact-sha256", cls.evidence_sha)
        cls.status = cls.signed("complete")
        cls.policy = {"repo": cls.status["repo"], "job_id": cls.status["id"],
                      "run_id": cls.status["run_id"], "generation": cls.status["generation"],
                      "head": cls.status["head"], "scope_sha256": cls.scope_sha,
                      "keys": {r: cls.status[r + "_key_sha256"] for r in cls.keys}}
        cls.export = cls.call("export", "--anchor", cls.status["head"], raw=True)
        for digest, value in ((cls.scope_sha, cls.scope), (cls.evidence_sha, cls.evidence)):
            path = cls.state / digest
            path.write_bytes(value)
            path.chmod(0o600)
        cls.bundle = archive.build_bundle(cls.export, archive.canonical(cls.policy), cls.state)

    @staticmethod
    def crypto(*args):
        subprocess.run(["/usr/bin/openssl", *map(str, args)], check=True, capture_output=True, timeout=5)

    @classmethod
    def call(cls, *args, raw=False, ok=True):
        r = subprocess.run([sys.executable, "-I", "-B", str(BASE / "controller.py"),
                            "--state-dir", str(cls.state), "--id", "job", *map(str, args)],
                           capture_output=True, timeout=10)
        if (r.returncode == 0) != ok:
            raise AssertionError(r.stderr.decode(errors="replace"))
        if not ok:
            return r
        return r.stdout if raw else json.loads(r.stdout)

    @classmethod
    def expected(cls):
        state = cls.call("status")
        return ["--expect", str(state["generation"]), "--expect-head", state["head"]]

    @classmethod
    def mutate(cls, action, *args):
        return cls.call(action, *cls.expected(), *args)

    @classmethod
    def signed(cls, action, *args):
        challenge = cls.call("challenge", action, *cls.expected(), *args, raw=True)
        receipt, signature = cls.state / "receipt.json", cls.state / "receipt.sig"
        receipt.write_bytes(challenge)
        cls.crypto("pkeyutl", "-sign", "-inkey", cls.keys[archive.ROLES[action]][0],
                   "-rawin", "-in", receipt, "-out", signature)
        return cls.mutate(action, "--receipt", receipt, "--signature", signature)

    def test_real_export_and_bundle(self):
        self.assertEqual(self.status["state"], "completed")
        self.assertEqual(archive.validate_bundle(self.bundle, self.policy, self.state), archive.digest(self.bundle))
        self.assertEqual(set(archive.parse(self.bundle)["artifacts"]), {self.scope_sha, self.evidence_sha})
        self.call("export", "--anchor", self.initial["head"], ok=False)

    def test_stale_policy_and_tampered_bundle(self):
        p = dict(self.policy, head="0" * 64)
        with self.assertRaises(ValueError):
            archive.validate_bundle(self.bundle, p, self.state)
        for key in ("artifacts", "audit", "policy"):
            value = archive.parse(self.bundle)
            value[key] = {}
            with self.assertRaises((ValueError, KeyError)):
                archive.validate_bundle(archive.canonical(value), self.policy, self.state)

    def test_signatures_rechecked_even_when_attacker_rehashes_chain(self):
        value = archive.parse(self.export)
        value["records"][1]["authorization"]["signature"] = "0" * 128
        previous = None
        for record in value["records"]:
            record["previous"] = previous
            previous = archive.digest(archive.canonical(record))
        value["head"] = previous
        with self.assertRaises(ValueError):
            archive.verify_export(archive.canonical(value), dict(self.policy, head=previous), self.state)

    def test_mutation_fuzz(self):
        rng = random.Random(3006)
        for _ in range(80):
            value = bytearray(self.bundle)
            i = rng.randrange(len(value))
            value[i] ^= rng.randint(1, 127)
            with self.assertRaises((ValueError, TypeError, KeyError, AttributeError, RecursionError)):
                archive.validate_bundle(bytes(value), self.policy, self.state)

    def test_s3_compliance_and_readback(self):
        until = datetime.now(timezone.utc) + timedelta(days=365)
        fake = FakeS3(self.bundle, until)
        receipt = archive.store(fake, self.bundle, self.policy, until, self.state)
        self.assertEqual(receipt["retention_mode"], "COMPLIANCE")
        self.assertEqual(receipt["version_id"], "version-1")
        self.assertEqual(receipt["sha256"], archive.digest(self.bundle))
        fake = FakeS3(self.bundle, until)
        archive.store(fake, self.bundle, self.policy, until, self.state, version="version-1")
        self.assertEqual([c[0] for c in fake.calls], ["head-object", "get-object"])
        for failure in ("preflight", "version", "checksum", "mode", "retention", "encryption", "get-encryption", "readback"):
            with self.subTest(failure=failure), self.assertRaises(ValueError):
                archive.store(FakeS3(self.bundle, until, failure), self.bundle, self.policy, until, self.state)


if __name__ == "__main__":
    unittest.main()
