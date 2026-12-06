"""Adversarial tests for CI evidence. API fixtures are synthetic; keys ephemeral."""
import base64
import copy
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

MODULE = Path(__file__).resolve().parents[1] / "ci_evidence.py"
SPEC = importlib.util.spec_from_file_location("ci_evidence", MODULE)
ci = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ci)
REV = "a" * 40
ROOT = "b" * 40
GH = "c" * 40
WORKFLOWS = "d" * 40
RUN_ID, ATTEMPT = 101, 1
SOURCE = b"name: Reviewed workflow\n"
WORKFLOW = ".github/workflows/secure-profile.yml"
OID = hashlib.sha1(b"blob " + str(len(SOURCE)).encode() + b"\0" + SOURCE).hexdigest()
NOW = datetime(2026, 12, 5, 16, 0, tzinfo=timezone.utc).timestamp()
RUN_START = "2026-12-05T15:30:00Z"
JOB_START = "2026-12-05T15:30:01Z"
JOB_END = "2026-12-05T15:30:30Z"
RUN_END = "2026-12-05T15:31:00Z"


def fixture():
    policy = {
        "format": "pwf-ci-policy-v1",
        "repo": "github.com/example/project", "repository_id": 23,
        "workflow_id": 9, "workflow_path": WORKFLOW, "branch": "master",
        "revision": REV, "pinned_files": {WORKFLOW: ci.sha(SOURCE)},
        "checks": {"unit": {"job": "test", "steps": ["Run tests"]},
                   "security": {"job": "test", "steps": ["Security checks"]}},
        "max_run_age_seconds": 3600, "job_id": "job",
        "controller_run_id": "e" * 64, "scope_sha256": "f" * 64,
        "approver_key_sha256": "1" * 64, "verifier_key_sha256": "2" * 64,
        "reviewer_key_sha256": "3" * 64,
    }
    identity = {"id": 23, "full_name": "Example/Project"}
    run = {
        "id": RUN_ID, "run_attempt": ATTEMPT, "workflow_id": 9,
        "path": WORKFLOW, "event": "push", "head_branch": "master",
        "head_sha": REV, "status": "completed", "conclusion": "success",
        "repository": dict(identity), "head_repository": dict(identity),
        "referenced_workflows": [], "run_started_at": RUN_START, "updated_at": RUN_END,
    }
    job = {
        "id": 501, "name": "test", "run_id": RUN_ID, "run_attempt": ATTEMPT,
        "head_sha": REV, "status": "completed", "conclusion": "success",
        "started_at": JOB_START, "completed_at": JOB_END,
        "steps": [
            {"name": "Run tests", "number": 2, "status": "completed", "conclusion": "success"},
            {"name": "Security checks", "number": 3, "status": "completed", "conclusion": "success"},
        ],
    }
    prefix = f"/actions/runs/{RUN_ID}"
    def tree(oid, *entries):
        return {"sha": oid, "truncated": False, "tree": list(entries)}
    def directory(path, oid):
        return {"path": path, "type": "tree", "mode": "040000", "sha": oid}
    responses = {
        prefix: run,
        prefix + "/attempts/1": copy.deepcopy(run),
        prefix + "/attempts/1/jobs?per_page=100&page=1": {"total_count": 1, "jobs": [job]},
        "/git/commits/" + REV: {"sha": REV, "tree": {"sha": ROOT}},
        "/git/trees/" + ROOT: tree(ROOT, directory(".github", GH)),
        "/git/trees/" + GH: tree(GH, directory("workflows", WORKFLOWS)),
        "/git/trees/" + WORKFLOWS: tree(WORKFLOWS, {"path": "secure-profile.yml", "type": "blob",
                                  "mode": "100644", "sha": OID, "size": len(SOURCE)}),
        "/git/blobs/" + OID: {"sha": OID, "encoding": "base64", "size": len(SOURCE),
                             "content": base64.b64encode(SOURCE).decode()},
    }
    return policy, responses


class FakeAPI:
    def __init__(self, responses):
        self.responses = responses
        self.requests = []

    def get(self, suffix):
        self.requests.append(suffix)
        return copy.deepcopy(self.responses[suffix])


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.policy, self.responses = fixture()
        self.policy = ci.policy_from(ci.canonical(self.policy))
        self.prefix = f"/actions/runs/{RUN_ID}"
        self.jobs = self.prefix + "/attempts/1/jobs?per_page=100&page=1"

    def collect(self, responses=None, policy=None, now=NOW):
        return ci.collect(FakeAPI(responses if responses is not None else self.responses),
                          policy if policy is not None else self.policy, RUN_ID, ATTEMPT, now)

    def challenge(self, evidence):
        p = self.policy
        return {
            "format": "pwf-receipt-v3", "action": "verify", "job_id": p["job_id"],
            "repo": p["repo"], "run_id": p["controller_run_id"],
            "scope_sha256": p["scope_sha256"], "required_checks": sorted(p["checks"]),
            "revision": REV, "evidence_sha256": None,
            "ci_run": ci.ci_ref(p, RUN_ID, ATTEMPT), "artifact_sha256": ci.sha(evidence),
            "results": {k: "passed" for k in p["checks"]},
            "previous_head": "4" * 64, "nonce": "5" * 64, "generation": 3,
            "approval_sha256": "6" * 64, "issued_at": int(NOW) - 30, "expires_at": int(NOW) + 300,
            **{role + "_key_sha256": p[role + "_key_sha256"] for role in ci.KEY_ROLES},
        }

    def test_stable_canonical_bundle_and_exact_attempt(self):
        api = FakeAPI(self.responses)
        a = ci.collect(api, self.policy, RUN_ID, ATTEMPT, NOW)
        self.assertEqual(a, self.collect())
        data = ci.parse(a)
        self.assertEqual(data["ci_run"], "github-actions/23/101/1")
        self.assertEqual(data["run"]["head_sha"], REV)
        self.assertEqual(data["checks"]["unit"]["steps"][0]["name"], "Run tests")
        self.assertEqual(data["files"][WORKFLOW]["git_blob"], OID)
        self.assertEqual(api.requests.count(self.prefix), 2)
        self.assertIn(self.prefix + "/attempts/1", api.requests)
        self.assertIn(self.jobs, api.requests)

    def test_run_identity_status_and_reusable_workflow_refusals(self):
        for field, value in {
            "id": True, "run_attempt": 2, "workflow_id": 10, "path": ".github/workflows/other.yml",
            "event": "pull_request", "head_branch": "evil", "head_sha": "9" * 40,
            "status": "in_progress", "conclusion": "failure",
            "repository": {"id": 24, "full_name": "example/project"},
            "head_repository": {"id": 23, "full_name": "other/project"},
            "referenced_workflows": [{"path": "other/workflow"}],
            "updated_at": "2026-12-05T17:00:00Z",
        }.items():
            with self.subTest(field=field):
                r = copy.deepcopy(self.responses)
                r[self.prefix][field] = value
                with self.assertRaises(ValueError):
                    self.collect(r)
        with self.assertRaises(ValueError):
            self.collect(now=NOW + 7200)

    def test_optional_workflow_references_across_responses(self):
        expected = self.collect()
        exact = self.responses[self.prefix + "/attempts/1"]
        del exact["referenced_workflows"]
        self.assertEqual(self.collect(), expected)
        exact["referenced_workflows"] = None
        self.assertEqual(self.collect(), expected)
        del self.responses[self.prefix]["referenced_workflows"]
        with self.assertRaisesRegex(ValueError, "no response reported workflow references"):
            self.collect()

    def test_run_expires_during_collection(self):
        with patch.object(ci.time, "time", side_effect=[NOW, NOW, NOW + 7200]):
            with self.assertRaisesRegex(ValueError, "CI run expired"):
                ci.collect(FakeAPI(self.responses), self.policy, RUN_ID, ATTEMPT)

    def test_latest_attempt_changed_while_collecting(self):
        class RacingAPI(FakeAPI):
            def get(self, suffix):
                r = super().get(suffix)
                if suffix == self_prefix and self.requests.count(suffix) == 2:
                    r["run_attempt"] = 2
                return r
        self_prefix = self.prefix
        with self.assertRaises(ValueError):
            ci.collect(RacingAPI(self.responses), self.policy, RUN_ID, ATTEMPT, NOW)

    def test_pinned_git_source_and_mode_validation(self):
        for change in ("symlink", "gitlink", "changed_blob", "truncated_tree", "wrong_commit", "wrong_mode"):
            with self.subTest(change=change):
                r = copy.deepcopy(self.responses)
                tree = r["/git/trees/" + WORKFLOWS]
                if change == "symlink":
                    tree["tree"][0]["mode"] = "120000"
                elif change == "gitlink":
                    tree["tree"][0]["type"], tree["tree"][0]["mode"] = "commit", "160000"
                elif change == "changed_blob":
                    r["/git/blobs/" + OID]["content"] = base64.b64encode(b"X" * len(SOURCE)).decode()
                elif change == "truncated_tree":
                    tree["truncated"] = True
                elif change == "wrong_commit":
                    r["/git/commits/" + REV]["sha"] = "7" * 40
                else:
                    r["/git/trees/" + ROOT]["tree"][0]["mode"] = "120000"
                with self.assertRaises(ValueError):
                    self.collect(r)

    def test_missing_failed_or_ambiguous_required_jobs_and_steps(self):
        for change in ("skip", "failure", "missing", "duplicate_step", "wrong_step_status",
                       "wrong_attempt", "wrong_sha", "wrong_run", "duplicate_job", "partial_page",
                       "wrong_job_time"):
            with self.subTest(change=change):
                r = copy.deepcopy(self.responses)
                group = r[self.jobs]
                job = group["jobs"][0]
                if change == "skip":
                    job["steps"][0]["conclusion"] = "skipped"
                elif change == "failure":
                    job["conclusion"] = "failure"
                elif change == "missing":
                    job["steps"].pop()
                elif change == "duplicate_step":
                    job["steps"].append(dict(job["steps"][0], number=4))
                elif change == "wrong_step_status":
                    job["steps"][0]["status"] = "queued"
                elif change == "wrong_attempt":
                    job["run_attempt"] = 2
                elif change == "wrong_sha":
                    job["head_sha"] = "7" * 40
                elif change == "wrong_run":
                    job["run_id"] = 102
                elif change == "duplicate_job":
                    group["jobs"].append(dict(job, id=502))
                    group["total_count"] = 2
                elif change == "partial_page":
                    group["total_count"] = 101
                else:
                    job["completed_at"] = "2026-12-05T17:00:00Z"
                with self.assertRaises(ValueError):
                    self.collect(r)

    def test_challenge_binding_and_strict_schema(self):
        evidence = self.collect()
        challenge = self.challenge(evidence)
        raw = ci.canonical(challenge)
        ci.validate_challenge(raw, self.policy, RUN_ID, ATTEMPT, evidence, NOW)
        for field, value in {
            "artifact_sha256": "0" * 64, "ci_run": "github-actions/23/101/2",
            "action": "complete", "format": "pwf-receipt-v2", "repo": "github.com/other/project",
            "job_id": "other", "revision": "0" * 40, "run_id": "0" * 64,
            "scope_sha256": "0" * 64, "generation": True, "issued_at": int(NOW) + 60,
            "expires_at": int(NOW) - 1, "required_checks": ["unit"],
            "results": {"unit": "passed", "security": "failed"},
            "verifier_key_sha256": "0" * 64, "approval_sha256": None,
            "nonce": "", "previous_head": None, "evidence_sha256": "0" * 64,
            "unexpected": 42,
        }.items():
            with self.subTest(field=field):
                with self.assertRaises(ValueError):
                    ci.validate_challenge(ci.canonical(dict(challenge, **{field: value})),
                                          self.policy, RUN_ID, ATTEMPT, evidence, NOW)
        for bad in (raw + b" ", b'{"action":"verify",' + raw[1:], b'{"action":NaN}'):
            with self.assertRaises(ValueError):
                ci.validate_challenge(bad, self.policy, RUN_ID, ATTEMPT, evidence, NOW)

    def test_policy_refuses_unsafe_or_unpinned_inputs(self):
        for change in (
            {"repo": "github.com/../project"}, {"branch": "../master"},
            {"workflow_id": True}, {"repository_id": 0}, {"revision": "master"},
            {"pinned_files": {}}, {"pinned_files": {WORKFLOW: ci.sha(SOURCE), "../x": "0" * 64}},
            {"checks": {"unit": {"job": "test", "steps": []}}},
            {"checks": {"unit": {"job": "test", "steps": ["a", "a"]}}},
            {"max_run_age_seconds": 7 * 86400 + 1},
            {"reviewer_key_sha256": self.policy["verifier_key_sha256"]}, {"extra": True},
        ):
            with self.subTest(change=change):
                with self.assertRaises(ValueError):
                    ci.policy_from(ci.canonical(dict(self.policy, **change)))

    def test_real_ed25519_signing_key_binding(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            key, public = base / "key.pem", base / "key.der"
            subprocess.run([ci.OPENSSL, "genpkey", "-algorithm", "ED25519", "-out", str(key)],
                           check=True, capture_output=True, timeout=5)
            subprocess.run([ci.OPENSSL, "pkey", "-in", str(key), "-pubout", "-outform", "DER", "-out", str(public)],
                           check=True, capture_output=True, timeout=5)
            self.policy["verifier_key_sha256"] = ci.sha(public.read_bytes())
            evidence = self.collect()
            raw = ci.canonical(self.challenge(evidence))
            ci.validate_challenge(raw, self.policy, RUN_ID, ATTEMPT, evidence, NOW)
            with self.assertRaises(ValueError):
                ci.sign_challenge(raw, key.read_bytes(), "0" * 64, base)
            signature = ci.sign_challenge(raw, key.read_bytes(), self.policy["verifier_key_sha256"], base)
            self.assertEqual(len(signature), 64)
            (base / "payload").write_bytes(raw)
            (base / "signature").write_bytes(signature)
            result = subprocess.run([ci.OPENSSL, "pkeyutl", "-verify", "-pubin", "-keyform", "DER",
                                     "-inkey", str(public), "-rawin", "-in", str(base / "payload"),
                                     "-sigfile", str(base / "signature")], capture_output=True, timeout=5)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse(list(base.glob(".ci-sign-*")))

    def test_private_inputs_refuse_links_and_public_modes(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            file = base / "policy.json"
            file.write_bytes(b"{}")
            file.chmod(0o644)
            with self.assertRaises(ValueError):
                ci.private_file(base, file.name, 1024)
            file.chmod(0o600)
            self.assertEqual(ci.private_file(base, file.name, 1024), b"{}")
            with self.assertRaises(ValueError):
                ci.private_file(base, "../policy.json", 1024)
            (base / "link").symlink_to(file)
            with self.assertRaises(OSError):
                ci.private_file(base, "link", 1024)
            os.link(file, base / "hardlink")
            with self.assertRaises(ValueError):
                ci.private_file(base, "hardlink", 1024)
            os.mkfifo(base / "fifo", 0o600)
            with self.assertRaises(ValueError):
                ci.private_file(base, "fifo", 1024)

    def test_https_fixed_origin_no_redirect_or_token_forwarding(self):
        api = ci.GitHub(self.policy["repo"], "test_token")
        with patch.object(ci.http.client, "HTTPSConnection") as conn:
            connection = conn.return_value
            response = connection.getresponse.return_value.__enter__.return_value
            response.status = 302
            response.getheader.return_value = "https://untrusted.example/"
            with self.assertRaises(ValueError):
                api.get(self.prefix)
            self.assertEqual(conn.call_count, 1)
            self.assertEqual(conn.call_args.args[:2], ("api.github.com", 443))
            self.assertEqual(connection.request.call_args.args[:2],
                             ("GET", "/repos/example/project" + self.prefix))
            self.assertEqual(connection.request.call_args.kwargs["headers"]["Authorization"], "Bearer test_token")
            connection.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
