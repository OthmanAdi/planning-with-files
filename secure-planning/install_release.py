"""V7: install a reviewed release from a local checkout, with independent SHA-256 manifest.

The bootstrap script and manifest hash must be trusted before running as root.
No network, no hooks, no automatic activation, no overwriting releases.
"""
from __future__ import annotations

import argparse
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import sys
import tempfile

FILES = (
    "LICENSE",
    "secure-planning/controller.py",
    "secure-planning/checkpoint.py",
    "secure-planning/online.py",
    "secure-planning/offline_sandbox.py",
    "secure-planning/ci_evidence.py",
    "secure-planning/audit_archive.py",
    "secure-planning/agent_mcp.py",
    "secure-planning/skill/SKILL.md",
    "secure-planning/skill/scripts/secure_plan.py",
)
MAX_FILE = 1024 * 1024
SHA = re.compile(r"[0-9a-f]{64}\Z")
REV = re.compile(r"[0-9a-f]{40}\Z")
DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC


def need(ok, msg):
    if not ok:
        raise ValueError(msg)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("ascii") + b"\n"


def parse(raw):
    def unique(items):
        value = {}
        for k, v in items:
            need(k not in value, "duplicate key")
            value[k] = v
        return value
    obj = json.loads(raw.decode("utf-8", "strict"), object_pairs_hook=unique)
    need(isinstance(obj, dict), "object required")
    return obj


def absolute_dir(path, stack, trusted=False):
    p = Path(path)
    need(p.is_absolute() and p.anchor == "/" and ".." not in p.parts and len(p.parts) > 1,
         "explicit absolute directory required")
    fd = os.open("/", DIR)
    stack.callback(os.close, fd)
    for part in p.parts[1:]:
        fd = os.open(part, DIR, dir_fd=fd)
        stack.callback(os.close, fd)
        if trusted:
            st = os.fstat(fd)
            need(st.st_uid == 0 and not st.st_mode & 0o022, "untrusted installation directory")
    return fd


def read_at(root, path, limit=MAX_FILE):
    # Only explicit allowlisted relative paths reach the installer.
    parts = path.split("/")
    need(all(re.fullmatch(r"[a-zA-Z0-9._-]+", x) and x not in (".", "..") for x in parts),
         "invalid relative path")
    with ExitStack() as stack:
        fd = root
        for part in parts[:-1]:
            fd = os.open(part, DIR, dir_fd=fd)
            stack.callback(os.close, fd)
        file_fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
                          dir_fd=fd)
        with os.fdopen(file_fd, "rb") as f:
            a = os.fstat(f.fileno())
            need(stat.S_ISREG(a.st_mode) and a.st_nlink == 1 and a.st_size <= limit,
                 "unsafe source file")
            raw = f.read(limit + 1)
            b = os.fstat(f.fileno())
            need(len(raw) <= limit and len(raw) == b.st_size and
                 (a.st_size, a.st_mtime_ns, a.st_ctime_ns) == (b.st_size, b.st_mtime_ns, b.st_ctime_ns),
                 "unstable source file")
    return raw


def manifest(source, revision):
    need(isinstance(revision, str) and REV.fullmatch(revision), "exact commit ID required")
    return canonical({"format": "pwf-release-manifest-v1", "revision": revision,
                      "files": {name: digest(read_at(source, name)) for name in FILES}})


def verified_payload(source, raw, expected, revision):
    need(isinstance(expected, str) and SHA.fullmatch(expected) and digest(raw) == expected,
         "independently pinned manifest digest mismatch")
    m = parse(raw)
    need(set(m) == {"format", "revision", "files"} and raw == canonical(m)
         and m["format"] == "pwf-release-manifest-v1" and m["revision"] == revision
         and isinstance(revision, str) and REV.fullmatch(revision)
         and isinstance(m["files"], dict) and set(m["files"]) == set(FILES),
         "invalid release manifest")
    data = {}
    for name in FILES:
        value = read_at(source, name)
        need(isinstance(m["files"][name], str) and digest(value) == m["files"][name],
             "reviewed file checksum mismatch")
        data[name] = value
    return data


def sync_dir(path):
    fd = os.open(path, DIR)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def install(source, dest, revision, raw, expected):
    need(os.geteuid() == 0, "administrator installation required")
    os.umask(0o022)
    with ExitStack() as stack:
        src = absolute_dir(source, stack)
        target = absolute_dir(dest, stack, trusted=True)
        data = verified_payload(src, raw, expected, revision)
        parent = Path(dest)
        final = parent / revision
        try:
            os.stat(revision, dir_fd=target, follow_symlinks=False)
        except FileNotFoundError:
            pass
        else:
            raise ValueError("release already exists; refusing overwrite")
        staging = Path(tempfile.mkdtemp(prefix=".pwf-install-", dir=parent))
        try:
            for name, value in data.items():
                path = staging / name
                path.parent.mkdir(parents=True, exist_ok=True, mode=0o755)
                with path.open("xb") as stream:
                    stream.write(value)
                    stream.flush()
                    os.fchmod(stream.fileno(), 0o644)
                    os.fsync(stream.fileno())
            with (staging / "manifest.json").open("xb") as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            for directory, _, _ in os.walk(staging, topdown=False):
                os.chmod(directory, 0o755)
                sync_dir(directory)
            # Linux renameat2 RENAME_NOREPLACE avoids replacing even an empty
            # release directory during concurrent administrator installs.
            import ctypes
            libc = ctypes.CDLL(None, use_errno=True)
            rename = libc.renameat2
            rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
            rename.restype = ctypes.c_int
            if rename(target, os.fsencode(staging.name), target, os.fsencode(revision), 1):
                err = ctypes.get_errno()
                raise OSError(err, os.strerror(err))
            os.fsync(target)
        finally:
            if staging.exists():
                shutil.rmtree(staging)
    return {"release": str(final), "revision": revision, "manifest_sha256": expected}


def main():
    need(sys.platform == "linux", "Linux required")
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source", required=True, help="local reviewed repository root")
    p.add_argument("--revision", required=True)
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("manifest")
    i = sub.add_parser("install")
    i.add_argument("--dest", required=True, help="existing root-owned release parent")
    i.add_argument("--manifest", required=True, help="manifest basename in source root")
    i.add_argument("--manifest-sha256", required=True)
    a = p.parse_args()
    with ExitStack() as stack:
        src = absolute_dir(a.source, stack)
        if a.command == "manifest":
            # This is a candidate for independent review, never auto-trusted.
            sys.stdout.buffer.write(manifest(src, a.revision))
        else:
            need("/" not in a.manifest, "manifest basename required")
            raw = read_at(src, a.manifest, 65536)
            sys.stdout.buffer.write(canonical(install(a.source, a.dest, a.revision, raw, a.manifest_sha256)))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        print("installer: refused; verify bootstrap, manifest and release paths", file=sys.stderr)
        sys.exit(1)
