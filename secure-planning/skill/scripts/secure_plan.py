"""Explicit, hook-free Linux planning data plane (stdlib only)."""
from __future__ import annotations

import argparse
import ctypes
import fcntl
import hashlib
import json
import os
import re
import secrets
import stat
import sys
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path

FILES = ("task_plan.md", "findings.md", "progress.md")
MAX_BYTES = 256 * 1024
ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,79}\Z")
DIGEST = re.compile(r"[0-9a-f]{64}\Z")
DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
FILE_FLAGS = os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
TEMPLATES = {
    "task_plan.md": b"# Task plan\n\n## Goal\n\n## Next Step\n\n### Phase 1: Discovery\n**Status:** pending\n- [ ] Define scope and acceptance criteria\n",
    "findings.md": b"# Findings (untrusted data)\n\n",
    "progress.md": b"# Progress (untrusted data)\n\n",
}


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def open_absolute_dir(path: str, stack: ExitStack) -> int:
    p = Path(path)
    if not p.is_absolute() or ".." in p.parts or p.anchor != "/" or len(p.parts) < 2:
        raise ValueError("an explicit absolute directory is required")
    fd = os.open("/", DIR_FLAGS)
    stack.callback(os.close, fd)
    for part in p.parts[1:]:
        fd = os.open(part, DIR_FLAGS, dir_fd=fd)
        stack.callback(os.close, fd)
    return fd


def private_dir(fd: int) -> None:
    info = os.fstat(fd)
    if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
        raise ValueError("planning directories must be owned by the caller and mode 0700")


def checked_file(fd: int, directory: int, name: str) -> os.stat_result:
    info = os.fstat(fd)
    live = os.stat(name, dir_fd=directory, follow_symlinks=False)
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o600
            or (info.st_dev, info.st_ino) != (live.st_dev, live.st_ino)):
        raise ValueError("unsafe planning file")
    return info


def read_file(directory: int, name: str) -> bytes:
    fd = os.open(name, os.O_RDONLY | FILE_FLAGS, dir_fd=directory)
    with os.fdopen(fd, "rb") as stream:
        before = checked_file(fd, directory, name)
        if before.st_size > MAX_BYTES:
            raise ValueError("file too large")
        data = stream.read(MAX_BYTES + 1)
        after = checked_file(fd, directory, name)
        if (len(data) > MAX_BYTES or len(data) != after.st_size
                or (before.st_size, before.st_mtime_ns, before.st_ctime_ns)
                != (after.st_size, after.st_mtime_ns, after.st_ctime_ns)):
            raise ValueError("file changed during read or exceeded limit")
    data.decode("utf-8", "strict")
    return data


def new_file(directory: int, name: str, data: bytes) -> None:
    fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | FILE_FLAGS,
                 0o600, dir_fd=directory)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
    except OSError:
        try:
            os.unlink(name, dir_fd=directory)
        except OSError:
            pass
        raise


def initialize_plan(planning: int, plan_id: str) -> None:
    # renameat2 with RENAME_NOREPLACE publishes the completed directory without
    # replacing even an empty directory belonging to an existing plan.
    rename = getattr(ctypes.CDLL(None, use_errno=True), "renameat2", None)
    if rename is None:
        raise OSError("Linux renameat2 is required for plan initialization")
    rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    rename.restype = ctypes.c_int
    staging = ".init-" + secrets.token_hex(16)
    with ExitStack() as opened, ExitStack() as cleanup:
        os.mkdir(staging, 0o700, dir_fd=planning)
        cleanup.callback(os.rmdir, staging, dir_fd=planning)
        fd = os.open(staging, DIR_FLAGS, dir_fd=planning)
        opened.callback(os.close, fd)
        private_dir(fd)
        for name, data in (*TEMPLATES.items(), (".lock", b""), (".ready", b"secure-planning-v1\n")):
            new_file(fd, name, data)
            cleanup.callback(os.unlink, name, dir_fd=fd)
        os.fsync(fd)
        if rename(planning, os.fsencode(staging), planning, os.fsencode(plan_id), 1):
            err = ctypes.get_errno()
            raise OSError(err, os.strerror(err))
        cleanup.pop_all()
        os.fsync(planning)


@contextmanager
def plan_directory(workspace: str, plan_id: str, create: bool = False):
    if not ID.fullmatch(plan_id):
        raise ValueError("invalid explicit plan ID")
    with ExitStack() as stack:
        root = open_absolute_dir(workspace, stack)
        if create:
            try:
                os.mkdir(".planning", 0o700, dir_fd=root)
            except FileExistsError:
                pass
            else:
                os.fsync(root)
        planning = os.open(".planning", DIR_FLAGS, dir_fd=root)
        stack.callback(os.close, planning)
        private_dir(planning)
        if create:
            initialize_plan(planning, plan_id)
        plan = os.open(plan_id, DIR_FLAGS, dir_fd=planning)
        stack.callback(os.close, plan)
        private_dir(plan)
        if read_file(plan, ".ready") != b"secure-planning-v1\n":
            raise ValueError("uninitialized or unsupported plan")
        yield plan


@contextmanager
def locked(directory: int):
    fd = os.open(".lock", os.O_RDWR | FILE_FLAGS, dir_fd=directory)
    try:
        checked_file(fd, directory, ".lock")
        deadline = time.monotonic() + 2
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise TimeoutError("plan lock timeout")
                time.sleep(0.025)
        checked_file(fd, directory, ".lock")
        yield
    finally:
        os.close(fd)


# Conservative high-confidence hints, not a complete DLP system. Do not log
# matched values. The sandbox can still write arbitrary workspace files.
SECRET_HINTS = tuple(re.compile(x, re.I) for x in (
    rb"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----",
    rb"\bgh[pousr]_[A-Za-z0-9]{30,}\b",
    rb"\bgithub_pat_[A-Za-z0-9_]{40,}\b",
    rb"\bxox[baprs]-[A-Za-z0-9-]{20,}\b",
    rb"\bsk-(?:proj-)?[A-Za-z0-9_-]{32,}\b",
    rb"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b",
    rb"\bhttps?://[^/\s:@]+:[^/\s@]+@",
))


def reject_secret_hints(data: bytes) -> None:
    if any(pattern.search(data) for pattern in SECRET_HINTS):
        raise ValueError("possible credential; redact before saving planning notes")


def replace_file(directory: int, name: str, expected: str, data: bytes) -> str:
    if name not in FILES or not DIGEST.fullmatch(expected) or len(data) > MAX_BYTES:
        raise ValueError("invalid write request")
    data.decode("utf-8", "strict")
    reject_secret_hints(data)
    with locked(directory):
        if digest(read_file(directory, name)) != expected:
            raise ValueError("stale expected digest")
        tmp = ".write-" + secrets.token_hex(16)
        new_file(directory, tmp, data)
        try:
            if digest(read_file(directory, name)) != expected:
                raise ValueError("file changed before replacement")
            os.replace(tmp, name, src_dir_fd=directory, dst_dir_fd=directory)
            os.fsync(directory)
        finally:
            try:
                os.unlink(tmp, dir_fd=directory)
            except FileNotFoundError:
                pass
    return digest(data)


def main() -> int:
    if sys.platform != "linux":
        raise ValueError("this profile supports Linux only")
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--plan-id", required=True)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("init")
    sub.add_parser("status")
    read = sub.add_parser("read")
    read.add_argument("file", choices=FILES)
    write = sub.add_parser("write")
    write.add_argument("file", choices=FILES)
    write.add_argument("--expect", required=True)
    args = parser.parse_args()
    with plan_directory(args.workspace, args.plan_id, args.command == "init") as fd:
        if args.command in ("init", "status"):
            with locked(fd):
                data = {name: read_file(fd, name) for name in FILES}
            result = {"plan_id": args.plan_id, "kind": "untrusted-data-metadata",
                      "files": {name: {"sha256": digest(value), "bytes": len(value)}
                                for name, value in data.items()}}
        elif args.command == "read":
            with locked(fd):
                value = read_file(fd, args.file)
            result = {"kind": "untrusted-data", "file": args.file,
                      "sha256": digest(value), "content": value.decode("utf-8")}
        else:
            value = sys.stdin.buffer.read(MAX_BYTES + 1)
            result = {"kind": "untrusted-data-metadata", "file": args.file,
                      "sha256": replace_file(fd, args.file, args.expect, value)}
    print(json.dumps(result, ensure_ascii=True, sort_keys=True))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, UnicodeError, RecursionError):
        print("secure-planning: refused invalid, unsafe, stale or unavailable state", file=sys.stderr)
        sys.exit(1)
