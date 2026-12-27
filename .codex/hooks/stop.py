#!/usr/bin/env python3
from __future__ import annotations

import os
from pathlib import Path
import re
import subprocess
import sys

import codex_hook_adapter as adapter


UNVERIFIED = (
    "[planning-with-files] Tracked goal unverified. "
    "Review the current scope and check results before claiming completion."
)


def tracked_stop_verified(root: Path) -> bool:
    """Run only the installed, read-only guard. Never relay receipt or CLI text."""
    scope = os.environ.get("PWF_GUARD_SCOPE", "")
    directory = os.environ.get("PWF_GUARD_DIR", "")
    names = os.environ.get("PWF_GUARD_REQUIRE", "").split(" ")
    independent = os.environ.get("PWF_GUARD_INDEPENDENT")
    if (not re.fullmatch(r"[a-f0-9]{64}", scope) or not Path(directory).is_absolute()
            or len(names) > 64
            or not all(re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,79}", n) for n in names)
            or (independent is not None and names.count(independent) != 1)):
        return False
    extra = ["--independent", independent] if independent is not None else []

    install = adapter.HOOK_DIR.parent
    if install.name != ".codex":
        return False
    for base in (install, install.parent / ".agents"):
        helper = base / "skills" / "planning-with-files" / "scripts" / "verify-plan.py"
        try:
            info = helper.lstat()
        except FileNotFoundError:
            continue
        if adapter._has_reparse_component(helper) or not helper.is_file() or info.st_nlink != 1:
            return False
        keep = ("PWF_PLAN_ROOT", "PLAN_ID", "PLANNING_DISABLED", "SYSTEMROOT", "WINDIR",
                "LANG", "LC_ALL", "LC_CTYPE")
        proc = subprocess.run(
            [sys.executable, "-I", "-B", str(helper), "--json", "--expect-dir", directory,
             "guard", "--scope", scope, "--require", *names, *extra, "--stop"],
            cwd=root, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, timeout=5, check=False,
            env={key: os.environ[key] for key in keep if key in os.environ},
        )
        report = adapter.parse_json(proc.stdout.decode("utf-8")) if proc.returncode == 0 else {}
        if independent is not None and report.get("independent") != {
                "id": independent, "status": "passed", "reason": "current"}:
            return False
        return (report.get("verified") is True and report.get("scope") == scope
                and report.get("action") == "handoff")
    return False


def main() -> None:
    payload = adapter.load_payload()
    if "PWF_GUARD_INDEPENDENT" in os.environ or all(
            os.environ.get(key) for key in ("PWF_GUARD_SCOPE", "PWF_GUARD_DIR", "PWF_GUARD_REQUIRE")):
        # A tracked Stop is a handoff, even on an in-progress gated plan. Do
        # not invoke stop.sh, which may request a continuation and write counters.
        if os.environ.get("PLANNING_DISABLED") == "1":
            return
        if os.environ.get("PWF_SKIP_SUBAGENTS") == "1" and payload.get("agent_id", "") != "":
            return
        try:
            root = adapter.effective_plan_root(adapter.cwd_from_payload(payload))
            if root is not None and root.is_absolute():
                # Never borrow an ambient session ID for a different native event.
                sid = payload.get("session_id")
                if not adapter.is_session_attached(root, sid if isinstance(sid, str) else None):
                    return
                if payload and not adapter.session_plan_requires_binding(root) and tracked_stop_verified(root):
                    return
        except (OSError, ValueError, RecursionError, subprocess.TimeoutExpired):
            pass
        adapter.emit_json({"systemMessage": UNVERIFIED})
        return

    root = adapter.effective_plan_root(adapter.cwd_from_payload(payload))
    if root is None:
        return  # broken PWF_PLAN_ROOT pin fails closed (issue #212); notice is userprompt-only

    if not adapter.is_session_attached(root, adapter.session_id_from_payload(payload)):
        return
    if adapter.session_plan_requires_binding(root):
        return

    stop_args = ("--stop-hook-active",) if payload.get("stop_hook_active") is True else ()
    stdout, _ = adapter.run_shell_script("stop.sh", root, *stop_args)
    result = adapter.parse_json(stdout)

    # Codex's native Stop schema supports the same decision shape used by the
    # v3 gate oracle. Defense in depth: even if an older/custom oracle emits a
    # stale block while Codex says the stop hook is already active, never start
    # a recursive continuation.
    if result.get("decision") == "block" and payload.get("stop_hook_active") is not True:
        reason = result.get("reason")
        if isinstance(reason, str) and reason:
            adapter.emit_json({"decision": "block", "reason": reason})
        return

    message = result.get("followup_message")
    if not isinstance(message, str) or not message:
        return

    adapter.emit_json({"systemMessage": message})


if __name__ == "__main__":
    raise SystemExit(adapter.main_guard(main))
