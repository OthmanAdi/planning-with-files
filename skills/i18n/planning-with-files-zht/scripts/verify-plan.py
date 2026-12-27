#!/usr/bin/env python3
"""Track confirmed goals, ordered corrections and local evidence per outcome.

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
import secrets
import stat
import subprocess
import sys
import tempfile
from datetime import datetime, timezone


RECEIPT = ".pwf-verification.json"
NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")
MAX_RECEIPT = 1024 * 1024
MAX_INPUT = 256 * 1024 * 1024
BLOCK_STATES = ("dependency", "pending", "denied", "expired")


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


def identity(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def read_file(path, limit, hash_only=False):
    info = plain(path)
    require(info.st_size <= limit, "file exceeds the verification size limit")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags | getattr(os, "O_BINARY", 0)), "rb") as stream:
        require(os.path.samestat(info, os.fstat(stream.fileno())), "file changed while opening")
        if not hash_only:
            data = stream.read(limit + 1)
            require(len(data) <= limit and identity(plain(path)) == identity(info), "file changed while reading")
            return data
        hasher = hashlib.sha256()
        total = 0
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            total += len(block)
            require(total <= limit, "oversized input")
            hasher.update(block)
        require(total == info.st_size and identity(plain(path)) == identity(info),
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


def input_hash(root, name, cache=None):
    require(isinstance(name, str) and 0 < len(name) <= 1024 and not re.search(r"[\x00-\x1f:]", name),
            "use a project-relative input path")
    path = Path(name)
    require(not path.anchor and path.parts and ".." not in path.parts
            and path.name not in (RECEIPT, RECEIPT + ".lock"), "invalid input path")
    current = root
    for part in path.parts[:-1]:
        current /= part
        plain(current, directory=True)
    full = root / path
    if cache is None:
        return read_file(full, MAX_INPUT, hash_only=True)
    if full not in cache:
        before = identity(plain(full))
        value = read_file(full, MAX_INPUT, hash_only=True)
        require(identity(plain(full)) == before, "input changed during assessment")
        cache[full] = (before, value)
    return cache[full][1]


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


def validate_text(text):
    require(isinstance(text, str) and text.strip() and len(text) <= 4096
            and not any(ord(ch) < 32 and ch not in "\r\n\t" for ch in text),
            "supply a concise, nonempty goal or correction")
    text.encode("utf-8")  # reject unpaired surrogates


def contract(state):
    """Validate the entire history and rebuild the active IDs in order."""
    require(state.get("version") in (2, 3), "this task has no tracked goal")
    validate_text(state["original_goal"])
    valid_names(state["initial"])
    names = list(state["initial"])
    revisions = dict.fromkeys(names, 0)
    changes = state["corrections"]
    require(isinstance(changes, list) and len(changes) <= 64, "invalid correction history")
    for revision, change in enumerate(changes, 1):
        require(isinstance(change, dict) and set(change) == {"id", "text", "op"},
                "malformed correction")
        name, op = change["id"], change["op"]
        valid_names([name])
        validate_text(change["text"])
        if op == "add":
            require(name not in revisions, "use a new outcome ID")
            names.append(name)
        else:
            require(name in names and op in ("correct", "retire"), "unknown outcome or operation")
            if op == "retire":
                names.remove(name)
        revisions[name] = revision
    valid_names(names)
    require(names == state["required"] and set(revisions) == set(state["attempts"]),
            "outcome set and correction history disagree")
    brief = {key: state[key] for key in ("original_goal", "initial", "corrections", "required")}
    brief["scope"] = digest(encode([state["binding"], brief]))
    require(len(encode(brief)) <= 8192, "brief exceeds 8192 bytes, preserve it and start a linked follow-up")
    return brief, revisions


def unique_object(items):
    result = dict(items)
    require(len(result) == len(items), "duplicate receipt field")
    return result


def validate_attempt(attempt, revision):
    if attempt is None:
        return
    require(isinstance(attempt, dict) and type(attempt["revision"]) is int
            and 0 <= attempt["revision"] <= revision, "invalid outcome revision")
    require(datetime.fromisoformat(attempt["time"]).tzinfo is not None, "invalid attempt time")
    for field in ("plan", "command_sha256"):
        require(re.fullmatch(r"[a-f0-9]{64}", attempt[field]), "invalid check fingerprint")
    if "scope" in attempt:
        require(re.fullmatch(r"[a-f0-9]{64}", attempt["scope"]), "invalid check scope")
    if "environment_sha256" in attempt:
        require(re.fullmatch(r"[a-f0-9]{64}", attempt["environment_sha256"]), "invalid environment pin")
    require(type(attempt.get("changed_during_check", False)) is bool, "invalid change flag")
    require(type(attempt.get("recheck_required", False)) is bool, "invalid recheck flag")
    if attempt["exit"] is not None:
        require(type(attempt["exit"]) is int and "inputs" in attempt, "invalid completed check")
    if "inputs" in attempt:
        inputs = attempt["inputs"]
        require(isinstance(inputs, dict) and 1 <= len(inputs) <= 64
                and all(re.fullmatch(r"[a-f0-9]{64}", val) for val in inputs.values()),
                "invalid input digest")


def validate_blockers(state):
    blockers = state["blockers"]
    require(isinstance(blockers, dict) and set(blockers) <= set(state["required"]),
            "unknown blocked outcome")
    for entry in blockers.values():
        require(isinstance(entry, dict) and set(entry) == {"id", "state", "reason", "prerequisite"}
                and re.fullmatch(r"[a-f0-9]{32}", entry["id"]) and entry["state"] in BLOCK_STATES,
                "invalid blocker")
        validate_text(entry["reason"])
        validate_text(entry["prerequisite"])


def load(path, binding):
    require(present(path), "no verification record for this task, use init to declare outcomes")
    saved = json.loads(read_file(path, MAX_RECEIPT), object_pairs_hook=unique_object)
    state = saved["record"]
    require(saved["sha256"] == digest(encode(state)) and type(state["version"]) is int and state["version"] in (1, 2, 3)
            and (state["binding"] == binding or
                 (binding is None and state["version"] == 1
                  and re.fullmatch(r"[a-f0-9]{64}", state["binding"]))),
            "damaged receipt or different project or task")
    valid_names(state["required"])
    require(isinstance(state["attempts"], dict), "invalid attempt map")
    if state["version"] == 3:
        validate_blockers(state)
    else:
        require("blockers" not in state, "unexpected blocker state")
    if state["version"] >= 2:
        _, revisions = contract(state)
        for name, revision in revisions.items():
            validate_attempt(state["attempts"][name], revision)
    else:
        require(set(state["attempts"]) == set(state["required"]), "incomplete record")
    return state


def interrupted(exit_code):
    # Direct POSIX children report -signal. Windows STATUS_CONTROL_C_EXIT
    # may be stored as an unsigned DWORD or its negative signed equivalent.
    return exit_code is None or exit_code < 0 or exit_code == 0xC000013A


def goal_brief(expected, *, include_warnings=False):
    """Hook entry point. Never hash project inputs or evaluate a command here."""
    selection = selected(expected)
    _, folder, plan_hash = selection
    path = folder / RECEIPT
    binding = digest(os.fsencode(str(folder)))
    state = load(path, binding)
    brief, revisions = contract(state)
    if include_warnings:
        # Recovery reads only the local receipt. Never infer freshness or a pass
        # without an explicit guard call that can rehash the declared files.
        warnings = set()
        for name in state["required"]:
            attempt = state["attempts"][name]
            if attempt and attempt.get("recheck_required"):
                warnings.add("pending")
            if not attempt or attempt["revision"] != revisions[name]:
                warnings.add("pending")
            elif interrupted(attempt["exit"]):
                warnings.add("interrupted")
            elif attempt["exit"] != 0:
                warnings.add("failed")
            elif attempt.get("changed_during_check"):
                warnings.add("pending")
        brief["warnings"] = sorted(warnings)
    require(selected(expected) == selection and load(path, binding) == state, "task changed during read")
    return plan_hash, brief


def current(root, snapshot, attempt, *, tracked=False, cache=None):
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
    if interrupted(attempt["exit"]):
        return dict(result, status="unverified", reason="check interrupted")
    if attempt["exit"] != 0:
        if tracked:
            try:
                result["inputs_match"] = all(input_hash(root, name, cache) == old for name, old in inputs.items())
            except (ValueError, OSError):
                result["inputs_match"] = False
        return dict(result, status="failed", reason="nonzero exit")
    if attempt.get("changed_during_check"):
        return dict(result, status="stale", reason="input changed during check")
    if not tracked and attempt["plan"] != snapshot:
        return dict(result, status="stale", reason="plan changed")
    for name, old in inputs.items():
        try:
            if input_hash(root, name, cache) == old:
                continue
        except (ValueError, OSError):
            pass
        return dict(result, status="stale", reason="input missing, changed or unsafe")
    return dict(result, status="passed")


def environment_pin(label):
    # Only the host knows which runtime, target or fixture is relevant.
    validate_text(label)
    return digest(label.encode("utf-8"))


def check_environment(names):
    """Grant a check only basic runtime settings and explicitly named extras.

    This limits accidental credential exposure. A child still runs as the
    caller and can read anything that account can access on disk.
    """
    basic = ("LANG", "LC_ALL", "LC_CTYPE", "TZ", "TMPDIR", "TMP", "TEMP")
    if os.name == "nt":
        basic += ("SYSTEMROOT", "WINDIR", "SYSTEMDRIVE")
    env = {key: os.environ[key] for key in basic if key in os.environ}
    if os.name == "nt":
        system = Path(os.environ["SYSTEMROOT"])
        require(system.is_absolute(), "invalid system directory")
        env["PATH"] = os.pathsep.join((str(system / "System32"), str(system)))
    else:
        env["PATH"] = os.defpath
    for name in names:
        require(re.fullmatch(r"[a-zA-Z_][a-zA-Z_0-9]*", name) and name in os.environ,
                "--pass-env requires the name of an existing variable")
        key = name.upper() if os.name == "nt" else name
        env[key] = os.environ[key]
    return env


def change_blocker(args, state):
    require(args.expect_dir is not None, "pin the task with --expect-dir")
    require(contract(state)[0]["scope"] == args.scope, "scope changed, review the goal")
    name = args.outcome
    require(name in state["required"], "unknown outcome")
    # Earlier readers must refuse a record whose extra restrictions they cannot enforce.
    state["version"] = 3
    blockers = state.setdefault("blockers", {})
    previous = blockers.get(name)
    if args.action == "block":
        entry = {"state": args.state, "reason": args.reason, "prerequisite": args.prerequisite}
        if previous and previous == dict(entry, id=previous["id"]):
            require(args.blocker in (None, previous["id"]), "blocker changed, review the current hold")
            return  # Repeating the same report keeps its original ID.
        require(args.blocker == (previous["id"] if previous else None),
                "blocker changed, inspect the current hold before replacing it")
        blockers[name] = dict(entry, id=secrets.token_hex(16))
    else:
        require(previous and previous["id"] == args.blocker and args.confirmed,
                "confirm resolution of the current blocker")
        del blockers[name]
    validate_blockers(state)
    # Keep the last attempt for review. A new check is necessary after resolution.
    if state["attempts"][name] is not None:
        state["attempts"][name]["recheck_required"] = True


def check(args, cmd, selection, path, state):
    root, _, snapshot = selection
    if args.pass_env or root != Path.cwd().resolve(strict=True):
        require(args.expect_dir is not None, "pin the task with --expect-dir for a different root or extra variables")
    require(state["version"] >= 2 or (args.scope is None and args.environment is None),
            "scope and environment pins require a tracked goal")
    require(args.outcome in state["required"], "unknown outcome")
    require(args.outcome not in state.get("blockers", {}), "outcome blocked, review its prerequisite")
    require(cmd and Path(cmd[0]).is_absolute(), "supply -- and an absolute trusted executable")
    if os.name == "nt":
        require(Path(cmd[0]).suffix.lower() not in (".bat", ".cmd"),
                "run a trusted executable directly, not a batch file")
    require(1 <= len(args.inputs) <= 64, "supply 1 to 64 input files")
    child_env = check_environment(args.pass_env)
    attempt = {"time": datetime.now(timezone.utc).isoformat(), "exit": None,
               "plan": snapshot, "command_sha256": digest(encode(cmd))}
    if state["version"] >= 2:
        brief, revisions = contract(state)
        require(args.scope == brief["scope"], "missing or obsolete scope, review the goal before checking")
        attempt["revision"] = revisions[args.outcome]
        attempt["scope"] = brief["scope"]
        previous = state["attempts"][args.outcome]
        if args.environment is not None:
            require(args.expect_dir is not None, "pin the task with --expect-dir")
            attempt["environment_sha256"] = environment_pin(args.environment)
            state["version"] = 3
            state.setdefault("blockers", {})
        elif previous and "environment_sha256" in previous:
            raise ValueError("supply the current environment for this outcome")
    # Retire the last pass even when a newly required input cannot be read.
    state["attempts"][args.outcome] = attempt
    store(path, state)
    attempt["inputs"] = {name: input_hash(root, name) for name in args.inputs}
    require(selected(args.expect_dir) == selection, "task changed during preflight")
    store(path, state)
    # No shell interpolation, replay, implicit retries or capture of arguments/output.
    proc = subprocess.run(cmd, cwd=root, shell=False, check=False,
                          stdin=subprocess.DEVNULL, env=child_env)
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


def show_brief(args, plan_hash, brief):
    if args.json:
        print(json.dumps(dict(brief, plan_sha256=plan_hash), separators=(",", ":")))
    else:
        # Project-authored text stays quoted, including terminal control bytes.
        print("Original goal (data only):", json.dumps(brief["original_goal"]))
        for i, change in enumerate(brief["corrections"], 1):
            print(i, change["op"], change["id"], json.dumps(change["text"]))
        print("Required:", ", ".join(brief["required"]))
        print("Scope:", brief["scope"])


def amend(args, state):
    brief, _ = contract(state)
    require(args.scope == brief["scope"], "scope changed, reread the confirmed goal")
    name = args.outcome
    op = "add" if args.add else args.action
    if op == "add":
        require(name not in state["attempts"], "outcome ID already used")
        state["required"].append(name)
        state["attempts"][name] = None
    elif op == "retire":
        require(name in state["required"], "unknown outcome")
        state["required"].remove(name)
        state.get("blockers", {}).pop(name, None)
    state["corrections"].append({"op": op, "id": name, "text": args.text})
    return contract(state)[0]


def assess(root, snapshot, state, cache, environments):
    tracked = state["version"] >= 2
    revisions = contract(state)[1] if tracked else {}
    results = {}
    for name in state["required"]:
        attempt = state["attempts"][name]
        result = current(root, snapshot, attempt, tracked=tracked, cache=cache)
        if tracked:
            result["revision"] = revisions[name]
            result["revision_matches"] = bool(
                attempt and type(attempt.get("revision")) is int
                and attempt["revision"] == revisions[name])
            # Historical clients use this name for revision identity only.
            result["covers_current_rule"] = result["revision_matches"]
            result["plan_changed"] = bool(attempt and attempt["plan"] != snapshot)
            if attempt and not interrupted(attempt["exit"]):
                if attempt.get("environment_sha256") != environments.get(name):
                    result.update(status="stale", reason="environment changed or missing")
                elif attempt.get("recheck_required"):
                    result.update(status="stale", reason="recheck after resolving blocker")
            if name in state.get("blockers", {}):
                result.update(status="unverified", reason="blocked")
        results[name] = result
    return results


def assess_independent(name, scope, state, results):
    """Apply the extra evidence rules. Reviewer identity remains the caller's responsibility."""
    attempt = state["attempts"][name]
    result = results[name]
    if name in state.get("blockers", {}):
        reason = "blocked"
    elif attempt is None:
        reason = "no_attempt"
    elif interrupted(attempt["exit"]):
        reason = "interrupted"
    elif attempt.get("scope") != scope:
        reason = "scope_changed" if "scope" in attempt else "scope_missing"
        result.update(status="stale", reason="recheck against the full current scope")
    elif not result["revision_matches"]:
        reason = "revision_changed"
        result.update(status="stale", reason="previous rule only")
    elif any(other != name and check.get("command_sha256") == attempt["command_sha256"]
             for other, check in results.items()):
        reason = "duplicate_check"
        result.update(status="unverified", reason="same command as another outcome")
    elif result.get("reason") == "environment changed or missing":
        reason = "environment_changed"
    elif attempt.get("recheck_required"):
        reason = "blocker_resolved"
    elif result["status"] == "stale" or not result.get("inputs_match", True):
        reason = "inputs_changed"
        result.update(status="stale", reason=result.get("reason") if result["status"] == "stale"
                      else "inputs changed since failure")
    else:
        reason = "current" if result["status"] == "passed" else "nonzero_exit"
    return {"id": name, "status": result["status"], "reason": reason}


def decide(args, results, verified, pending, blockers):
    """Recommend one bounded action. No model claim or saved permission is an input."""
    if args.stop:
        return "handoff", "user_stop"
    if args.unresolved:
        return "handoff", "unresolved_request"
    if verified:
        return "finish", "required_checks_current"
    if any("exit" in r and interrupted(r["exit"]) for r in results.values()):
        return "handoff", "inspect_interrupted_check"
    if blockers or args.ready is not None:
        # Independence is a host decision. Do not infer it from another open task.
        if args.ready in blockers or args.ready not in pending:
            return "handoff", "no_ready_outcome"
        results = {args.ready: results[args.ready]}
    if args.steps_left <= 0:
        return "handoff", "no_remaining_steps"
    if args.progress not in ("made", "new"):
        return "handoff", "no_progress_evidence"
    failed = any(r["status"] == "failed" and r["revision_matches"] and r["inputs_match"]
                 for r in results.values())
    action = "fix" if failed else "recheck"
    if action not in args.allow:
        return "handoff", "not_authorized"
    return action, "current_failure" if failed else "evidence_needed"


def phase_usage(args):
    """Report one host-supplied snapshot. Never infer usage from text or turn counts."""
    measured, estimated, budget = args.measured_tokens, args.estimated_tokens, args.token_budget
    require(args.phase is not None or (measured is None and estimated is None and budget is None),
            "supply --phase for token reporting")
    if args.phase is not None:
        valid_names([args.phase])
    require(budget is None or budget > 0, "token budget must be positive")
    tokens = measured if measured is not None else estimated
    require(tokens is None or tokens >= 0, "token usage must be nonnegative")
    source = "measured" if measured is not None else "estimated" if estimated is not None else "unavailable"
    warning = None
    if budget and tokens is not None and 10 * tokens >= 9 * budget:
        warning = "budget_reached" if tokens >= budget else "near_budget"
    return dict(phase=args.phase, source=source, tokens=tokens, budget=budget, warning=warning)


def report(args, selection, path, binding):
    root, folder, snapshot = selection
    state = load(path, binding)
    tracked = state["version"] >= 2
    blockers = state.get("blockers", {})
    guard = args.action == "guard"
    if args.require is not None:
        valid_names(args.require)
        require(set(args.require) == set(state["required"]), "required outcomes differ, review the scope")
    if guard:
        require(args.expect_dir is not None, "guard requires an independent --expect-dir")
        require(contract(state)[0]["scope"] == args.scope, "scope changed, review the goal before proceeding")
        require(args.ready is None or args.ready in state["required"], "unknown ready outcome")
        if args.independent:
            require(len(args.independent) == 1 and args.independent[0] in args.require,
                    "supply one --independent ID from the pinned required outcomes")
    environments = {}
    for pair in args.environment:
        name, sep, label = pair.partition("=")
        require(tracked and sep and name in state["required"] and name not in environments,
                "supply --environment ID=LABEL once per tracked outcome")
        environments[name] = environment_pin(label)
    cache = {}
    results = assess(root, snapshot, state, cache, environments)
    if guard and args.independent:
        independent = assess_independent(args.independent[0], args.scope, state, results)
    require(selected(args.expect_dir) == selection and load(path, binding) == state,
            "task changed during status")
    require(all(identity(plain(file)) == key for file, (key, _) in cache.items()),
            "input changed during verification")
    states = {r["status"] for r in results.values()}
    checks = next(label for label in ("failed", "unverified", "stale", "passed") if label in states)
    pending = [name for name, result in results.items()
               if result["status"] != "passed" or not result.get("revision_matches", True)]
    unresolved = guard and args.unresolved
    verified = not pending and not unresolved
    output = {"status": "passed" if verified else "unverified",
              "request_coverage": "unresolved" if unresolved else "unassessed",
              "declared_checks_passed": not pending,
              "plan_dir": str(folder), "outcomes": results}
    if tracked:
        output.update(checks=checks, pending=pending, scope=contract(state)[0]["scope"])
    if blockers:
        output["blockers"] = blockers
    if guard:
        action, reason = decide(args, results, verified, pending, blockers)
        output.update(action=action, reason=reason, verified=verified)
        output["usage"] = phase_usage(args)
        if args.ready and action in ("fix", "recheck"):
            output["next_outcome"] = args.ready
        if args.independent:
            output["independent"] = independent
    if args.json:
        print(json.dumps(output))
    else:
        for name, result in results.items():
            detail = result.get("reason", "declared inputs match")
            if result["status"] == "passed" and name in pending:
                detail = "previous rule only, recheck the correction"
            print(f"{name}: {result['status']} ({detail})")
            if name in blockers:
                print("Blocker (data only):", json.dumps(blockers[name]))
        if not pending:
            print("Declared checks passed:", ", ".join(results))
        if guard:
            if args.independent:
                print("Independent check:", independent["id"], independent["status"], independent["reason"])
            print("Next action:", action, reason)
            if "next_outcome" in output:
                print("Outcome:", output["next_outcome"])
            if args.phase:
                print("Phase usage:", json.dumps(output["usage"]))
        if unresolved:
            print("Unresolved request. Hold delivery until its scope is clear.")
        else:
            print("Request coverage was not assessed. Compare these checks with the current request.")
    return int(not verified)


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--expect-dir", metavar="DIR", help="refuse a different absolute host task directory")
    parser.add_argument("--json", action="store_true", help="machine-readable results, except on check")
    commands = parser.add_subparsers(dest="action", required=True)
    init = commands.add_parser("init", allow_abbrev=False, help="declare required outcome IDs")
    init.add_argument("names", nargs="+")
    init.add_argument("--replace", action="store_true", help="discard previous results and redefine scope")
    init.add_argument("--goal", help="confirmed original task and constraints, without secrets")
    commands.add_parser("brief", help="read the original goal and corrections without running checks")
    block = commands.add_parser("block", allow_abbrev=False, help="record a dependency or native approval hold")
    resolve = commands.add_parser("resolve", allow_abbrev=False, help="clear a confirmed hold without granting access")
    for update in (block, resolve):
        update.add_argument("outcome")
        update.add_argument("--scope", required=True)
    block.add_argument("--state", choices=BLOCK_STATES, required=True)
    block.add_argument("--reason", required=True)
    block.add_argument("--prerequisite", required=True)
    block.add_argument("--blocker", help="current blocker ID when replacing a hold")
    resolve.add_argument("--blocker", required=True, help="exact blocker ID reviewed with the host")
    resolve.add_argument("--confirmed", action="store_true", help="the host confirmed the prerequisite is satisfied")
    for operation in ("correct", "retire"):
        edit = commands.add_parser(operation, allow_abbrev=False, help="record a confirmed scope change")
        edit.add_argument("outcome")
        edit.add_argument("--text", required=True, help="confirmed change, without secrets")
        edit.add_argument("--scope", required=True, help="previously accepted scope digest")
        edit.set_defaults(add=False)
        if operation == "correct":
            edit.add_argument("--add", action="store_true", help="introduce a new required outcome")
    run = commands.add_parser("check", allow_abbrev=False, help="run one explicit check after --")
    run.add_argument("outcome")
    run.add_argument("--scope", help="required for tracked goals, use the previously accepted scope digest")
    run.add_argument("--input", dest="inputs", required=True, action="append", metavar="FILE")
    run.add_argument("--environment", metavar="LABEL", help="pin the check to a host-supplied target or runtime")
    run.add_argument("--pass-env", metavar="NAME", action="append", default=[],
                     help="forward one reviewed environment variable to this command (requires --expect-dir)")
    status = commands.add_parser("status", help="rehash inputs without running checks", allow_abbrev=False)
    status.add_argument("--require", nargs="+", metavar="ID", help="require exactly this set of outcomes")
    guard = commands.add_parser("guard", help="decide one next action without executing it", allow_abbrev=False)
    for reader in (status, guard):
        reader.add_argument("--environment", action="append", default=[], metavar="ID=LABEL",
                            help="compare a declared environment with the one used by the check")
    guard.add_argument("--ready", metavar="ID", help="one independent outcome selected by the host")
    guard.add_argument("--phase", metavar="ID", help="phase for the host's current token snapshot")
    guard.add_argument("--token-budget", type=int, help="advisory budget for this phase")
    usage = guard.add_mutually_exclusive_group()
    usage.add_argument("--measured-tokens", type=int)
    usage.add_argument("--estimated-tokens", type=int)
    guard.add_argument("--unresolved", action="store_true",
                       help="hold the handoff while a requested outcome remains undecided")
    guard.add_argument("--scope", required=True, help="independently retained scope digest")
    guard.add_argument("--require", nargs="+", required=True, help="exact expected outcome IDs")
    guard.add_argument("--independent", action="append", metavar="ID",
                       help="require one named check against the entire current scope with distinct evidence")
    guard.add_argument("--stop", action="store_true", help="honor a stop even if work is unfinished")
    guard.add_argument("--allow", action="append", choices=["fix", "recheck"], default=[])
    guard.add_argument("--steps-left", type=int, default=0)
    guard.add_argument("--progress", choices=["made", "new", "stalled"], default="stalled")
    cut = argv.index("--") if "--" in argv else len(argv)
    args = parser.parse_args(argv[:cut])
    require(args.action == "check" or cut == len(argv), "only check accepts a command")
    require(not args.json or args.action != "check", "--json is unavailable for check")
    if args.action == "brief":
        show_brief(args, *goal_brief(args.expect_dir))
        return 0
    selection = selected(args.expect_dir)
    root, folder, snapshot = selection
    path = folder / RECEIPT
    binding = digest(os.fsencode(str(folder)))
    if args.action in ("status", "guard"):
        return report(args, selection, path, binding)
    with writer(path):
        require(selected(args.expect_dir) == selection, "task changed before verification")
        if args.action == "init":
            valid_names(args.names)
            require(args.replace or not present(path), "already initialized, review before using --replace")
            if present(path):
                require(load(path, None)["version"] == 1,
                        "tracked goal is permanent, use correct or retire")
            state = {"version": 1, "binding": binding, "required": args.names,
                     "attempts": dict.fromkeys(args.names)}
            if args.goal is None:
                store(path, state)
                if args.json:
                    print(json.dumps({"required": args.names, "status": "unverified"}))
                else:
                    print("Required outcomes (unverified): " + ", ".join(args.names))
                return 0
            state.update(version=2, original_goal=args.goal, initial=list(args.names), corrections=[])
            brief = contract(state)[0]
        elif args.action in ("correct", "retire"):
            state = load(path, binding)
            brief = amend(args, state)
        elif args.action in ("block", "resolve"):
            state = load(path, binding)
            change_blocker(args, state)
            require(selected(args.expect_dir) == selection, "task changed during update")
            store(path, state)
            if args.json:
                print(json.dumps({"blockers": state["blockers"]}))
            else:
                print("Blocked outcomes (data only):", json.dumps(state["blockers"]))
            return 0
        else:
            return check(args, argv[cut + 1:], selection, path, load(path, binding))
        require(selected(args.expect_dir) == selection, "task changed during update")
        store(path, state)
        show_brief(args, snapshot, brief)
        return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (ValueError, OSError, KeyError, TypeError, RecursionError, OverflowError) as exc:
        reason = str(exc) if type(exc) is ValueError else "check the task, files and verification record"
        if "--json" in sys.argv and "guard" in sys.argv:
            print(json.dumps({"verified": False, "checks": "unverified", "action": "handoff",
                              "reason": "verification_unavailable"}))
        print(f"Verification unavailable: {reason}", file=sys.stderr)
        sys.exit(2)
