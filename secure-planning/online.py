"""V4: authenticated, fail-closed local witness transport for the V3 registry.

Install with controller.py and checkpoint.py in an administrator-owned directory.
The controller and witness must run as distinct, dedicated non-root identities.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import signal
import socket
import stat
import struct
import subprocess
import sys
import time

BASE = Path(__file__).resolve().parent
ENV = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"}
MAX = 65536
ACTIONS = ("approve", "start", "submit", "verify", "complete", "reject", "block", "resume", "cancel")
SIGNED = ("approve", "verify", "complete")
ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,79}\Z")
REPO = re.compile(r"github\.com/[a-z0-9_.-]{1,100}/[a-z0-9_.-]{1,100}\Z")
SHA = re.compile(r"[0-9a-f]{64}\Z")


def valid_repo(value):
    return isinstance(value, str) and REPO.fullmatch(value) and all(p not in (".", "..") for p in value.split("/"))


def decode(raw):
    if len(raw) > MAX:
        raise ValueError("oversized message")
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate JSON key")
            result[key] = value
        return result
    def constant(_):
        raise ValueError("invalid JSON constant")
    obj = json.loads(raw.decode("utf-8", "strict"), object_pairs_hook=unique, parse_constant=constant)
    if not isinstance(obj, dict):
        raise ValueError("object required")
    return obj


def encode(obj):
    data = json.dumps(obj, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii") + b"\n"
    if len(data) > MAX:
        raise ValueError("oversized message")
    return data


def receive(conn, seconds):
    deadline = time.monotonic() + seconds
    data = bytearray()
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("message deadline")
        conn.settimeout(remaining)
        chunk = conn.recv(min(8192, MAX + 1 - len(data)))
        if not chunk:
            return decode(bytes(data))
        data.extend(chunk)
        if len(data) > MAX:
            raise ValueError("oversized message")


def require_peer(conn, expected):
    _, uid, _ = struct.unpack("3i", conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i")))
    if uid != expected:
        raise PermissionError("wrong peer UID")


def identity(uid):
    if sys.platform != "linux" or os.geteuid() == 0 or not 0 < uid < 2**31 or uid == os.geteuid():
        raise ValueError("distinct non-root Linux identities required")


def socket_path(value):
    p = Path(value)
    if not p.is_absolute() or p.anchor != "/" or ".." in p.parts or len(os.fsencode(p)) > 100:
        raise ValueError("explicit bounded socket path required")
    return p


def private_socket_parent(path):
    uid = os.geteuid()
    for p in path.parent, *path.parent.parents:
        info = p.lstat()
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid not in (0, uid)
                or (info.st_mode & 0o022 and not (info.st_uid == 0 and info.st_mode & stat.S_ISVTX))):
            raise ValueError("untrusted socket directory")
    info = path.parent.lstat()
    if info.st_uid != uid or stat.S_IMODE(info.st_mode) != 0o2750:
        raise ValueError("witness socket directory must be owned by witness and mode 2750")


def call_script(name, args, data=None):
    # No shell, no inherited credentials or environment, no caller-chosen script.
    if name not in ("controller.py", "checkpoint.py"):
        raise ValueError("unsupported internal command")
    p = subprocess.run([sys.executable, "-I", "-B", str(BASE / name), *map(str, args)],
                       input=encode(data) if data is not None else b"", cwd="/",
                       env=ENV, capture_output=True, close_fds=True, timeout=30)
    if p.returncode:
        raise ValueError("registry refused operation")
    return decode(p.stdout)


def dispatch(request, state_dir):
    op, repo, job = (request.get(k) for k in ("op", "repo", "id"))
    if not valid_repo(repo) or not isinstance(job, str) or not ID.fullmatch(job):
        raise ValueError("invalid identity")
    common = {"op", "repo", "id"}
    if op == "get" and set(request) == common:
        args, data = ["get"], None
    elif op == "reserve" and set(request) == common | {"action", "head"}:
        if request["action"] not in ACTIONS or not isinstance(request["head"], str) or not SHA.fullmatch(request["head"]):
            raise ValueError("invalid reservation")
        args, data = ["reserve", "--action", request["action"], "--expect-head", request["head"]], None
    elif op in ("enroll", "commit") and set(request) == common | {"status"} and isinstance(request["status"], dict):
        args, data = [op], request["status"]
    else:
        raise ValueError("invalid request")
    return call_script("checkpoint.py", ["--state-dir", state_dir, "--repo", repo, "--id", job, *args], data)


def serve(args):
    identity(args.controller_uid)
    path = socket_path(args.socket)
    private_socket_parent(path)
    stopping = False

    def request_stop(signum, frame):
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, request_stop)
    # Never unlink or replace an existing endpoint automatically.
    os.umask(0o117)
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
        server.bind(str(path))
        info = path.lstat()
        try:
            os.chmod(path, 0o660)
            os.umask(0o077)
            server.listen(8)
            server.settimeout(0.25)
            while not stopping:
                try:
                    conn, _ = server.accept()
                except TimeoutError:
                    continue
                with conn:
                    try:
                        require_peer(conn, args.controller_uid)
                        data = dispatch(receive(conn, 5), args.state_dir)
                        response = {"ok": True, "data": data}
                    except (OSError, ValueError, TypeError, KeyError, RecursionError, subprocess.SubprocessError):
                        response = {"ok": False}
                    try:
                        conn.settimeout(5)
                        conn.sendall(encode(response))
                    except OSError:
                        pass
        finally:
            try:
                current = path.lstat()
                if (info.st_dev, info.st_ino) == (current.st_dev, current.st_ino):
                    path.unlink()
            except FileNotFoundError:
                pass


def rpc(args, op, **fields):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
        conn.settimeout(5)
        conn.connect(str(socket_path(args.socket)))
        require_peer(conn, args.witness_uid)
        conn.sendall(encode({"op": op, "repo": args.repo, "id": args.id, **fields}))
        conn.shutdown(socket.SHUT_WR)
        response = receive(conn, 40)
    if set(response) != {"ok", "data"} or response["ok"] is not True or not isinstance(response["data"], dict):
        raise ValueError("witness refused operation")
    return response["data"]


def local(args, *command):
    result = call_script("controller.py", ["--state-dir", args.state_dir, "--id", args.id, *command])
    if "repo" in result and (result["repo"], result.get("id", result.get("job_id"))) != (args.repo, args.id):
        raise ValueError("controller repository or job mismatch")
    return result


def match(local_status, witness):
    if (local_status.get("repo") != witness.get("repo") or local_status.get("id") != witness.get("job")
            or any(local_status.get(k) != witness.get(k) for k in ("run_id", "generation", "head"))):
        raise ValueError("local state disagrees with independent witness")


def operate(a):
    identity(a.witness_uid)
    if not valid_repo(a.repo) or not ID.fullmatch(a.id):
        raise ValueError("invalid controller identity")
    if a.command == "register":
        # Register first locally; if enrollment fails, no mutations are possible.
        args = ["register", "--repo", a.repo, "--scope-sha256", a.scope_sha256,
                "--approver-key", a.approver_key, "--verifier-key", a.verifier_key,
                "--reviewer-key", a.reviewer_key]
        for check in a.check:
            args.extend(["--check", check])
        status = local(a, *args)
        match(status, rpc(a, "enroll", status=status))
        return status
    status = local(a, "status")
    if a.command == "enroll":
        # Explicit recovery only for a generation-zero local registration.
        match(status, rpc(a, "enroll", status=status))
        return status
    witness = rpc(a, "get")
    if a.command == "reconcile":
        # Never invent a successor or clear a reservation. The trusted local
        # registry's audited status must contain the exact pending successor.
        if witness.get("pending") is None:
            raise ValueError("no pending transition")
        match(status, rpc(a, "commit", status=status))
        return status
    match(status, witness)
    if witness.get("pending") is not None:
        raise ValueError("pending transition; independent reconciliation required")
    if a.command == "status":
        return status
    if status["state"] in ("completed", "cancelled"):
        raise ValueError("job is already terminal")
    action = a.action if a.command == "challenge" else a.command
    if status["terminal_only"] and action not in ("complete", "cancel"):
        raise ValueError("remaining audit capacity is reserved for a terminal record")
    expected = ["--expect", witness["generation"], "--expect-head", witness["head"]]
    if a.command == "challenge":
        options = ["--ttl", a.ttl]
        if a.ci_run is not None:
            options.extend(["--ci-run", a.ci_run])
        if a.artifact_sha256 is not None:
            options.extend(["--artifact-sha256", a.artifact_sha256])
        return local(a, "challenge", a.action, *expected, *options)
    # Authorize live with the authenticated peer before allowing a mutation.
    # A crash or failure after reserve intentionally leaves a pending record.
    # There is no offline fallback or automatic abort.
    reserved = rpc(a, "reserve", action=a.command, head=witness["head"])
    match(status, reserved)
    if reserved.get("pending") != a.command:
        raise ValueError("unexpected reservation")
    options = []
    if a.command in SIGNED:
        options.extend(["--receipt", a.receipt, "--signature", a.signature])
    if a.command == "submit":
        options.extend(["--revision", a.revision])
    result = local(a, a.command, *expected, *options)
    if (result.get("previous_head") != witness["head"] or result.get("last_action") != a.command
            or result.get("generation") != witness["generation"] + 1 or result.get("run_id") != witness["run_id"]):
        raise ValueError("unexpected local successor")
    match(result, rpc(a, "commit", status=result))
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    modes = p.add_subparsers(dest="mode", required=True)
    server = modes.add_parser("serve")
    server.add_argument("--socket", required=True)
    server.add_argument("--state-dir", required=True)
    server.add_argument("--controller-uid", required=True, type=int)
    client = modes.add_parser("operate")
    client.add_argument("--socket", required=True)
    client.add_argument("--state-dir", required=True)
    client.add_argument("--witness-uid", required=True, type=int)
    client.add_argument("--repo", required=True)
    client.add_argument("--id", required=True)
    commands = client.add_subparsers(dest="command", required=True)
    register = commands.add_parser("register")
    register.add_argument("--scope-sha256", required=True)
    register.add_argument("--check", required=True, action="append")
    for key in ("approver", "verifier", "reviewer"):
        register.add_argument("--" + key + "-key", required=True)
    for action in ("status", "enroll", "reconcile"):
        commands.add_parser(action)
    challenge = commands.add_parser("challenge")
    challenge.add_argument("action", choices=SIGNED)
    challenge.add_argument("--ttl", type=int, default=900)
    challenge.add_argument("--ci-run")
    challenge.add_argument("--artifact-sha256")
    for action in ACTIONS:
        command = commands.add_parser(action)
        if action in SIGNED:
            command.add_argument("--receipt", required=True)
            command.add_argument("--signature", required=True)
        if action == "submit":
            command.add_argument("--revision", required=True)
    a = p.parse_args()
    os.umask(0o077)
    if a.mode == "serve":
        serve(a)
    else:
        # Canonical serialization preserves the controller's signed challenge.
        sys.stdout.buffer.write(encode(operate(a)))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, TypeError, KeyError, IndexError, RecursionError, subprocess.SubprocessError):
        print("online witness: refused; if a reservation was made, reconcile it independently", file=sys.stderr)
        sys.exit(1)
