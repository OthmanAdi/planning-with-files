"""Operator-only lifecycle registry with role-separated Ed25519 receipts and external checkpoints (Linux)."""
from __future__ import annotations

import argparse
from contextlib import closing
import hashlib
import json
import os
import re
import secrets
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,79}\Z")
SHA = re.compile(r"[0-9a-f]{64}\Z")
REV = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})\Z")
RUN_REF = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,159}\Z")
ED25519_DER_PREFIX = bytes.fromhex("302a300506032b6570032100")
SCHEMA_VERSION = 3
MAX_GENERATION = 4095
MAX_RECORD_BYTES = 65536
MAX_EXPORT_RECORD_BYTES = 24 * 1024 * 1024
REPO = re.compile(r"github\.com/[a-z0-9_.-]{1,100}/[a-z0-9_.-]{1,100}\Z")
MAX_TTL = 3600
TERMINAL = {"completed", "cancelled"}
SIGNED = {"approve": "draft", "verify": "verifying", "complete": "verified"}
SCHEMA = (
    "CREATE TABLE jobs (id TEXT PRIMARY KEY, scope TEXT NOT NULL, checks TEXT NOT NULL, "
    "state TEXT NOT NULL, generation INTEGER NOT NULL, run_id TEXT NOT NULL, nonce TEXT NOT NULL, "
    "approver_key BLOB NOT NULL, verifier_key BLOB NOT NULL, revision TEXT, approval TEXT, "
    "evidence TEXT, completion TEXT, ci_run TEXT, artifact TEXT, repo TEXT NOT NULL, "
    "reviewer_key BLOB NOT NULL, head TEXT NOT NULL)",
    "CREATE TABLE audit (id TEXT NOT NULL, generation INTEGER NOT NULL, action TEXT NOT NULL, "
    "old_state TEXT, new_state TEXT NOT NULL, revision TEXT, receipt TEXT, "
    "at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, record BLOB NOT NULL, hash TEXT NOT NULL, "
    "PRIMARY KEY(id, generation))",
)


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def token() -> str:
    return secrets.token_hex(32)


def trusted_directory(value: str) -> Path:
    p = Path(value)
    uid = os.geteuid()
    if not p.is_absolute() or ".." in p.parts or p.anchor != "/" or len(p.parts) < 2:
        raise ValueError("explicit absolute state directory required")
    for part in (p, *p.parents):
        info = part.lstat()
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid not in (0, uid)
                or (info.st_mode & 0o022 and not (info.st_uid == 0 and info.st_mode & stat.S_ISVTX))):
            raise ValueError("untrusted state directory ancestor")
    info = p.lstat()
    if info.st_uid != uid or stat.S_IMODE(info.st_mode) != 0o700:
        raise ValueError("private operator directory required")
    return p


def check_private_file(path: Path) -> None:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o600):
        raise ValueError("unsafe registry file")


def read_import(value: str, directory: Path, limit: int) -> bytes:
    p = Path(value)
    if p.parent != directory or p.name.startswith("state.sqlite3"):
        raise ValueError("import files must be in the operator directory")
    fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    with os.fdopen(fd, "rb") as stream:
        before = os.fstat(fd)
        if (not stat.S_ISREG(before.st_mode) or before.st_nlink != 1
                or before.st_uid != os.geteuid() or before.st_mode & 0o022 or before.st_size > limit):
            raise ValueError("unsafe import file")
        raw = stream.read(limit + 1)
        after = os.fstat(fd)
        if (len(raw) > limit or len(raw) != after.st_size
                or (before.st_size, before.st_mtime_ns, before.st_ctime_ns)
                != (after.st_size, after.st_mtime_ns, after.st_ctime_ns)):
            raise ValueError("unstable import file")
    return raw


def public_key(value: str, directory: Path) -> bytes:
    raw = read_import(value, directory, 44)
    if len(raw) != 44 or not raw.startswith(ED25519_DER_PREFIX):
        raise ValueError("expected Ed25519 SPKI DER public key")
    return raw


def parse_json(raw: bytes) -> dict:
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate JSON key")
            result[key] = value
        return result
    def reject_constant(_):
        raise ValueError("invalid JSON constant")
    result = json.loads(raw.decode("utf-8", "strict"), object_pairs_hook=unique,
                        parse_constant=reject_constant)
    if not isinstance(result, dict):
        raise ValueError("receipt must be a JSON object")
    return result


def canonical(value: dict) -> bytes:
    return json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":"),
                      allow_nan=False).encode("ascii") + b"\n"


def expected_payload(row, action, issued, expires, ci_run=None, artifact=None):
    if SIGNED.get(action) != row["state"]:
        raise ValueError("receipt action not valid in current state")
    checks = json.loads(row["checks"])
    if action == "verify":
        if not isinstance(ci_run, str) or not RUN_REF.fullmatch(ci_run):
            raise ValueError("invalid CI run reference")
        if not isinstance(artifact, str) or not SHA.fullmatch(artifact):
            raise ValueError("invalid CI artifact digest")
    elif ci_run is not None or artifact is not None:
        raise ValueError("CI fields are only valid for verification")
    return {
        "format": "pwf-receipt-v3", "action": action, "job_id": row["id"],
        "repo": row["repo"], "previous_head": row["head"],
        "run_id": row["run_id"], "nonce": row["nonce"], "generation": row["generation"],
        "scope_sha256": row["scope"], "required_checks": checks,
        "approver_key_sha256": digest(row["approver_key"]),
        "verifier_key_sha256": digest(row["verifier_key"]),
        "reviewer_key_sha256": digest(row["reviewer_key"]), "revision": row["revision"],
        "approval_sha256": row["approval"], "evidence_sha256": row["evidence"],
        "issued_at": issued, "expires_at": expires, "ci_run": ci_run,
        "artifact_sha256": artifact,
        "results": {name: "passed" for name in checks} if action == "verify" else None,
    }


def verify_signature(key: bytes, payload: bytes, signature: bytes, directory: Path) -> None:
    if len(signature) != 64:
        raise ValueError("invalid Ed25519 signature length")
    # Absolute executable and a minimal environment; never use a workspace tool.
    with tempfile.TemporaryDirectory(prefix=".verify-", dir=directory) as tmp:
        base = Path(tmp)
        for name, data in (("key.der", key), ("payload", payload), ("signature", signature)):
            (base / name).write_bytes(data)
        result = subprocess.run(
            ["/usr/bin/openssl", "pkeyutl", "-verify", "-pubin", "-keyform", "DER",
             "-inkey", str(base / "key.der"), "-rawin", "-in", str(base / "payload"),
             "-sigfile", str(base / "signature")],
            cwd=base, env={"PATH": "/usr/bin:/bin", "LANG": "C", "OPENSSL_CONF": "/dev/null"},
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=5, check=False,
        )
        if result.returncode:
            raise ValueError("invalid signature")


def signed_receipt(row, args, directory):
    raw = read_import(args.receipt, directory, 16384)
    signature = read_import(args.signature, directory, 64)
    data = parse_json(raw)
    issued, expires = data.get("issued_at"), data.get("expires_at")
    now = int(time.time())
    if (type(issued) is not int or type(expires) is not int
            or not 0 < expires - issued <= MAX_TTL or issued > now + 30 or not now < expires):
        raise ValueError("expired or invalid receipt lifetime")
    expected = expected_payload(row, args.command, issued, expires,
                                data.get("ci_run"), data.get("artifact_sha256"))
    # Canonical bytes reject duplicate fields, alternative types and extra claims.
    if raw != canonical(expected):
        raise ValueError("receipt does not match current challenge")
    role = {"approve": "approver_key", "verify": "verifier_key", "complete": "reviewer_key"}[args.command]
    key = row[role]
    verify_signature(key, raw, signature, directory)
    if time.time() >= expires:
        raise ValueError("receipt expired during signature verification")
    return data, digest(raw), {"payload": raw.decode("ascii"), "signature": signature.hex(),
                               "signer_sha256": digest(key)}


def transition(row, args, directory):
    cmd = args.command
    state = row["state"]
    if state in TERMINAL or args.expect != row["generation"]:
        raise ValueError("terminal state or stale generation")
    update = {name: row[name] for name in ("revision", "approval", "evidence", "completion", "ci_run", "artifact")}
    signed = authorization = None
    if cmd in SIGNED:
        data, signed, authorization = signed_receipt(row, args, directory)
        if cmd == "approve":
            state, update["approval"] = "approved", signed
        elif cmd == "verify":
            state, update["evidence"] = "verified", signed
            update["ci_run"], update["artifact"] = data["ci_run"], data["artifact_sha256"]
        else:
            state, update["completion"] = "completed", signed
    elif cmd == "start" and state == "approved":
        state = "executing"
    elif cmd == "submit" and state == "executing" and REV.fullmatch(args.revision):
        state, update["revision"] = "verifying", args.revision
    elif cmd == "reject" and state in {"verifying", "verified"}:
        state = "executing"
        for name in ("revision", "evidence", "completion", "ci_run", "artifact"):
            update[name] = None
    elif cmd == "block" and state == "executing":
        state = "blocked"
    elif cmd == "resume" and state == "blocked":
        state = "executing"
    elif cmd == "cancel":
        state = "cancelled"
    else:
        raise ValueError("invalid transition")
    return state, update, signed, authorization


def initialize(db, command):
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version == SCHEMA_VERSION:
        return
    if (command != "register" or version != 0
            or db.execute("SELECT 1 FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%' LIMIT 1").fetchone()):
        raise ValueError("unsupported registry schema; use a new v3 state directory")
    for sql in SCHEMA:
        db.execute(sql)
    db.execute("PRAGMA user_version=3")


def public_row(row):
    result = dict(row)
    for name in ("approver_key", "verifier_key", "reviewer_key"):
        result[name + "_sha256"] = digest(result.pop(name))
    result["checks"] = json.loads(result["checks"])
    return result


def audit_state(row):
    state = public_row(row)
    state.pop("head")
    return state


def append_audit(db, row, action, previous, old_state, receipt=None, authorization=None):
    data = canonical({"format": "pwf-audit-v3", "action": action, "previous": previous,
                      "state": audit_state(row), "receipt_sha256": receipt,
                      "authorization": authorization})
    head = digest(data)
    db.execute("INSERT INTO audit (id,generation,action,old_state,new_state,revision,receipt,record,hash) "
               "VALUES (?,?,?,?,?,?,?,?,?)",
               (row["id"], row["generation"], action, old_state, row["state"], row["revision"], receipt, data, head))
    db.execute("UPDATE jobs SET head=? WHERE id=?", (head, row["id"]))


def check_audit(db, row, anchor=None):
    if not 0 <= row["generation"] <= MAX_GENERATION:
        raise ValueError("invalid audit generation")
    previous = None
    count = 0
    found = anchor is None
    last = None
    size = 0
    for entry in db.execute("SELECT * FROM audit WHERE id=? ORDER BY generation", (row["id"],)):
        size += len(entry["record"])
        if count > MAX_GENERATION or len(entry["record"]) > MAX_RECORD_BYTES:
            raise ValueError("audit limit exceeded")
        data = parse_json(entry["record"])
        state = data["state"]
        if (entry["generation"] != count or state["generation"] != count or state["id"] != row["id"]
                or state["run_id"] != row["run_id"] or state["repo"] != row["repo"]
                or data["format"] != "pwf-audit-v3" or data["previous"] != previous
                or data["action"] != entry["action"] or state["state"] != entry["new_state"]
                or entry["old_state"] != (last["state"] if last else None)
                or state["revision"] != entry["revision"] or data["receipt_sha256"] != entry["receipt"]
                or canonical(data) != entry["record"] or digest(entry["record"]) != entry["hash"]):
            raise ValueError("audit chain mismatch")
        previous = entry["hash"]
        found |= previous == anchor
        last = state
        count += 1
    if not found or count != row["generation"] + 1 or previous != row["head"] or last != audit_state(row):
        raise ValueError("external checkpoint missing or inconsistent audit state")
    return {"id": row["id"], "run_id": row["run_id"], "repo": row["repo"],
            "generation": row["generation"], "head": row["head"], "entries": count,
            "terminal_only": (row["generation"] >= MAX_GENERATION - 1
                              or size > MAX_EXPORT_RECORD_BYTES - 2 * MAX_RECORD_BYTES)}


def export_audit(db, row, anchor):
    """Return an exact snapshot, bound to an independently supplied current head."""
    if not SHA.fullmatch(anchor) or anchor != row["head"]:
        raise ValueError("export requires the exact current external checkpoint")
    check_audit(db, row, anchor)
    records = []
    size = 0
    for entry in db.execute("SELECT record FROM audit WHERE id=? ORDER BY generation", (row["id"],)):
        size += len(entry["record"])
        if size > MAX_EXPORT_RECORD_BYTES:
            raise ValueError("audit export exceeds size limit")
        records.append(parse_json(entry["record"]))
    result = {"format": "pwf-audit-export-v1", "head": anchor,
              "keys": {role: row[role + "_key"].hex()
                       for role in ("approver", "verifier", "reviewer")},
              "records": records}
    return canonical(result)


def checkpoint(row, args):
    if args.expect != row["generation"] or args.expect_head != row["head"]:
        raise ValueError("stale generation or external checkpoint")
    if row["generation"] >= MAX_GENERATION:
        raise ValueError("transition limit reached")


def main() -> int:
    if sys.platform != "linux" or os.geteuid() == 0:
        raise ValueError("Linux non-root operator required")
    os.umask(0o077)
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--state-dir", required=True)
    p.add_argument("--id", required=True)
    sub = p.add_subparsers(dest="command", required=True)
    create = sub.add_parser("register")
    create.add_argument("--scope-sha256", required=True)
    create.add_argument("--check", required=True, action="append")
    create.add_argument("--approver-key", required=True)
    create.add_argument("--verifier-key", required=True)
    create.add_argument("--reviewer-key", required=True)
    create.add_argument("--repo", required=True)
    sub.add_parser("status")
    audit = sub.add_parser("audit")
    audit.add_argument("--anchor")
    export = sub.add_parser("export")
    export.add_argument("--anchor", required=True)
    challenge = sub.add_parser("challenge")
    challenge.add_argument("action", choices=SIGNED)
    challenge.add_argument("--expect", required=True, type=int)
    challenge.add_argument("--expect-head", required=True)
    challenge.add_argument("--ttl", type=int, default=900)
    challenge.add_argument("--ci-run")
    challenge.add_argument("--artifact-sha256")
    for name in (*SIGNED, "start", "submit", "reject", "block", "resume", "cancel"):
        action = sub.add_parser(name)
        action.add_argument("--expect", required=True, type=int)
        action.add_argument("--expect-head", required=True)
        if name in SIGNED:
            action.add_argument("--receipt", required=True)
            action.add_argument("--signature", required=True)
        if name == "submit":
            action.add_argument("--revision", required=True)
    args = p.parse_args()
    if not ID.fullmatch(args.id):
        raise ValueError("invalid job ID")
    directory = trusted_directory(args.state_dir)
    database = directory / "state.sqlite3"
    for suffix in ("", "-journal", "-wal", "-shm"):
        check_private_file(Path(str(database) + suffix))
    if args.command != "register" and not database.is_file():
        raise ValueError("registry not initialized")
    uri = database.as_uri() + ("?mode=rwc" if args.command == "register" else "?mode=rw")
    with closing(sqlite3.connect(uri, uri=True, timeout=3, isolation_level=None)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("BEGIN" if args.command in {"status", "challenge", "audit", "export"} else "BEGIN IMMEDIATE")
        initialize(db, args.command)
        if args.command == "register":
            if (not SHA.fullmatch(args.scope_sha256) or len(args.check) > 32
                    or len(set(args.check)) != len(args.check) or not all(ID.fullmatch(c) for c in args.check)):
                raise ValueError("invalid scope or checks")
            approver = public_key(args.approver_key, directory)
            verifier = public_key(args.verifier_key, directory)
            reviewer = public_key(args.reviewer_key, directory)
            if len({approver, verifier, reviewer}) != 3:
                raise ValueError("three distinct signer keys required")
            if not REPO.fullmatch(args.repo) or any(part in (".", "..") for part in args.repo.split("/")):
                raise ValueError("invalid repository identity")
            db.execute("INSERT INTO jobs (id,scope,checks,state,generation,run_id,nonce,approver_key,verifier_key,reviewer_key,repo,head) "
                       "VALUES (?,?,?,'draft',0,?,?,?,?,?,?,'')",
                       (args.id, args.scope_sha256, json.dumps(sorted(args.check)), token(), token(), approver, verifier, reviewer, args.repo))
            row = db.execute("SELECT * FROM jobs WHERE id=?", (args.id,)).fetchone()
            append_audit(db, row, "register", None, None)
        else:
            row = db.execute("SELECT * FROM jobs WHERE id=?", (args.id,)).fetchone()
            if row is None:
                raise ValueError("unknown job")
            if args.command == "audit":
                if args.anchor is not None and not SHA.fullmatch(args.anchor):
                    raise ValueError("invalid audit anchor")
                print(json.dumps(check_audit(db, row, args.anchor), sort_keys=True))
                return 0
            if args.command == "export":
                sys.stdout.buffer.write(export_audit(db, row, args.anchor))
                return 0
            if args.command != "status":
                checkpoint(row, args)
                audit_status = check_audit(db, row, args.expect_head)
                action = args.action if args.command == "challenge" else args.command
                if audit_status["terminal_only"] and action not in ("complete", "cancel"):
                    raise ValueError("remaining audit capacity is reserved for a terminal record")
            if args.command == "challenge":
                if not 1 <= args.ttl <= MAX_TTL:
                    raise ValueError("invalid challenge lifetime")
                now = int(time.time())
                result = expected_payload(row, args.action, now, now + args.ttl,
                                          args.ci_run, args.artifact_sha256)
                db.commit()
                sys.stdout.buffer.write(canonical(result))
                return 0
            if args.command != "status":
                state, update, signed, authorization = transition(row, args, directory)
                generation = row["generation"] + 1
                db.execute("UPDATE jobs SET state=?,generation=?,nonce=?,revision=?,approval=?,evidence=?,"
                           "completion=?,ci_run=?,artifact=? WHERE id=?",
                           (state, generation, token(), *update.values(), args.id))
                new = db.execute("SELECT * FROM jobs WHERE id=?", (args.id,)).fetchone()
                append_audit(db, new, args.command, row["head"], row["state"], signed, authorization)
        final = db.execute("SELECT * FROM jobs WHERE id=?", (args.id,)).fetchone()
        audit_status = check_audit(db, final)
        result = public_row(final)
        result["terminal_only"] = audit_status["terminal_only"]
        entry = db.execute("SELECT record FROM audit WHERE id=? AND generation=?", (args.id, final["generation"])).fetchone()
        event = parse_json(entry["record"])
        result["previous_head"], result["last_action"] = event["previous"], event["action"]
        if args.command in SIGNED:
            receipt = json.loads(event["authorization"]["payload"])
            if time.time() >= receipt["expires_at"]:
                raise ValueError("receipt expired before commit")
        db.commit()
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, TypeError, KeyError, IndexError, RecursionError, sqlite3.Error, subprocess.SubprocessError):
        print("secure-planning controller: refused invalid, unsafe, stale or unavailable state", file=sys.stderr)
        sys.exit(1)
