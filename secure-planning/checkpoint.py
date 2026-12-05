"""Independent, operator-managed monotonic checkpoint and pending reservation registry."""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import sys

SHA = re.compile(r"[0-9a-f]{64}\Z")
ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,79}\Z")
REPO = re.compile(r"github\.com/[a-z0-9_.-]{1,100}/[a-z0-9_.-]{1,100}\Z")
ACTIONS = ("approve", "start", "submit", "verify", "complete", "reject", "block", "resume", "cancel")
DB = "checkpoint.sqlite3"
SCHEMA = """CREATE TABLE IF NOT EXISTS checkpoints (
 repo TEXT NOT NULL, job TEXT NOT NULL, run_id TEXT NOT NULL,
 generation INTEGER NOT NULL, head TEXT NOT NULL, pending TEXT,
 PRIMARY KEY (repo, job));
CREATE TABLE IF NOT EXISTS history (
 repo TEXT NOT NULL, job TEXT NOT NULL, generation INTEGER NOT NULL,
 head TEXT NOT NULL, action TEXT NOT NULL, PRIMARY KEY (repo, job, generation));"""


def valid_repo(value):
    return isinstance(value, str) and REPO.fullmatch(value) and all(p not in (".", "..") for p in value.split("/"))


def private_directory(value):
    p = Path(value)
    uid = os.geteuid()
    if not p.is_absolute() or p.anchor != "/" or ".." in p.parts or len(p.parts) < 2:
        raise ValueError("explicit absolute directory required")
    for part in (p, *p.parents):
        info = part.lstat()
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid not in (0, uid)
                or (info.st_mode & 0o022 and not (info.st_uid == 0 and info.st_mode & stat.S_ISVTX))):
            raise ValueError("untrusted checkpoint directory")
    info = p.lstat()
    if info.st_uid != uid or stat.S_IMODE(info.st_mode) != 0o700:
        raise ValueError("private witness directory required")
    for suffix in ("", "-journal", "-wal", "-shm"):
        try:
            info = (p / (DB + suffix)).lstat()
        except FileNotFoundError:
            continue
        if not stat.S_ISREG(info.st_mode) or info.st_uid != uid or info.st_nlink != 1 or stat.S_IMODE(info.st_mode) != 0o600:
            raise ValueError("unsafe witness database")
    return p


def status_input(a):
    def unique(pairs):
        result = {}
        for k, v in pairs:
            if k in result:
                raise ValueError("duplicate input key")
            result[k] = v
        return result
    raw = sys.stdin.buffer.read(32769)
    if len(raw) > 32768:
        raise ValueError("input too large")
    data = json.loads(raw, object_pairs_hook=unique)
    if (not isinstance(data, dict) or data.get("repo") != a.repo or data.get("id") != a.id
            or not isinstance(data.get("run_id"), str) or not SHA.fullmatch(data["run_id"])
            or type(data.get("generation")) is not int or not 0 <= data["generation"] <= 4095
            or not isinstance(data.get("head"), str) or not SHA.fullmatch(data["head"]) or "previous_head" not in data
            or data.get("last_action") not in ("register", *ACTIONS)):
        raise ValueError("invalid controller response")
    return data


def main():
    if sys.platform != "linux" or os.geteuid() == 0:
        raise ValueError("Linux non-root witness required")
    os.umask(0o077)
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--state-dir", required=True)
    p.add_argument("--repo", required=True)
    p.add_argument("--id", required=True)
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("enroll")
    sub.add_parser("get")
    reserve = sub.add_parser("reserve")
    reserve.add_argument("--action", choices=ACTIONS, required=True)
    reserve.add_argument("--expect-head", required=True)
    sub.add_parser("commit")
    a = p.parse_args()
    if not valid_repo(a.repo) or not ID.fullmatch(a.id):
        raise ValueError("invalid witness identity")
    directory = private_directory(a.state_dir)
    database = directory / DB
    uri = database.as_uri() + ("?mode=rwc" if a.command == "enroll" else "?mode=rw")
    data = status_input(a) if a.command in ("enroll", "commit") else None
    if a.command == "enroll" and (data["generation"] != 0 or data["previous_head"] is not None or data["last_action"] != "register"):
        raise ValueError("enrollment requires a new generation-zero job")
    with closing(sqlite3.connect(uri, uri=True, timeout=3, isolation_level=None)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA trusted_schema=OFF")
        if a.command == "enroll":
            db.executescript(SCHEMA)
        db.execute("BEGIN" if a.command == "get" else "BEGIN IMMEDIATE")
        identity = (a.repo, a.id)
        row = db.execute("SELECT * FROM checkpoints WHERE repo=? AND job=?", identity).fetchone()
        if a.command == "enroll":
            if row is not None or data["generation"] != 0 or data["previous_head"] is not None or data["last_action"] != "register":
                raise ValueError("enrollment requires a new generation-zero job")
            db.execute("INSERT INTO checkpoints VALUES (?,?,?,0,?,NULL)", (*identity, data["run_id"], data["head"]))
            db.execute("INSERT INTO history VALUES (?,?,0,?,'register')", (*identity, data["head"]))
        elif row is None:
            raise ValueError("unknown witness job")
        elif a.command == "reserve":
            if row["pending"] is not None or a.expect_head != row["head"] or row["generation"] >= 4095:
                raise ValueError("pending reservation, stale checkpoint or transition limit")
            db.execute("UPDATE checkpoints SET pending=? WHERE repo=? AND job=?", (a.action, *identity))
        elif a.command == "commit":
            if (row["pending"] is None or data["run_id"] != row["run_id"] or data["generation"] != row["generation"] + 1
                    or data["previous_head"] != row["head"] or data["head"] == row["head"] or data["last_action"] != row["pending"]):
                raise ValueError("controller response does not match reserved successor")
            db.execute("UPDATE checkpoints SET generation=?,head=?,pending=NULL WHERE repo=? AND job=?", (data["generation"], data["head"], *identity))
            db.execute("INSERT INTO history VALUES (?,?,?,?,?)", (*identity, data["generation"], data["head"], data["last_action"]))
        result = dict(db.execute("SELECT * FROM checkpoints WHERE repo=? AND job=?", identity).fetchone())
        db.commit()
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, TypeError, KeyError, RecursionError, sqlite3.Error):
        print("checkpoint: refused invalid, stale, pending or unavailable state", file=sys.stderr)
        sys.exit(1)
