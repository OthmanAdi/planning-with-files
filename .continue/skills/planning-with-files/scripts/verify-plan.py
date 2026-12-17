#!/usr/bin/env python3
"""Track explicit, local checks per outcome. Run from the selected project root.

Only 'check' launches a process, with trusted argv supplied after '--'. Neither
Markdown nor a receipt can supply commands. A pass describes the specified
checks and inputs only. These local records are not authenticated attestations.
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
from datetime import datetime, timezone


RECEIPT = ".pwf-verification.json"
NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")
MAX_RECEIPT = 1024 * 1024
MAX_INPUT = 256 * 1024 * 1024


def require(condition, message):
    if not condition:
        raise ValueError(message)


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def plain(path, directory=False):
    """Reject redirects before following a file or directory."""
    info = path.lstat()
    valid_type = stat.S_ISDIR if directory else stat.S_ISREG
    require(valid_type(info.st_mode) and not getattr(info, "st_reparse_tag", 0)
            and (directory or info.st_nlink == 1), "expected an unlinked local file or directory")
    return info


def present(path):
    try:
        path.lstat()
        return True
    except FileNotFoundError:
        return False


def read_file(path, limit, hash_only=False):
    info = plain(path)
    require(info.st_size <= limit, "file exceeds the verification size limit")
    with path.open("rb") as stream:
        require(os.path.samestat(info, os.fstat(stream.fileno())), "file changed while opening")
        if not hash_only:
            data = stream.read(limit + 1)
            require(len(data) <= limit, "oversized file")
            return data
        hasher = hashlib.sha256()
        total = 0
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            total += len(block)
            require(total <= limit, "oversized input")
            hasher.update(block)
        require(total == info.st_size and os.fstat(stream.fileno()).st_mtime_ns == info.st_mtime_ns,
                "input changed while reading")
        return hasher.hexdigest()


def selected(expected):
    cwd = Path.cwd().resolve(strict=True)
    require(os.environ.get("PLANNING_DISABLED") != "1", "planning is disabled")
    pin = os.environ.get("PWF_PLAN_ROOT")
    root = cwd
    if pin:
        root = Path(pin)
        require(root.is_absolute() and not pin.startswith(("//", "\\\\")), "invalid PWF_PLAN_ROOT")
        for part in root.relative_to(cwd).parts:
            require(part != "..", "PWF_PLAN_ROOT must be inside the working directory")
            cwd /= part
            plain(cwd, directory=True)
        root = root.resolve(strict=True)
    require(".planning" not in (os.path.normcase(part) for part in root.parts),
            "run verification from the project root, outside .planning")
    planning = root / ".planning"
    selector = os.environ.get("PLAN_ID", "")
    if present(planning):
        plain(planning, directory=True)
    if selector:
        require(NAME.fullmatch(selector) and not selector.endswith("."), "invalid PLAN_ID")
        folder = planning / selector
        plain(folder, directory=True)
    else:
        # Never choose a named task by recency or the shared pointer.
        if present(planning):
            for item in planning.iterdir():
                if NAME.fullmatch(item.name) and item.is_dir():
                    plain(item, directory=True)
                    require(not present(item / "task_plan.md"), "set PLAN_ID for the named task")
        folder = root
    if expected is not None:
        require(Path(expected).is_absolute() and folder == Path(expected),
                "host and shell task directories differ, reconcile their selection")
    plan = folder / "task_plan.md"
    content = read_file(plan, 4 * 1024 * 1024)
    require(content.strip(), "empty task plan")
    fingerprint = digest(content)
    attestation = folder / (".attestation" if selector else ".plan-attestation")
    modes = set()
    for location in {root, folder}:
        marker = location / ".mode"
        if present(marker):
            modes.update(read_file(marker, 4096).split())
    if present(attestation) or modes.intersection({b"autonomous", b"gate"}):
        require(present(attestation) and read_file(attestation, 128).strip() == fingerprint.encode(),
                "check the selected plan's attestation with its owner")
    return root, folder, fingerprint


def input_hash(root, name):
    require(isinstance(name, str) and 0 < len(name) <= 1024 and not re.search(r"[\x00-\x1f:]", name),
            "use a project-relative input path")
    path = Path(name)
    require(not path.anchor and path.parts and ".." not in path.parts
            and path.name not in (RECEIPT, RECEIPT + ".lock"), "invalid input path")
    current = root
    for part in path.parts[:-1]:
        current /= part
        plain(current, directory=True)
    return read_file(root / path, MAX_INPUT, hash_only=True)


@contextlib.contextmanager
def writer(path):
    """One writer per task. The operating system releases the lock on interruption."""
    lock = path.with_name(path.name + ".lock")
    if present(lock):
        plain(lock)
    with lock.open("a+b") as file:
        require(os.path.samestat(plain(lock), os.fstat(file.fileno())), "lock changed")
        try:
            if os.name == "nt":
                import msvcrt
                file.seek(0)
                msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise ValueError("another verification is active or locking is unavailable") from error
        yield


def store(path, state):
    # The checksum detects damaged files. It is not a signature.
    data = encode({"record": state, "sha256": digest(encode(state))}) + b"\n"
    require(len(data) <= MAX_RECEIPT, "receipt too large")
    if present(path):
        plain(path)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".pwf-check-")
    try:
        with os.fdopen(fd, "wb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def valid_names(names):
    require(isinstance(names, list) and 1 <= len(names) <= 64
            and all(isinstance(n, str) and len(n) <= 80 and NAME.fullmatch(n) for n in names)
            and len(set(names)) == len(names), "declare 1 to 64 distinct outcome IDs")


def load(path, binding):
    require(present(path), "no verification record for this task, use init to declare outcomes")
    saved = json.loads(read_file(path, MAX_RECEIPT))
    state = saved["record"]
    require(saved["sha256"] == digest(encode(state)) and state["version"] == 1
            and state["binding"] == binding, "damaged receipt or different project or task")
    valid_names(state["required"])
    require(set(state["attempts"]) == set(state["required"]), "incomplete record")
    return state


def current(root, snapshot, attempt):
    if attempt is None:
        return {"status": "unverified", "reason": "no attempt"}
    require(isinstance(attempt, dict), "invalid attempt")
    result = {"time": attempt["time"], "exit": attempt["exit"], "command_sha256": attempt["command_sha256"]}
    if attempt["exit"] is None:
        return dict(result, status="unverified", reason="started without a result")
    inputs = attempt["inputs"]
    require(isinstance(inputs, dict) and 1 <= len(inputs) <= 64, "invalid input list")
    result["inputs"] = list(inputs)
    require(type(attempt["exit"]) is int, "invalid exit status")
    if attempt["exit"] != 0:
        return dict(result, status="failed", reason="nonzero exit")
    if attempt.get("changed_during_check"):
        return dict(result, status="stale", reason="input changed during check")
    if attempt["plan"] != snapshot:
        return dict(result, status="stale", reason="plan changed")
    for name, old in inputs.items():
        try:
            if input_hash(root, name) == old:
                continue
        except (ValueError, OSError):
            pass
        return dict(result, status="stale", reason="input missing, changed or unsafe")
    return dict(result, status="passed")


def check(args, cmd, selection, path, state):
    root, _, snapshot = selection
    require(args.outcome in state["required"], "unknown outcome")
    require(cmd and Path(cmd[0]).is_absolute(), "supply -- and an absolute trusted executable")
    if os.name == "nt":
        require(Path(cmd[0]).suffix.lower() not in (".bat", ".cmd"),
                "run a trusted executable directly, not a batch file")
    require(1 <= len(args.inputs) <= 64, "supply 1 to 64 input files")
    attempt = {"time": datetime.now(timezone.utc).isoformat(), "exit": None,
               "plan": snapshot, "command_sha256": digest(encode(cmd))}
    # Retire the last pass even when a newly required input cannot be read.
    state["attempts"][args.outcome] = attempt
    store(path, state)
    attempt["inputs"] = {name: input_hash(root, name) for name in args.inputs}
    require(selected(args.expect_dir) == selection, "task changed during preflight")
    store(path, state)
    # No shell interpolation, replay, implicit retries or capture of arguments/output.
    proc = subprocess.run(cmd, cwd=root, shell=False, check=False)
    require(selected(args.expect_dir) == selection and load(path, state["binding"]) == state,
            "task or record changed during verification")
    result = current(root, snapshot, dict(attempt, exit=proc.returncode))
    # Never revive this attempt if its input is later restored.
    attempt["exit"] = proc.returncode
    if result["status"] == "stale":
        attempt["changed_during_check"] = True
    store(path, state)
    print(f"{args.outcome}: {result['status']} (exit {proc.returncode})")
    return int(result["status"] != "passed")


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--expect-dir", metavar="DIR", help="refuse a different absolute host task directory")
    parser.add_argument("--json", action="store_true", help="machine-readable status only")
    commands = parser.add_subparsers(dest="action", required=True)
    init = commands.add_parser("init", allow_abbrev=False, help="declare required outcome IDs")
    init.add_argument("names", nargs="+")
    init.add_argument("--replace", action="store_true", help="discard previous results and redefine scope")
    run = commands.add_parser("check", allow_abbrev=False, help="run one explicit check after --")
    run.add_argument("outcome")
    run.add_argument("--input", dest="inputs", required=True, action="append", metavar="FILE")
    status = commands.add_parser("status", help="rehash inputs without running checks", allow_abbrev=False)
    status.add_argument("--require", nargs="+", metavar="ID", help="require exactly this set of outcomes")
    cut = argv.index("--") if "--" in argv else len(argv)
    args = parser.parse_args(argv[:cut])
    require(args.action == "check" or cut == len(argv), "only check accepts a command")
    require(not args.json or args.action == "status", "--json applies to status only")
    selection = selected(args.expect_dir)
    root, folder, snapshot = selection
    path = folder / RECEIPT
    binding = digest(os.fsencode(str(folder)))
    if args.action == "status":
        state = load(path, binding)
        if args.require is not None:
            valid_names(args.require)
            require(set(args.require) == set(state["required"]), "required outcomes differ, review the scope")
        results = {name: current(root, snapshot, state["attempts"][name]) for name in state["required"]}
        require(selected(args.expect_dir) == selection and state == load(path, binding), "task changed during status")
        passed = all(r["status"] == "passed" for r in results.values())
        if args.json:
            print(json.dumps({"status": "passed" if passed else "unverified",
                              "plan_dir": str(folder), "outcomes": results}))
        else:
            for name, result in results.items():
                detail = result.get("reason", "declared inputs match")
                print(f"{name}: {result['status']} ({detail})")
            print("Local checks only. Confirm coverage and the user's current scope separately.")
        return int(not passed)
    with writer(path):
        require(selected(args.expect_dir) == selection, "task changed before verification")
        if args.action == "init":
            valid_names(args.names)
            require(args.replace or not present(path), "already initialized, review before using --replace")
            store(path, {"version": 1, "binding": binding, "required": args.names,
                         "attempts": dict.fromkeys(args.names)})
            print("Required outcomes (unverified): " + ", ".join(args.names))
            return 0
        return check(args, argv[cut + 1:], selection, path, load(path, binding))


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (ValueError, OSError, KeyError, TypeError, RecursionError, OverflowError) as exc:
        reason = str(exc) if type(exc) is ValueError else "check the task, files and verification record"
        print(f"Verification unavailable: {reason}", file=sys.stderr)
        sys.exit(2)
