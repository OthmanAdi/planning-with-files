"""Independent verifier for reviewed GitHub Actions push workflows.

Produces a canonical API evidence bundle and signs only a matching V3 verify
challenge. Run under a dedicated non-root verifier identity, not in PR CI.
"""
from __future__ import annotations

import argparse
import base64
from datetime import datetime, timezone
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import ssl
import stat
import subprocess
import sys
import tempfile
import time

HOST = "api.github.com"
CA_FILE = "/etc/ssl/certs/ca-certificates.crt"
OPENSSL = "/usr/bin/openssl"
MAX_JSON = 2 * 1024 * 1024
MAX_SOURCE = 256 * 1024
SHA = re.compile(r"[0-9a-f]{64}\Z")
REV = re.compile(r"[0-9a-f]{40}\Z")
ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,79}\Z")
REPO = re.compile(r"github\.com/[a-z0-9_.-]{1,100}/[a-z0-9_.-]{1,100}\Z")
BRANCH = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,199}\Z")
FILE_PART = re.compile(r"[A-Za-z0-9_.-]{1,120}\Z")
TOKEN = re.compile(r"[A-Za-z0-9_-]{1,512}\Z")
KEY_ROLES = ("approver", "verifier", "reviewer")
POLICY_FIELDS = {
    "format", "repo", "repository_id", "workflow_id", "workflow_path",
    "branch", "revision", "pinned_files", "checks", "max_run_age_seconds",
    "job_id", "controller_run_id", "scope_sha256",
    *(role + "_key_sha256" for role in KEY_ROLES),
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def matches(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def number(value):
    return type(value) is int and 0 < value <= 2**63 - 1


def sha(data):
    return hashlib.sha256(data).hexdigest()


def canonical(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=True, separators=(",", ":"),
                      allow_nan=False).encode("ascii") + b"\n"


def parse(raw):
    def unique(pairs):
        result = {}
        for k, v in pairs:
            require(k not in result, "duplicate JSON field")
            result[k] = v
        return result

    def constant(_):
        raise ValueError("invalid JSON constant")

    obj = json.loads(raw.decode("utf-8", "strict"), object_pairs_hook=unique,
                     parse_constant=constant)
    require(isinstance(obj, dict), "JSON object required")
    return obj


def valid_path(path):
    return (isinstance(path, str) and len(path) <= 400
            and all(matches(FILE_PART, part) and part not in (".", "..")
                    for part in path.split("/")))


def label(value):
    return (isinstance(value, str) and 0 < len(value) <= 200
            and all(32 <= ord(c) < 127 for c in value))


def policy_from(raw):
    p = parse(raw)
    require(set(p) == POLICY_FIELDS and p["format"] == "pwf-ci-policy-v1", "invalid policy schema")
    require(matches(REPO, p["repo"]) and valid_path(p["repo"]), "invalid repository")
    require(number(p["repository_id"]) and number(p["workflow_id"]), "invalid GitHub IDs")
    branch = p["branch"]
    require(matches(BRANCH, branch) and valid_path(branch) and ".." not in branch
            and not branch.endswith((".", ".lock")), "invalid push branch")
    require(matches(REV, p["revision"]) and matches(ID, p["job_id"])
            and matches(SHA, p["controller_run_id"]) and matches(SHA, p["scope_sha256"]),
            "invalid approved job binding")
    keys = [p[role + "_key_sha256"] for role in KEY_ROLES]
    require(all(matches(SHA, key) for key in keys) and len(set(keys)) == 3, "distinct role fingerprints required")
    age = p["max_run_age_seconds"]
    require(type(age) is int and 1 <= age <= 7 * 86400, "invalid CI freshness limit")
    files, workflow = p["pinned_files"], p["workflow_path"]
    require(isinstance(files, dict) and 1 <= len(files) <= 32
            and all(valid_path(path) and matches(SHA, digest) for path, digest in files.items()),
            "invalid source pins")
    require(valid_path(workflow) and workflow.startswith(".github/workflows/")
            and workflow.endswith((".yml", ".yaml")) and workflow in files
            and len(workflow.split("/")) == 3, "workflow must be pinned")
    checks = p["checks"]
    require(isinstance(checks, dict) and 1 <= len(checks) <= 32, "required checks missing")
    for name, check in checks.items():
        require(matches(ID, name) and isinstance(check, dict)
                and set(check) == {"job", "steps"} and label(check["job"]), "invalid check mapping")
        steps = check["steps"]
        require(isinstance(steps, list) and 1 <= len(steps) <= 32
                and all(label(step) for step in steps) and len(set(steps)) == len(steps),
                "explicit distinct required steps needed")
    return p


class GitHub:
    def __init__(self, repo, token=None):
        require(matches(REPO, repo) and valid_path(repo), "invalid API repository")
        self.prefix = "/repos/" + repo.removeprefix("github.com/")
        self.headers = {"Accept": "application/vnd.github+json",
                        "X-GitHub-Api-Version": "2022-11-28",
                        "User-Agent": "secure-planning-ci-verifier/1"}
        if token is not None:
            require(matches(TOKEN, token), "invalid token file")
            self.headers["Authorization"] = "Bearer " + token
        self.context = ssl.create_default_context(cafile=CA_FILE)
        self.context.minimum_version = ssl.TLSVersion.TLSv1_2

    def get(self, suffix):
        # Only internal callers supply suffixes constructed from validated IDs
        # and paths. Never follow URLs from API responses or environment proxies.
        require(suffix.startswith("/") and not suffix.startswith("//")
                and "\r" not in suffix and "\n" not in suffix, "invalid API path")
        conn = http.client.HTTPSConnection(HOST, 443, timeout=10, context=self.context)
        try:
            conn.request("GET", self.prefix + suffix, headers=self.headers)
            with conn.getresponse() as response:
                require(response.status == 200, "GitHub refused API request")
                require(response.getheader("Content-Encoding") in (None, "identity"), "unsupported response encoding")
                raw = response.read(MAX_JSON + 1)
                require(len(raw) <= MAX_JSON, "GitHub response exceeds limit")
                return parse(raw)
        finally:
            conn.close()


def timestamp(value):
    require(isinstance(value, str) and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", value), "invalid API timestamp")
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()


def ci_ref(p, run_id, attempt):
    return f"github-actions/{p['repository_id']}/{run_id}/{attempt}"


def run_summary(run, p, run_id, attempt, now):
    require(isinstance(run, dict), "invalid run")
    expected = {"id": run_id, "run_attempt": attempt, "workflow_id": p["workflow_id"],
                "path": p["workflow_path"], "event": "push", "head_branch": p["branch"],
                "head_sha": p["revision"], "status": "completed", "conclusion": "success"}
    for name, value in expected.items():
        require(type(run.get(name)) is type(value) and run[name] == value, "CI run identity or outcome mismatch")
    for name in ("repository", "head_repository"):
        repository = run.get(name)
        require(isinstance(repository, dict) and number(repository.get("id"))
                and repository["id"] == p["repository_id"]
                and isinstance(repository.get("full_name"), str)
                and "github.com/" + repository["full_name"].lower() == p["repo"], "CI repository mismatch")
    require(run.get("referenced_workflows") in (None, []), "reusable workflows not supported")
    started = timestamp(run.get("run_started_at"))
    updated = timestamp(run.get("updated_at"))
    require(started <= updated <= now + 30 and now - updated <= p["max_run_age_seconds"],
            "CI run expired or timestamps inconsistent")
    return {**expected, "repository_id": p["repository_id"], "run_started_at": run["run_started_at"],
            "updated_at": run["updated_at"]}


def source_pins(api, p):
    # Resolve through Git objects instead of the Contents API: the latter can
    # dereference a symlink to another repository file. Inspect mode at every
    # component, bind the root tree to the reviewed commit, and reject gitlinks.
    commit = api.get("/git/commits/" + p["revision"])
    require(commit.get("sha") == p["revision"] and isinstance(commit.get("tree"), dict)
            and matches(REV, commit["tree"].get("sha")), "invalid reviewed commit tree")
    root = commit["tree"]["sha"]
    cache = {}

    def tree(oid):
        if oid not in cache:
            require(len(cache) < 96, "source tree traversal limit")
            obj = api.get("/git/trees/" + oid)
            entries = obj.get("tree")
            require(obj.get("sha") == oid and obj.get("truncated") is False
                    and isinstance(entries, list) and len(entries) <= 10000,
                    "incomplete or oversized Git tree")
            indexed = {}
            for entry in entries:
                require(isinstance(entry, dict) and isinstance(entry.get("path"), str)
                        and "/" not in entry["path"] and entry["path"] not in ("", ".", "..")
                        and entry["path"] not in indexed and matches(REV, entry.get("sha")),
                        "ambiguous Git tree entry")
                indexed[entry["path"]] = entry
            cache[oid] = indexed
        return cache[oid]

    files = {}
    for path, expected in sorted(p["pinned_files"].items()):
        oid = root
        parts = path.split("/")
        for index, component in enumerate(parts):
            entry = tree(oid).get(component)
            require(entry is not None, "pinned source is absent")
            oid = entry["sha"]
            if index < len(parts) - 1:
                require(entry.get("type") == "tree" and entry.get("mode") == "040000",
                        "non-directory Git tree component")
            else:
                require(entry.get("type") == "blob" and entry.get("mode") in ("100644", "100755")
                        and type(entry.get("size")) is int and 0 <= entry["size"] <= MAX_SOURCE,
                        "pinned source is not a bounded regular Git file")
        obj = api.get("/git/blobs/" + oid)
        require(obj.get("sha") == oid and obj.get("encoding") == "base64"
                and isinstance(obj.get("content"), str) and type(obj.get("size")) is int
                and obj["size"] == entry["size"], "invalid pinned blob metadata")
        raw = base64.b64decode(obj["content"].replace("\n", ""), validate=True)
        require(len(raw) == obj["size"] and sha(raw) == expected
                and hashlib.sha1(b"blob " + str(len(raw)).encode("ascii") + b"\0" + raw,
                                 usedforsecurity=False).hexdigest() == oid,
                "reviewed source or Git blob digest mismatch")
        files[path] = {"sha256": expected, "git_blob": oid, "mode": entry["mode"]}
    return files

def job_results(response, p, run_id, attempt, run):
    jobs = response.get("jobs")
    require(isinstance(jobs, list) and type(response.get("total_count")) is int
            and response["total_count"] == len(jobs) and 1 <= len(jobs) <= 100,
            "incomplete or oversized job list")
    by_name = {}
    seen_ids = set()
    for job in jobs:
        require(isinstance(job, dict) and label(job.get("name")) and number(job.get("id"))
                and job["id"] not in seen_ids and job["name"] not in by_name
                and number(job.get("run_id")) and job["run_id"] == run_id
                and number(job.get("run_attempt")) and job["run_attempt"] == attempt
                and job.get("head_sha") == p["revision"], "ambiguous or unrelated job")
        by_name[job["name"]] = job
        seen_ids.add(job["id"])
    results = {}
    for check, rule in sorted(p["checks"].items()):
        job = by_name.get(rule["job"])
        require(job is not None and job.get("status") == "completed"
                and job.get("conclusion") == "success", "required job did not succeed")
        start, end = timestamp(job.get("started_at")), timestamp(job.get("completed_at"))
        require(timestamp(run["run_started_at"]) <= start <= end <= timestamp(run["updated_at"]),
                "job timestamps outside run attempt")
        steps = job.get("steps")
        require(isinstance(steps, list) and 1 <= len(steps) <= 256, "invalid step list")
        observed = {}
        step_numbers = set()
        for step in steps:
            require(isinstance(step, dict) and label(step.get("name")) and number(step.get("number"))
                    and step["number"] not in step_numbers, "invalid or ambiguous step")
            step_numbers.add(step["number"])
            observed.setdefault(step["name"], []).append(step)
        selected = []
        for name in rule["steps"]:
            entries = observed.get(name, [])
            require(len(entries) == 1 and entries[0].get("status") == "completed"
                    and entries[0].get("conclusion") == "success", "required step missing, skipped or failed")
            selected.append({key: entries[0][key] for key in ("name", "number", "status", "conclusion")})
        results[check] = {"job_id": job["id"], "job": job["name"], "conclusion": "success",
                          "started_at": job["started_at"], "completed_at": job["completed_at"], "steps": selected}
    return results


def collect(api, p, run_id, attempt, now=None):
    require(number(run_id) and number(attempt), "invalid run or attempt")
    references_reported = False

    def read_run(endpoint):
        nonlocal references_reported
        response = api.get(endpoint)
        summary = run_summary(response, p, run_id, attempt, time.time() if now is None else now)
        if response.get("referenced_workflows") == []:
            references_reported = True
        return summary

    prefix = f"/actions/runs/{run_id}"
    latest = read_run(prefix)
    base = prefix + f"/attempts/{attempt}"
    exact = read_run(base)
    require(latest == exact, "attempt changed or inconsistent metadata")
    files = source_pins(api, p)
    checks = job_results(api.get(base + "/jobs?per_page=100&page=1"), p, run_id, attempt, exact)
    require(latest == read_run(prefix),
            "run changed during evidence collection")
    require(references_reported, "no response reported workflow references for this attempt")
    return canonical({"format": "pwf-ci-evidence-v1", "policy_sha256": sha(canonical(p)),
                      "repo": p["repo"], "ci_run": ci_ref(p, run_id, attempt),
                      "run": exact, "files": files, "checks": checks})


def validate_challenge(raw, p, run_id, attempt, evidence, now=None):
    obj = parse(raw)
    require(raw == canonical(obj), "noncanonical controller challenge")
    now = int(time.time() if now is None else now)
    expected = {
        "format": "pwf-receipt-v3", "action": "verify", "job_id": p["job_id"],
        "repo": p["repo"], "run_id": p["controller_run_id"],
        "scope_sha256": p["scope_sha256"], "required_checks": sorted(p["checks"]),
        "revision": p["revision"], "evidence_sha256": None,
        "ci_run": ci_ref(p, run_id, attempt), "artifact_sha256": sha(evidence),
        "results": {key: "passed" for key in p["checks"]},
        **{role + "_key_sha256": p[role + "_key_sha256"] for role in KEY_ROLES},
    }
    fields = {"previous_head", "nonce", "generation", "approval_sha256", "issued_at", "expires_at"}
    require(set(obj) == set(expected) | fields and all(obj[k] == v for k, v in expected.items()),
            "challenge does not bind the reviewed policy and evidence")
    require(all(matches(SHA, obj[name]) for name in ("previous_head", "nonce", "approval_sha256")),
            "invalid challenge state binding")
    generation, issued, expires = (obj[name] for name in ("generation", "issued_at", "expires_at"))
    require(type(generation) is int and 3 <= generation <= 4095
            and type(issued) is int and type(expires) is int
            and 0 < expires - issued <= 3600 and issued <= now + 30
            and now < expires, "invalid or expired challenge")


def private_directory(value):
    p = Path(value)
    uid = os.geteuid()
    require(p.is_absolute() and p.anchor == "/" and ".." not in p.parts and len(p.parts) >= 2,
            "absolute private verifier directory required")
    for part in (p, *p.parents):
        info = part.lstat()
        require(stat.S_ISDIR(info.st_mode) and info.st_uid in (0, uid)
                and (not info.st_mode & 0o022 or info.st_uid == 0 and info.st_mode & stat.S_ISVTX),
                "untrusted verifier path")
    info = p.lstat()
    require(info.st_uid == uid and stat.S_IMODE(info.st_mode) == 0o700, "private verifier directory required")
    return p


def private_file(directory, name, limit):
    require(matches(FILE_PART, name) and name not in (".", ".."), "private basename required")
    fd = os.open(directory / name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    with os.fdopen(fd, "rb") as stream:
        before = os.fstat(fd)
        require(stat.S_ISREG(before.st_mode) and before.st_uid == os.geteuid()
                and before.st_nlink == 1 and stat.S_IMODE(before.st_mode) == 0o600
                and before.st_size <= limit, "unsafe verifier file")
        data = stream.read(limit + 1)
        after = os.fstat(fd)
        require(len(data) <= limit and len(data) == after.st_size
                and (before.st_size, before.st_mtime_ns, before.st_ctime_ns)
                == (after.st_size, after.st_mtime_ns, after.st_ctime_ns), "unstable verifier file")
    return data


def sign_challenge(raw, key, expected, directory):
    info = Path(OPENSSL).lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o6022,
            "trusted OpenSSL required")
    with tempfile.TemporaryDirectory(prefix=".ci-sign-", dir=directory) as tmp:
        path = Path(tmp)
        (path / "key.pem").write_bytes(key)
        (path / "challenge").write_bytes(raw)
        def run(*args):
            result = subprocess.run([OPENSSL, *args], cwd=path,
                                    env={"PATH": "/usr/bin:/bin", "LANG": "C", "OPENSSL_CONF": "/dev/null"},
                                    stdin=subprocess.DEVNULL, capture_output=True, timeout=5, check=False)
            require(result.returncode == 0, "OpenSSL refused signing operation")
            return result.stdout
        public = run("pkey", "-in", "key.pem", "-pubout", "-outform", "DER", "-passin", "pass:")
        require(len(public) == 44 and public.startswith(bytes.fromhex("302a300506032b6570032100"))
                and sha(public) == expected, "signer key does not match reviewed verifier fingerprint")
        signature = run("pkeyutl", "-sign", "-inkey", "key.pem", "-passin", "pass:", "-rawin", "-in", "challenge")
        require(len(signature) == 64, "unexpected Ed25519 signature length")
        return signature


def main():
    require(sys.platform == "linux" and os.geteuid() != 0, "dedicated non-root Linux verifier required")
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-dir", required=True)
    parser.add_argument("--policy", default="policy.json")
    parser.add_argument("--token-file")
    parser.add_argument("--run-id", type=int, required=True)
    parser.add_argument("--attempt", type=int, required=True)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("collect")
    sign = sub.add_parser("sign")
    sign.add_argument("--challenge", required=True)
    sign.add_argument("--key", default="verifier.pem")
    a = parser.parse_args()
    directory = private_directory(a.state_dir)
    p = policy_from(private_file(directory, a.policy, 65536))
    token = private_file(directory, a.token_file, 1024).decode("ascii").strip() if a.token_file else None
    api = GitHub(p["repo"], token)
    evidence = collect(api, p, a.run_id, a.attempt)
    if a.command == "collect":
        sys.stdout.buffer.write(evidence)
    else:
        raw = private_file(directory, a.challenge, 16384)
        validate_challenge(raw, p, a.run_id, a.attempt, evidence)
        key = private_file(directory, a.key, 4096)
        sys.stdout.buffer.write(sign_challenge(raw, key, p["verifier_key_sha256"], directory))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, TypeError, KeyError, IndexError, RecursionError,
            OverflowError, http.client.HTTPException, subprocess.SubprocessError):
        print("CI verifier: refused unsafe, stale, inconsistent or unavailable evidence; no signature issued",
              file=sys.stderr)
        sys.exit(1)
