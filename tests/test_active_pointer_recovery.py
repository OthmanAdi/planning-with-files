"""A partially saved or unsafe active plan must not expose another task."""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills/planning-with-files/scripts"
SH = shutil.which("sh")
PS = shutil.which("pwsh") or shutil.which("powershell")
PYTHON = [sys.executable, "-I", "-B", str(SCRIPTS / "inject-plan.py")]
SHELL = [SH, str(SCRIPTS / "inject-plan.sh")]
NEED_SH = pytest.mark.skipif(not SH, reason="requires sh")
INJECTORS = [
    pytest.param([*PYTHON, "--context=userprompt"], id="python"),
    pytest.param([*SHELL, "--context=userprompt"], id="shell", marks=NEED_SH),
    pytest.param([SH, str(SCRIPTS / "skill-hook.sh"), "--event=userprompt"],
                 id="skill-hook", marks=NEED_SH),
]
RESOLVERS = [
    pytest.param([SH, str(SCRIPTS / "resolve-plan-dir.sh"), "--include-pinned-root"],
                 id="sh", marks=NEED_SH),
    pytest.param([PS, "-NoProfile", "-NonInteractive", "-File",
                  str(SCRIPTS / "resolve-plan-dir.ps1"), "-IncludePinnedRoot"],
                 id="ps1", marks=pytest.mark.skipif(not PS, reason="requires PowerShell")),
]


def run(command, cwd, **selectors):
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("PWF_") and k not in ("PLAN_ID", "PLANNING_DISABLED", "PYTHON_BIN")}
    env.update(PWF_TRUSTED_PYTHON=sys.executable, XDG_CACHE_HOME=str(cwd / ".cache"),
               CLAUDE_PLUGIN_ROOT=str(SCRIPTS.parent), **selectors)
    result = subprocess.run(command, cwd=cwd, env=env, input=b'{"session_id":"recovery"}',
                            capture_output=True, timeout=90)
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def plan(directory, marker):
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "task_plan.md").write_bytes(b"# " + marker + b"\n")
    (directory / "progress.md").write_bytes(marker + b" PASS\n")


def interrupted_save(root):
    plan(root, b"ROOT-DECOY")
    plan(root / ".planning/beta", b"BETA-DECOY")
    alpha = root / ".planning/alpha"
    alpha.mkdir()
    (alpha / "progress.md").write_bytes(b"ALPHA in recovery\n")
    (root / ".planning/.active_plan").write_bytes(b"\xef\xbb\xbfalpha\r\n")


def unsafe_pointer(root, kind):
    pointer = root / ".planning/.active_plan"
    pointer.parent.mkdir(exist_ok=True)
    if kind == "directory":
        pointer.mkdir()
    else:
        target = root / "pointer.txt"
        if kind == "symlink":
            target.write_bytes(b"beta\n")
        try:
            pointer.symlink_to(target)
        except OSError as exc:
            pytest.skip(f"file symlinks unavailable: {exc}")


@pytest.mark.parametrize("command", INJECTORS)
def test_bom_pointer_keeps_planless_directory_selected(tmp_path, command):
    interrupted_save(tmp_path)
    assert run(command, tmp_path) == b""
    assert b"BETA-DECOY" in run(command, tmp_path, PLAN_ID="beta")


@pytest.mark.parametrize("command", INJECTORS + RESOLVERS)
@pytest.mark.parametrize("kind", ["directory", "symlink", "dangling"])
def test_unsafe_pointer_cannot_fall_through_to_single_named_plan(tmp_path, command, kind):
    plan(tmp_path / ".planning/beta", b"BETA-DECOY")
    unsafe_pointer(tmp_path, kind)
    assert run(command, tmp_path) == b""


@pytest.mark.parametrize("command", INJECTORS + RESOLVERS)
def test_stale_pointer_blocks_pinned_legacy_fallback(tmp_path, command):
    project = tmp_path / "pinned project"
    plan(tmp_path, b"LAUNCH-DECOY")
    plan(project, b"ROOT-DECOY")
    (project / ".planning").mkdir()
    (project / ".planning/.active_plan").write_bytes(b"archived\n")
    assert run(command, tmp_path, PWF_PLAN_ROOT=str(project)) == b""


@pytest.mark.parametrize("command", INJECTORS[:2])
def test_preserve_normal_fallback_and_explicit_binding(tmp_path, command):
    plan(tmp_path, b"LEGACY")
    pin = {"PWF_PLAN_ROOT": str(tmp_path)}
    assert b"LEGACY" in run(command, tmp_path, **pin)
    pointer = tmp_path / ".planning/.active_plan"
    pointer.parent.mkdir()
    pointer.write_bytes(b"archived\n")
    assert b"LEGACY" in run(command, tmp_path)
    plan(tmp_path / ".planning/beta", b"BETA")
    assert b"BETA" in run(command, tmp_path, **pin)
    pointer.unlink()
    pointer.mkdir()
    assert b"BETA" in run(command, tmp_path, PLAN_ID="beta")


@pytest.mark.parametrize("command", [
    pytest.param([*PYTHON, "--claude-event=post-tool-use"], id="python"),
    pytest.param([SH, str(ROOT / "hooks/claude-hook.sh"), "post-tool-use"],
                 id="shell", marks=NEED_SH),
])
@pytest.mark.parametrize("state", ["interrupted", "directory"])
def test_dispatcher_cannot_nudge_an_unrelated_legacy_plan(tmp_path, command, state):
    if state == "interrupted":
        interrupted_save(tmp_path)
    else:
        plan(tmp_path, b"ROOT-DECOY")
        unsafe_pointer(tmp_path, state)
    assert run(command, tmp_path, PWF_FAST_PATH="0") == b""
