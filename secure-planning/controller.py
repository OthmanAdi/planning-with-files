"""Operator-only lifecycle registry; no automatic execution or approval."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sqlite3
import stat
import sys
from pathlib import Path

ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,79}\Z")
SHA = re.compile(r"[0-9a-f]{64}\Z")
REV = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})\Z")
TERMINAL = {"completed", "cancelled"}
SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY, scope TEXT NOT NULL, checks TEXT NOT NULL,
    state TEXT NOT NULL, generation INTEGER NOT NULL,
    revision TEXT, evidence TEXT
);
CREATE TABLE IF NOT EXISTS audit (
    id TEXT NOT NULL, generation INTEGER NOT NULL, action TEXT NOT NULL,
    old_state TEXT, new_state TEXT NOT NULL, revision TEXT, evidence TEXT,
    at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(id, generation)
);
"""


def trusted_directory(value: str) -> Path:
    p = Path(value)
    if not p.is_absolute() or ".." in p.parts or p.anchor != "/" or len(p.parts) < 2:
        raise ValueError("explicit absolute state directory required")
    for part in (p, *p.parents):
        if not stat.S_ISDIR(part.lstat().st_mode):
            raise ValueError("linked or non-directory state path")
    info = p.lstat()
    if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
        raise ValueError("state directory must be owned by operator and mode 0700")
    return p


def check_private_file(path: Path) -> None:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o600):
        raise ValueError("unsafe registry file")


def receipt(path: str, directory: Path) -> tuple[dict, str]:
    if Path(path).parent != directory or Path(path).name in {"state.sqlite3", "state.sqlite3-journal", "state.sqlite3-wal", "state.sqlite3-shm"}:
        raise ValueError("receipt must be imported into the private state directory")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or info.st_uid != os.geteuid() or info.st_mode & 0o022
                or info.st_size > 65536):
            raise ValueError("receipt must be a bounded operator-owned regular file")
        raw = stream.read(65537)
        after = os.fstat(fd)
        if (len(raw) > 65536 or len(raw) != after.st_size
                or (info.st_mtime_ns, info.st_ctime_ns) != (after.st_mtime_ns, after.st_ctime_ns)):
            raise ValueError("receipt changed during read")
    def unique(pairs):
        result = {}
        for key, val in pairs:
            if key in result:
                raise ValueError("duplicate receipt key")
            result[key] = val
        return result
    parsed = json.loads(raw, object_pairs_hook=unique)
    if not isinstance(parsed, dict) or set(parsed) != {"scope_sha256", "revision", "checks"}:
        raise ValueError("invalid receipt schema")
    return parsed, hashlib.sha256(raw).hexdigest()


def transition(row: sqlite3.Row, args: argparse.Namespace, directory: Path) -> tuple[str, str | None, str | None]:
    state, revision, evidence = row["state"], row["revision"], row["evidence"]
    cmd = args.command
    if state in TERMINAL or args.expect != row["generation"]:
        raise ValueError("terminal state or stale generation")
    if cmd == "approve" and state == "draft" and args.scope_sha256 == row["scope"]:
        return "approved", None, None
    if cmd == "start" and state == "approved":
        return "executing", None, None
    if cmd == "submit" and state == "executing" and REV.fullmatch(args.revision):
        return "verifying", args.revision, None
    if cmd == "verify" and state == "verifying":
        data, hashed = receipt(args.receipt, directory)
        checks = {name: "passed" for name in json.loads(row["checks"])}
        if data != {"scope_sha256": row["scope"], "revision": revision, "checks": checks}:
            raise ValueError("receipt does not satisfy approved scope, revision and checks")
        return "verified", revision, hashed
    if cmd == "complete" and state == "verified" and args.revision == revision and args.evidence_sha256 == evidence:
        return "completed", revision, evidence
    if cmd == "reject" and state in {"verifying", "verified"}:
        return "executing", None, None
    if cmd == "block" and state == "executing":
        return "blocked", None, None
    if cmd == "resume" and state == "blocked":
        return "executing", None, None
    if cmd == "cancel":
        return "cancelled", revision, evidence
    raise ValueError("invalid transition or mismatched binding")


def main() -> int:
    if sys.platform != "linux":
        raise ValueError("Linux only")
    os.umask(0o077)
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--state-dir", required=True)
    p.add_argument("--id", required=True)
    sub = p.add_subparsers(dest="command", required=True)
    create = sub.add_parser("register")
    create.add_argument("--scope-sha256", required=True)
    create.add_argument("--check", required=True, action="append")
    sub.add_parser("status")
    for name in ("approve", "start", "submit", "verify", "complete", "reject", "block", "resume", "cancel"):
        action = sub.add_parser(name)
        action.add_argument("--expect", required=True, type=int)
        if name == "approve":
            action.add_argument("--scope-sha256", required=True)
        if name in ("submit", "complete"):
            action.add_argument("--revision", required=True)
        if name == "verify":
            action.add_argument("--receipt", required=True)
        if name == "complete":
            action.add_argument("--evidence-sha256", required=True)
    a = p.parse_args()
    if not ID.fullmatch(a.id):
        raise ValueError("invalid job ID")
    directory = trusted_directory(a.state_dir)
    database = directory / "state.sqlite3"
    for suffix in ("", "-journal", "-wal", "-shm"):
        check_private_file(Path(str(database) + suffix))
    if a.command != "register" and not database.is_file():
        raise ValueError("registry not initialized")
    with sqlite3.connect(database, timeout=3, isolation_level=None) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA trusted_schema=OFF")
        if a.command == "register":
            if (not SHA.fullmatch(a.scope_sha256) or len(a.check) > 32
                    or len(set(a.check)) != len(a.check) or not all(ID.fullmatch(c) for c in a.check)):
                raise ValueError("invalid approved scope reference or checks")
            db.executescript(SCHEMA)
            db.execute("BEGIN IMMEDIATE")
            db.execute("INSERT INTO jobs VALUES (?, ?, ?, 'draft', 0, NULL, NULL)",
                       (a.id, a.scope_sha256, json.dumps(sorted(a.check))))
            db.execute("INSERT INTO audit (id,generation,action,old_state,new_state) VALUES (?,0,'register',NULL,'draft')", (a.id,))
        else:
            db.execute("BEGIN IMMEDIATE" if a.command != "status" else "BEGIN")
            row = db.execute("SELECT * FROM jobs WHERE id=?", (a.id,)).fetchone()
            if row is None:
                raise ValueError("unknown job")
            if a.command != "status":
                state, revision, evidence = transition(row, a, directory)
                new_generation = row["generation"] + 1
                db.execute("UPDATE jobs SET state=?,generation=?,revision=?,evidence=? WHERE id=?",
                           (state, new_generation, revision, evidence, a.id))
                db.execute("INSERT INTO audit (id,generation,action,old_state,new_state,revision,evidence) VALUES (?,?,?,?,?,?,?)",
                           (a.id, new_generation, a.command, row["state"], state, revision, evidence))
        result = dict(db.execute("SELECT * FROM jobs WHERE id=?", (a.id,)).fetchone())
        db.commit()
    result["checks"] = json.loads(result["checks"])
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, TypeError, RecursionError, sqlite3.Error):
        print("secure-planning controller: refused invalid, unsafe, stale or unavailable state", file=sys.stderr)
        sys.exit(1)
