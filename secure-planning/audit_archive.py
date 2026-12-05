"""V6: verify anchored audit exports and retain complete evidence in S3 Object Lock.

Run under a dedicated archive UID, not the agent/controller/witness UID.
The anchor and signer fingerprints must come from independent trusted records.
No cloud resource is created or modified except an explicitly requested PUT.
"""
from __future__ import annotations

import argparse
import base64
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import pwd
import re
import stat
import subprocess
import sys
import tempfile

MAX = 32 * 1024 * 1024
MAX_ARTIFACT = 4 * 1024 * 1024
ROLES = {"approve": "approver", "verify": "verifier", "complete": "reviewer"}
SHA = re.compile(r"[0-9a-f]{64}\Z")
ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,79}\Z")
# -I intentionally excludes caller-controlled import paths.
spec = importlib.util.spec_from_file_location("_pwf_controller",
    Path(__file__).resolve().with_name("controller.py"))
controller = importlib.util.module_from_spec(spec)
spec.loader.exec_module(controller)
canonical, parse, digest = controller.canonical, controller.parse_json, controller.digest


def need(ok, msg):
    if not ok:
        raise ValueError(msg)


def valid_sha(value):
    return isinstance(value, str) and SHA.fullmatch(value) is not None


def read_private(directory, name, limit):
    need(isinstance(name, str) and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}", name),
         "private basename required")
    fd = os.open(directory / name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    with os.fdopen(fd, "rb") as f:
        a = os.fstat(f.fileno())
        need(stat.S_ISREG(a.st_mode) and a.st_uid == os.geteuid() and a.st_nlink == 1
             and stat.S_IMODE(a.st_mode) == 0o600 and a.st_size <= limit, "unsafe private file")
        raw = f.read(limit + 1)
        b = os.fstat(f.fileno())
        need(len(raw) <= limit and len(raw) == b.st_size and
             (a.st_size, a.st_mtime_ns, a.st_ctime_ns) == (b.st_size, b.st_mtime_ns, b.st_ctime_ns),
             "unstable private file")
    return raw


def policy(raw):
    p = parse(raw)
    need(set(p) == {"repo", "job_id", "run_id", "generation", "head", "scope_sha256", "keys"},
         "invalid archive policy")
    need(isinstance(p["repo"], str) and controller.REPO.fullmatch(p["repo"])
         and all(x not in (".", "..") for x in p["repo"].split("/"))
         and isinstance(p["job_id"], str) and ID.fullmatch(p["job_id"])
         and all(valid_sha(p[k]) for k in ("head", "run_id", "scope_sha256"))
         and type(p["generation"]) is int and 0 <= p["generation"] <= controller.MAX_GENERATION,
         "invalid archive identity")
    keys = p["keys"]
    need(isinstance(keys, dict) and set(keys) == set(ROLES.values())
         and all(valid_sha(v) for v in keys.values()) and len(set(keys.values())) == 3,
         "invalid independent signer pins")
    return p


def verify_export(raw, p, directory):
    obj = parse(raw)
    need(len(raw) <= MAX and raw == canonical(obj)
         and set(obj) == {"format", "head", "keys", "records"}
         and obj["format"] == "pwf-audit-export-v1" and obj["head"] == p["head"],
         "invalid export or external anchor mismatch")
    keys = obj["keys"]
    need(isinstance(keys, dict) and set(keys) == set(p["keys"]), "missing keys")
    der = {}
    for role, key in keys.items():
        need(isinstance(key, str) and re.fullmatch(r"[0-9a-f]{88}", key), "invalid key encoding")
        der[role] = bytes.fromhex(key)
        need(der[role].startswith(controller.ED25519_DER_PREFIX)
             and digest(der[role]) == p["keys"][role], "untrusted signer")
    records = obj["records"]
    need(isinstance(records, list) and len(records) == p["generation"] + 1, "generation mismatch")
    fields = {"id", "scope", "checks", "state", "generation", "run_id", "nonce", "revision",
              "approval", "evidence", "completion", "ci_run", "artifact", "repo",
              *(role + "_key_sha256" for role in der)}
    mutable = {"revision", "approval", "evidence", "completion", "ci_run", "artifact"}
    previous, last = None, None
    required = {p["scope_sha256"]}
    nonces = set()
    for n, record in enumerate(records):
        need(isinstance(record, dict) and set(record) == {"format", "action", "previous", "state",
                                                         "receipt_sha256", "authorization"}
             and record["format"] == "pwf-audit-v3" and record["previous"] == previous,
             "broken audit chain")
        state, action = record["state"], record["action"]
        need(isinstance(state, dict) and set(state) == fields
             and type(state["generation"]) is int and state["generation"] == n
             and state["id"] == p["job_id"] and state["repo"] == p["repo"]
             and state["run_id"] == p["run_id"] and state["scope"] == p["scope_sha256"]
             and valid_sha(state["nonce"]) and state["nonce"] not in nonces
             and all(state[r + "_key_sha256"] == p["keys"][r] for r in der),
             "invalid audit state")
        nonces.add(state["nonce"])
        checks = state["checks"]
        need(isinstance(checks, list) and 1 <= len(checks) <= 32
             and all(isinstance(c, str) and ID.fullmatch(c) for c in checks)
             and checks == sorted(set(checks)), "invalid check list")
        auth, receipt = record["authorization"], record["receipt_sha256"]
        if n == 0:
            need(action == "register" and state["state"] == "draft"
                 and all(state[k] is None for k in mutable) and auth is None and receipt is None,
                 "invalid initial state")
        else:
            need(checks == last["checks"] and last["state"] not in controller.TERMINAL,
                 "changed checks or terminal state")
            update = {k: last[k] for k in mutable}
            if action in ROLES:
                role = ROLES[action]
                need(isinstance(auth, dict) and set(auth) == {"payload", "signature", "signer_sha256"}
                     and isinstance(auth["payload"], str) and isinstance(auth["signature"], str)
                     and re.fullmatch(r"[0-9a-f]{128}", auth["signature"])
                     and auth["signer_sha256"] == p["keys"][role], "invalid signed receipt")
                payload = auth["payload"].encode("ascii")
                data = parse(payload)
                need(digest(payload) == receipt and type(data["issued_at"]) is int
                     and type(data["expires_at"]) is int
                     and 0 < data["expires_at"] - data["issued_at"] <= controller.MAX_TTL,
                     "invalid receipt lifetime or digest")
                row = dict(last, checks=json.dumps(checks), head=previous)
                row.update({r + "_key": der[r] for r in der})
                expected = controller.expected_payload(row, action, data["issued_at"], data["expires_at"],
                                                       data["ci_run"], data["artifact_sha256"])
                need(payload == canonical(expected), "receipt not bound to predecessor")
                controller.verify_signature(der[role], payload, bytes.fromhex(auth["signature"]), directory)
                if action == "approve":
                    target, update["approval"] = "approved", receipt
                elif action == "verify":
                    target, update["evidence"] = "verified", receipt
                    update["ci_run"], update["artifact"] = data["ci_run"], data["artifact_sha256"]
                    required.add(update["artifact"])
                else:
                    target, update["completion"] = "completed", receipt
            else:
                need(auth is None and receipt is None, "unexpected authorization")
                old = last["state"]
                if action == "start" and old == "approved":
                    target = "executing"
                elif action == "submit" and old == "executing":
                    need(isinstance(state["revision"], str) and controller.REV.fullmatch(state["revision"]),
                         "invalid revision")
                    target, update["revision"] = "verifying", state["revision"]
                elif action == "reject" and old in {"verifying", "verified"}:
                    target = "executing"
                    for k in ("revision", "evidence", "completion", "ci_run", "artifact"):
                        update[k] = None
                elif action == "block" and old == "executing":
                    target = "blocked"
                elif action == "resume" and old == "blocked":
                    target = "executing"
                elif action == "cancel":
                    target = "cancelled"
                else:
                    raise ValueError("invalid transition")
            need(state["state"] == target and all(state[k] == v for k, v in update.items()),
                 "unexpected state mutation")
        previous = digest(canonical(record))
        last = state
    need(previous == p["head"], "external head mismatch")
    return required


def build_bundle(export, policy_raw, directory):
    p = policy(policy_raw)
    required = verify_export(export, p, directory)
    artifacts = {}
    total = len(export)
    for key in sorted(required):
        raw = read_private(directory, key, MAX_ARTIFACT)
        need(digest(raw) == key, "artifact or approved scope hash mismatch")
        encoded = base64.b64encode(raw).decode("ascii")
        total += len(encoded) + 256
        need(total <= MAX, "archive exceeds bound")
        artifacts[key] = encoded
    result = canonical({"format": "pwf-archive-v1", "policy": p, "audit": parse(export),
                        "artifacts": artifacts})
    need(len(result) <= MAX, "archive exceeds bound")
    return result


def validate_bundle(raw, p, directory):
    obj = parse(raw)
    need(len(raw) <= MAX and raw == canonical(obj)
         and set(obj) == {"format", "policy", "audit", "artifacts"}
         and obj["format"] == "pwf-archive-v1" and canonical(obj["policy"]) == canonical(p),
         "invalid archive bundle")
    required = verify_export(canonical(obj["audit"]), p, directory)
    artifacts = obj["artifacts"]
    need(isinstance(artifacts, dict) and set(artifacts) == required, "missing or unexpected artifacts")
    for key, encoded in artifacts.items():
        need(isinstance(encoded, str) and len(encoded) <= (MAX_ARTIFACT + 2) // 3 * 4,
             "invalid artifact encoding")
        value = base64.b64decode(encoded, validate=True)
        need(len(value) <= MAX_ARTIFACT and digest(value) == key
             and base64.b64encode(value).decode("ascii") == encoded, "invalid artifact")
    return digest(raw)


def retention(value):
    need(isinstance(value, str), "retention required")
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    need(dt.tzinfo is not None, "retention timezone required")
    return dt.astimezone(timezone.utc)


def trusted_aws(path):
    p = Path(path)
    need(p.is_absolute() and ".." not in p.parts, "absolute trusted AWS CLI required")
    p = p.resolve(strict=True)
    for node in (p, *p.parents):
        st = node.lstat()
        need(st.st_uid == 0 and not st.st_mode & 0o6022
             and (stat.S_ISREG(st.st_mode) if node == p else stat.S_ISDIR(st.st_mode)),
             "untrusted AWS CLI path")
    return str(p)


class S3:
    def __init__(self, args):
        need(re.fullmatch(r"[a-z0-9][a-z0-9-]{1,61}[a-z0-9]", args.bucket)
             and re.fullmatch(r"[0-9]{12}", args.owner)
             and re.fullmatch(r"[a-z]{2}(?:-[a-z]+)+-[0-9]", args.region)
             and not args.region.startswith(("cn-", "us-gov-")), "invalid commercial S3 target")
        self.bucket, self.owner, self.region = args.bucket, args.owner, args.region
        self.aws = trusted_aws(args.aws)
        self.env = {"PATH": "/usr/bin:/bin", "HOME": pwd.getpwuid(os.geteuid()).pw_dir,
                    "LANG": "C.UTF-8", "AWS_EC2_METADATA_DISABLED": "true",
                    "AWS_IGNORE_CONFIGURED_ENDPOINT_URLS": "true", "AWS_PAGER": ""}

    def call(self, action, *args):
        out = subprocess.run([self.aws, "--no-cli-pager", "--output", "json",
                              "--region", self.region, "--endpoint-url",
                              "https://s3." + self.region + ".amazonaws.com", "s3api", action,
                              "--bucket", self.bucket, "--expected-bucket-owner", self.owner, *args],
                             env=self.env, cwd="/", stdin=subprocess.DEVNULL,
                             capture_output=True, timeout=120, check=True)
        need(len(out.stdout) <= 65536, "oversized AWS response")
        return parse(out.stdout)

    def preflight(self):
        cfg = self.call("get-object-lock-configuration")
        need(cfg.get("ObjectLockConfiguration", {}).get("ObjectLockEnabled") == "Enabled",
             "bucket lacks Object Lock")
        need(self.call("get-bucket-versioning").get("Status") == "Enabled",
             "bucket versioning not enabled")
        access = self.call("get-public-access-block").get("PublicAccessBlockConfiguration")
        required = ("BlockPublicAcls", "IgnorePublicAcls", "BlockPublicPolicy", "RestrictPublicBuckets")
        need(isinstance(access, dict) and all(access.get(k) is True for k in required),
             "all four bucket public-access protections required")
        ownership = self.call("get-bucket-ownership-controls").get("OwnershipControls")
        need(isinstance(ownership, dict) and ownership.get("Rules") == [
            {"ObjectOwnership": "BucketOwnerEnforced"}], "bucket-owner-enforced ownership required")


def object_key(p, raw):
    return "pwf/" + p["repo"] + "/" + p["job_id"] + "/" + p["run_id"] + "/" + p["head"] + "/" + digest(raw) + ".json"


def store(s3, raw, p, until, directory, version=None):
    need(until > datetime.now(timezone.utc), "retention must be in the future")
    checksum = base64.b64encode(hashlib.sha256(raw).digest()).decode("ascii")
    key = object_key(p, raw)
    s3.preflight()
    with tempfile.TemporaryDirectory(prefix=".worm-", dir=directory) as tmp:
        path = Path(tmp)
        if version is None:
            payload = path / "bundle.json"
            payload.write_bytes(raw)
            result = s3.call("put-object", "--key", key, "--body", str(payload),
                             "--if-none-match", "*", "--object-lock-mode", "COMPLIANCE",
                             "--object-lock-retain-until-date", until.isoformat(),
                             "--checksum-algorithm", "SHA256", "--checksum-sha256", checksum,
                             "--server-side-encryption", "AES256", "--content-type", "application/json")
            version = result.get("VersionId")
            need(result.get("ChecksumSHA256") == checksum, "upload checksum mismatch")
        need(isinstance(version, str) and 1 <= len(version) <= 1024 and version != "null"
             and not version.startswith("-") and all(32 < ord(c) < 127 for c in version),
             "missing or invalid immutable version ID")
        opts = ("--key", key, "--version-id", version, "--checksum-mode", "ENABLED")
        head = s3.call("head-object", *opts)
        need(head.get("VersionId") == version and head.get("ContentLength") == len(raw)
             and head.get("ChecksumSHA256") == checksum and head.get("ObjectLockMode") == "COMPLIANCE"
             and head.get("ServerSideEncryption") == "AES256"
             and retention(head.get("ObjectLockRetainUntilDate")) >= until,
             "version checksum, encryption, retention or mode mismatch")
        copy = path / "readback"
        got = s3.call("get-object", *opts, str(copy))
        need(got.get("VersionId") == version and got.get("ChecksumSHA256") == checksum
             and got.get("ServerSideEncryption") == "AES256"
             and copy.stat().st_size == len(raw) and copy.read_bytes() == raw, "version readback mismatch")
    return {"format": "pwf-worm-receipt-v1", "bucket": s3.bucket, "owner": s3.owner,
            "region": s3.region, "key": key, "version_id": version, "sha256": digest(raw),
            "retention_mode": "COMPLIANCE", "retain_until": head["ObjectLockRetainUntilDate"]}


def main():
    need(sys.platform == "linux" and os.geteuid() != 0, "non-root archive account required")
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-dir", required=True)
    parser.add_argument("--policy", required=True)
    sub = parser.add_subparsers(dest="command", required=True)
    b = sub.add_parser("bundle")
    b.add_argument("--export", required=True)
    for name in ("check", "put", "verify-version"):
        cmd = sub.add_parser(name)
        cmd.add_argument("--bundle", required=True)
        if name != "check":
            for field in ("bucket", "owner", "region", "retain-until"):
                cmd.add_argument("--" + field, required=True)
            cmd.add_argument("--aws", default="/usr/local/bin/aws")
        if name == "verify-version":
            cmd.add_argument("--version", required=True)
    a = parser.parse_args()
    directory = controller.trusted_directory(a.state_dir)
    policy_raw = read_private(directory, a.policy, 65536)
    p = policy(policy_raw)
    if a.command == "bundle":
        sys.stdout.buffer.write(build_bundle(read_private(directory, a.export, MAX), policy_raw, directory))
    else:
        raw = read_private(directory, a.bundle, MAX)
        checksum = validate_bundle(raw, p, directory)
        result = {"sha256": checksum, "head": p["head"], "generation": p["generation"]}
        if a.command != "check":
            result = store(S3(a), raw, p, retention(a.retain_until), directory, getattr(a, "version", None))
        sys.stdout.buffer.write(canonical(result))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError,
            RecursionError, subprocess.SubprocessError):
        print("archive: refused; no verified archive receipt issued", file=sys.stderr)
        sys.exit(1)
