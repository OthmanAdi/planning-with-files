"""The inline MastraCode and Cursor hooks must preserve saved progress times."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess

import pytest


ROOT = Path(__file__).resolve().parents[1]
CURSOR = ROOT / ".cursor" / "hooks" / "user-prompt-submit.sh"


@pytest.mark.parametrize(
    "host,shell",
    [("mastracode", "sh"), ("cursor", "sh"), ("cursor", "powershell"), ("cursor", "pwsh")],
)
def test_saved_progress_times_are_stable(tmp_path: Path, host: str, shell: str) -> None:
    if not shutil.which(shell):
        pytest.skip(f"requires {shell}")
    if host == "mastracode":
        hooks = json.loads((ROOT / ".mastracode/hooks.json").read_text(encoding="utf-8"))
        command = [shell, "-c", hooks["UserPromptSubmit"][0]["command"]]
    elif shell == "sh":
        command = [shell, str(CURSOR)]
    else:
        command = [
            shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
            str(CURSOR.with_suffix(".ps1")),
        ]

    env = os.environ.copy()
    for key in ("PLAN_ID", "PWF_PLAN_ROOT", "PLANNING_DISABLED"):
        env.pop(key, None)
    (tmp_path / "task_plan.md").write_bytes(b"# Plan\n")
    tail = (
        "Do not deploy before 2026-12-19T13:30:00Z\n"
        + "detail\n" * 17
        + "FAILED at 2026-12-19T07:25:41.123-05:00\n"
        + "Retry after 2026-12-19T16:30:10.456+02:00\n"
    )
    (tmp_path / "progress.md").write_bytes(("outside preview\n" + tail).encode())

    def inject() -> bytes:
        return subprocess.run(
            command, cwd=tmp_path, env=env, capture_output=True, check=True, timeout=30
        ).stdout

    first = inject()
    assert tail in first.decode("utf-8-sig").replace("\r\n", "\n")
    assert b"outside preview" not in first
    assert first == inject()
