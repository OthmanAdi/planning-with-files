"""The standalone tool hooks require shell eligibility before Python dispatch."""
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest


HOOK = (Path(__file__).resolve().parents[1] / "skills" / "planning-with-files"
        / "scripts" / "skill-hook.sh")
pytestmark = pytest.mark.skipif(not shutil.which("sh"), reason="POSIX sh required")


@pytest.mark.parametrize("event", ["pretool", "posttool"])
@pytest.mark.parametrize("source,skip", [
    ("PWF_TRUSTED_PYTHON", "1"), ("PATH", "1"), ("PYTHON_BIN", "0"),
])
def test_rejected_plan_never_starts_tool_interpreter(tmp_path, event, source, skip):
    root = tmp_path / "test project"
    root.mkdir()
    cache = tmp_path / "cache"
    cache.mkdir()
    plan = root / "task_plan.md"
    plan.write_bytes(b"# Eligible plan\n")
    (root / ".planning").mkdir()

    # Record every invocation, including probes. Use the same interpreter for
    # an eligible main session to prove the selected path really is runnable.
    log = tmp_path / "calls"
    probe = tmp_path / "test bin" / "python3"
    probe.parent.mkdir()
    probe.write_bytes(
        b'#!/bin/sh\n'
        b'printf "%s\\n" "$*" >> "$PWF_TEST_LOG"\n'
        b'exec "$PWF_TEST_PYTHON" "$@"\n'
    )
    probe.chmod(0o700)
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("PWF_") and k not in ("PLAN_ID", "PLANNING_DISABLED", "PYTHON_BIN")}
    env.update(XDG_CACHE_HOME=str(cache), PWF_SKIP_SUBAGENTS=skip,
               PWF_TEST_LOG=log.as_posix(), PWF_TEST_PYTHON=Path(sys.executable).as_posix())
    if source == "PATH":
        env["PATH"] = str(probe.parent) + os.pathsep + env["PATH"]
    else:
        env[source] = probe.as_posix()

    def run(**settings):
        result = subprocess.run(
            ["sh", str(HOOK), "--event=" + event], cwd=root, env={**env, **settings},
            input=b'{"session_id":"main"}', capture_output=True, timeout=60,
        )
        assert result.returncode == 0, result.stderr
        return result.stdout

    for settings in ({"PLANNING_DISABLED": "1"}, {"PLAN_ID": "missing"},
                     {"PWF_PLAN_ROOT": "relative"}):
        assert run(**settings) == b""
        assert not log.exists(), settings
    plan.unlink()  # The empty .planning directory still requires preflight.
    assert run() == b""
    assert not log.exists()
    assert not list(cache.iterdir())

    plan.write_bytes(b"# Eligible plan\n")
    assert (b"Eligible plan" if event == "pretool" else b"Update progress.md") in run()
    calls = log.read_bytes()
    assert (b"--hook-main-agent" in calls) == (skip == "1")
    assert b"-I -c" in calls
