"""Rootless offline command sandbox: trusted rootfs, one writable workspace.

Requires non-setuid bubblewrap and libseccomp; no fallback to host execution.
Use a dedicated unprivileged agent UID and an administrator-built clean rootfs.
"""
from __future__ import annotations

import argparse
import ctypes
import errno
import json
import os
import platform
from pathlib import Path
import resource
import stat
import subprocess
import sys
import tempfile
import time

BWRAP = "/usr/bin/bwrap"
ENV = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"}
MOUNTPOINTS = ("work", "proc", "dev", "tmp", "run", "home", "root", "var/tmp")
DENY_SYSCALLS = ("socket", "connect", "io_uring_setup", "io_uring_enter",
                 "io_uring_register", "bpf", "ptrace", "perf_event_open",
                 "keyctl", "add_key", "request_key", "unshare", "setns")
OUTPUT_LIMIT = 65536
MAX_WORKSPACE_ENTRIES = 100000
MAX_WORKSPACE_DEPTH = 64
WORKSPACE_SCAN_SECONDS = 10


def directory(value, owner):
    p = Path(value)
    if not p.is_absolute() or p.anchor != "/" or ".." in p.parts or len(p.parts) < 2:
        raise ValueError("explicit absolute directory required")
    for part in (p, *p.parents):
        info = part.lstat()
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid not in (0, owner)
                or (info.st_mode & 0o022 and not (info.st_uid == 0 and info.st_mode & stat.S_ISVTX))):
            raise ValueError("unsafe directory or ancestor")
    info = p.lstat()
    if info.st_uid != owner or info.st_mode & 0o022:
        raise ValueError("wrong directory owner or mode")
    return p


def reject_nested_mounts(root, workspace):
    # Bind mounts below an approved tree must not smuggle a second host tree
    # into the sandbox. Decode the kernel's mountinfo path escaping.
    escapes = {"040": " ", "011": "\t", "012": "\n", "134": "\\"}
    import re
    with open("/proc/self/mountinfo", encoding="utf-8", errors="surrogateescape") as stream:
        for line in stream:
            fields = line.split()
            if len(fields) < 6:
                raise ValueError("invalid mountinfo")
            mounted = Path(re.sub(r"\\([0-7]{3})",
                                  lambda m: escapes.get(m.group(1), m.group(0)), fields[4]))
            if root in mounted.parents or workspace in mounted.parents:
                raise ValueError("nested host mount refused")


def validate_workspace(workspace):
    """Refuse unsafe preexisting inodes before exposing the workspace to a task.

    This preflight cannot defend against an independent host writer racing
    the scan or mount. The dedicated execution UID/workspace must be exclusive.
    Symlinks are not followed; their targets resolve only inside the sandbox.
    """
    uid = os.geteuid()
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    count = 0
    deadline = time.monotonic() + WORKSPACE_SCAN_SECONDS

    def inspect(fd, depth, device):
        nonlocal count
        info = os.fstat(fd)
        if (depth > MAX_WORKSPACE_DEPTH or info.st_uid != uid
                or info.st_dev != device or info.st_mode & 0o6022):
            raise ValueError("unsafe workspace directory")
        with os.scandir(fd) as entries:
            for entry in entries:
                count += 1
                if count > MAX_WORKSPACE_ENTRIES or time.monotonic() >= deadline:
                    raise ValueError("workspace inspection limit exceeded")
                st = entry.stat(follow_symlinks=False)
                if st.st_uid != uid or st.st_dev != device:
                    raise ValueError("foreign workspace inode")
                if stat.S_ISDIR(st.st_mode):
                    child = os.open(entry.name, flags, dir_fd=fd)
                    try:
                        opened = os.fstat(child)
                        if (opened.st_dev, opened.st_ino) != (st.st_dev, st.st_ino):
                            raise ValueError("workspace changed during inspection")
                        inspect(child, depth + 1, device)
                    finally:
                        os.close(child)
                elif stat.S_ISREG(st.st_mode):
                    if st.st_nlink != 1 or st.st_mode & 0o6022:
                        raise ValueError("linked or unsafe writable workspace file")
                elif stat.S_ISLNK(st.st_mode):
                    if st.st_nlink != 1:
                        raise ValueError("hardlinked workspace symlink")
                else:
                    raise ValueError("special workspace inode refused")

    fd = os.open(workspace, flags)
    try:
        inspect(fd, 0, os.fstat(fd).st_dev)
    finally:
        os.close(fd)


def validate_rootfs(root):
    for name in MOUNTPOINTS:
        p = root / name
        for part in (p, *p.parents):
            if part == root:
                break
            info = part.lstat()
            if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
                raise ValueError("unsafe rootfs mountpoint")


def validate_bwrap():
    info = Path(BWRAP).lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o6022
            or not os.access(BWRAP, os.X_OK)):
        raise ValueError("trusted non-setuid bubblewrap required")


class ArgCompare(ctypes.Structure):
    _fields_ = [("arg", ctypes.c_uint), ("op", ctypes.c_int),
                ("datum_a", ctypes.c_uint64), ("datum_b", ctypes.c_uint64)]


def compile_filter(fd):
    # Linux x86-64 and AArch64 native clone take flags in argument zero.
    # Do not guess the ABI on other architectures.
    if platform.machine() not in ("x86_64", "aarch64"):
        raise ValueError("unsupported sandbox syscall ABI")
    lib = ctypes.CDLL("libseccomp.so.2")
    lib.seccomp_init.argtypes = [ctypes.c_uint32]
    lib.seccomp_init.restype = ctypes.c_void_p
    lib.seccomp_release.argtypes = [ctypes.c_void_p]
    lib.seccomp_syscall_resolve_name.argtypes = [ctypes.c_char_p]
    lib.seccomp_syscall_resolve_name.restype = ctypes.c_int
    lib.seccomp_rule_add.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int, ctypes.c_uint]
    lib.seccomp_rule_add.restype = ctypes.c_int
    lib.seccomp_rule_add_array.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int,
                                          ctypes.c_uint, ctypes.POINTER(ArgCompare)]
    lib.seccomp_rule_add_array.restype = ctypes.c_int
    lib.seccomp_export_bpf.argtypes = [ctypes.c_void_p, ctypes.c_int]
    lib.seccomp_export_bpf.restype = ctypes.c_int
    ctx = lib.seccomp_init(0x7fff0000)  # SCMP_ACT_ALLOW
    if not ctx:
        raise OSError("cannot initialize seccomp")
    try:
        for name in DENY_SYSCALLS:
            nr = lib.seccomp_syscall_resolve_name(name.encode("ascii"))
            if nr == -1 or lib.seccomp_rule_add(ctx, 0x00050000 | errno.EPERM, nr, 0):
                raise OSError("cannot install required syscall rule")
        # Prevent nested namespace creation even on Bubblewrap releases
        # predating --disable-userns. clone3 has an indirect flags pointer:
        # reject the whole syscall with ENOSYS for normal libc clone fallback.
        clone3 = lib.seccomp_syscall_resolve_name(b"clone3")
        clone = lib.seccomp_syscall_resolve_name(b"clone")
        if clone3 == -1 or clone == -1 or lib.seccomp_rule_add(ctx, 0x00050000 | errno.ENOSYS, clone3, 0):
            raise OSError("cannot prohibit clone3")
        # CLONE_NEWNS, NEWCGROUP, NEWUTS, NEWIPC, NEWUSER, NEWPID, NEWNET.
        for flag in (0x00020000, 0x02000000, 0x04000000, 0x08000000,
                     0x10000000, 0x20000000, 0x40000000):
            cmp = ArgCompare(0, 7, flag, flag)  # SCMP_CMP_MASKED_EQ
            if lib.seccomp_rule_add_array(ctx, 0x00050000 | errno.EPERM,
                                          clone, 1, ctypes.byref(cmp)):
                raise OSError("cannot prohibit nested namespace creation")
        if lib.seccomp_export_bpf(ctx, fd):
            raise OSError("cannot export seccomp filter")
        os.lseek(fd, 0, os.SEEK_SET)
    finally:
        lib.seccomp_release(ctx)


def make_command(root, workspace, fd, command):
    if not command or not command[0].startswith("/") or ".." in Path(command[0]).parts:
        raise ValueError("absolute sandbox executable required")
    return [
        BWRAP, "--unshare-all", "--unshare-user", "--unshare-net",
        "--cap-drop", "ALL", "--die-with-parent", "--new-session",
        "--clearenv", "--hostname", "pwf-offline", "--ro-bind", str(root), "/",
        "--bind", str(workspace), "/work", "--proc", "/proc", "--dev", "/dev",
        "--tmpfs", "/tmp", "--tmpfs", "/run", "--tmpfs", "/home",
        "--tmpfs", "/root", "--tmpfs", "/var/tmp", "--chdir", "/work",
        "--setenv", "PATH", ENV["PATH"], "--setenv", "LANG", ENV["LANG"],
        "--setenv", "HOME", "/tmp", "--setenv", "TMPDIR", "/tmp",
        "--seccomp", str(fd), "--", *command,
    ]


def apply_limits(timeout):
    os.umask(0o077)
    for kind, value in (
        (resource.RLIMIT_CORE, 0),
        (resource.RLIMIT_CPU, timeout),
        (resource.RLIMIT_AS, 2 * 1024**3),
        (resource.RLIMIT_FSIZE, 16 * 1024**2),
        (resource.RLIMIT_NOFILE, 256),
        (resource.RLIMIT_NPROC, 128),
    ):
        soft, hard = resource.getrlimit(kind)
        cap = min(value, *(n for n in (soft, hard) if n != resource.RLIM_INFINITY)) if (
            soft != resource.RLIM_INFINITY or hard != resource.RLIM_INFINITY) else value
        resource.setrlimit(kind, (cap, cap))


def read_output(stream):
    stream.seek(0)
    data = stream.read(OUTPUT_LIMIT + 1)
    return {"text": data[:OUTPUT_LIMIT].decode("utf-8", "replace"), "truncated": len(data) > OUTPUT_LIMIT}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--rootfs", required=True)
    p.add_argument("--workspace", required=True)
    p.add_argument("--timeout", type=int, default=120)
    p.add_argument("command", nargs=argparse.REMAINDER)
    a = p.parse_args()
    if sys.platform != "linux" or os.geteuid() == 0 or not 1 <= a.timeout <= 900:
        raise ValueError("Linux non-root execution and bounded timeout required")
    # The only inherited environment is our fixed public configuration.
    # Invoke the launcher itself from a clean trusted operator environment.
    os.umask(0o077)
    root = directory(a.rootfs, 0)
    workspace = directory(a.workspace, os.geteuid())
    if root == workspace or root in workspace.parents or workspace in root.parents:
        raise ValueError("runtime and workspace must be disjoint")
    validate_rootfs(root)
    reject_nested_mounts(root, workspace)
    validate_workspace(workspace)
    validate_bwrap()
    command = a.command[1:] if a.command[:1] == ["--"] else a.command
    with tempfile.TemporaryFile(dir="/tmp") as policy, tempfile.TemporaryFile(dir="/tmp") as out, tempfile.TemporaryFile(dir="/tmp") as err:
        compile_filter(policy.fileno())
        argv = make_command(root, workspace, policy.fileno(), command)
        timed_out = False
        try:
            result = subprocess.run(argv, cwd="/", env=ENV, stdin=subprocess.DEVNULL,
                                    stdout=out, stderr=err, close_fds=True,
                                    pass_fds=(policy.fileno(),), timeout=a.timeout,
                                    preexec_fn=lambda: apply_limits(a.timeout))
            code = result.returncode
        except subprocess.TimeoutExpired:
            timed_out, code = True, 124
        # Never stream raw terminal controls or unbounded data to the caller.
        print(json.dumps({"kind": "untrusted-command-output", "returncode": code,
                          "timeout": timed_out, "stdout": read_output(out),
                          "stderr": read_output(err)}, ensure_ascii=True, sort_keys=True))
        return 128 - code if code < 0 else code


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, TypeError, subprocess.SubprocessError):
        print("offline sandbox: refused; no host-execution fallback", file=sys.stderr)
        sys.exit(1)
