"""Only an exact gate token opts a plan into Stop continuation (#238)."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest


SCRIPTS = Path(__file__).resolve().parents[1] / "skills/planning-with-files/scripts"
BOM = b"\xef\xbb\xbf"


@pytest.fixture(params=["sh", "powershell", "pwsh"])
def shell(request):
    executable = shutil.which(request.param)
    if not executable:
        pytest.skip(f"{request.param} unavailable")
    return request.param, executable


def invoke(shell, root, script, *args, **pins):
    name, executable = shell
    env = {k: v for k, v in os.environ.items()
           if k not in ("PLAN_ID", "PLANNING_DISABLED", "PYTHON_BIN") and not k.startswith("PWF_")}
    env.update(PWF_TRUSTED_PYTHON=sys.executable, **pins)
    if name == "sh":
        command = [executable, str(SCRIPTS / (script + ".sh"))]
    else:
        command = [executable, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                   "-File", str(SCRIPTS / (script + ".ps1"))]
    result = subprocess.run([*command, *args], cwd=root, env=env, input=b"{}",
                            capture_output=True, timeout=60)
    assert result.returncode == 0, (result.stdout, result.stderr)
    return result.stdout


@pytest.mark.parametrize(("root_mode", "plan_mode", "enabled"), [
    (b"gate\r\n", None, True),
    (None, b"gate", True),
    (BOM + b"gate", b"autonomous", True),
    (b"autonomous", b"\tgate\r\n", True),
    (b"autonomous\r\n\tgate\tinject-smart\r\n", b"not-gated", True),
    (b"investigate", None, False),
    (None, b"autonomous gate-off gated", False),
    (b"GATE", b"Gate", False),
    (b"autonomous", b"investigate", False),
    (b"no-gate", b"gate=off", False),
])
def test_root_or_selected_plan_needs_a_whole_lowercase_token(shell, tmp_path, root_mode, plan_mode, enabled):
    root = tmp_path / "workspace"
    plan = root / ".planning" / "named"
    plan.mkdir(parents=True)
    (plan / "task_plan.md").write_text("### Phase 1: Work\n**Status:** in_progress\n")
    (plan / "progress.md").write_text("Already recorded\n")
    for folder, mode in ((root, root_mode), (plan, plan_mode)):
        if mode is not None:
            (folder / ".mode").write_bytes(mode)
    before = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
    flag = "--gate" if shell[0] == "sh" else "-Gate"
    out = invoke(shell, tmp_path, "check-complete", flag, PLAN_ID="named", PWF_PLAN_ROOT=str(root))
    blocks = [json.loads(line) for line in out.splitlines() if line.startswith(b"{")]
    if enabled:
        assert len(blocks) == 1 and blocks[0]["decision"] == "block", out
        assert (plan / ".stop_blocks").read_text().strip() == "1"
        assert not (root / ".stop_blocks").exists()
    else:
        assert not blocks and b"Task in progress" in out, out
        assert before == {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}


@pytest.mark.parametrize(("root_mode", "expected"), [
    (b"investigate gate-off GATE", None),
    (b"autonomous\tinvestigate\r\n", "autonomous"),
    (BOM + b"gate\r\n", "autonomous gate"),
    (b"inject-smart\r\n \tgate\t", "autonomous gate"),
])
def test_named_initializer_honors_the_same_gate_floor(shell, tmp_path, root_mode, expected):
    (tmp_path / ".mode").write_bytes(root_mode)
    invoke(shell, tmp_path, "init-session", "Work")
    planning = tmp_path / ".planning"
    plan = planning / (planning / ".active_plan").read_text(encoding="utf-8-sig").strip()
    assert (plan / "task_plan.md").is_file()
    assert (tmp_path / ".mode").read_bytes() == root_mode
    if expected is None:
        assert not (plan / ".mode").exists()
        assert not (plan / ".stop_blocks").exists()
    else:
        assert (plan / ".mode").read_text(encoding="utf-8-sig").strip() == expected
        assert (plan / ".stop_blocks").read_text(encoding="utf-8-sig").strip() == "0"
