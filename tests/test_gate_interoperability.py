"""Switch gate implementations against one real plan and its sidecars."""
import importlib
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import types

import pytest

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "skills" / "planning-with-files" / "scripts"


def test_shell_powershell_and_hermes_share_progress_and_phase_budget(tmp_path, monkeypatch):
    ps = shutil.which("powershell.exe") or shutil.which("pwsh")
    if not ps:
        pytest.skip("PowerShell unavailable")
    env = os.environ.copy()
    for key in list(env):
        if key.startswith(("PWF_", "CLAUDE_", "CODEX_")) or key in ("PLAN_ID", "PLANNING_DISABLED"):
            env.pop(key, None)
    env["PWF_GATE_CAP"] = "4"
    if os.name == "nt":
        adapter = runpy.run_path(str(REPO / ".codex" / "hooks" / "codex_hook_adapter.py"))
        sh, paths = adapter["_windows_git_bash"]()
        env["PATH"] = os.pathsep.join([*paths, env.get("PATH", "")])
    else:
        sh = shutil.which("sh")
    if not sh:
        pytest.skip("POSIX shell unavailable")

    pkg = types.ModuleType("pwf_interop_hermes")
    pkg.__path__ = [str(REPO / ".hermes" / "plugins" / "planning-with-files")]
    monkeypatch.setitem(sys.modules, pkg.__name__, pkg)
    hermes = importlib.import_module(pkg.__name__ + ".planning_files")
    monkeypatch.setenv("PWF_GATE_CAP", "4")
    monkeypatch.delenv("PLANNING_DISABLED", raising=False)
    (tmp_path / ".mode").write_text("autonomous gate\n")
    plan = tmp_path / "task_plan.md"
    plan.write_text("### Phase 1: Build\n**Status:** in_progress\n### Phase 2: Test\n**Status:** pending\n")
    progress = tmp_path / "progress.md"
    progress.write_text("start\n")

    def invoke(kind):
        if kind == "hermes":
            return hermes.evaluate_gate(tmp_path, tmp_path) is not None
        command = ([sh, str(REPO / ".codex" / "hooks" / "stop.sh")] if kind == "codex" else
                   [sh, str(SCRIPTS / "check-complete.sh"), "--gate"] if kind == "sh" else
                   [ps, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
                    str(SCRIPTS / "check-complete.ps1"), "-Gate"])
        result = subprocess.run(command, cwd=tmp_path, env=env, input='{"stop_hook_active":false}',
                                capture_output=True, text=True, encoding="utf-8", timeout=60)
        assert result.returncode == 0, result.stderr
        return any(json.loads(line).get("decision") == "block" for line in result.stdout.splitlines() if line.startswith("{"))

    assert invoke("sh")
    assert (tmp_path / ".gate_last_progress").read_text().strip() == "0|1|1|0"
    assert not invoke("hermes")
    progress.write_text("start\nsolo progress\n")
    assert invoke("ps")
    assert not invoke("sh")
    def append_worker(name):
        result = subprocess.run([sh, str(SCRIPTS / "ledger-append.sh"), "progress", "work done",
                                 "--agent", name], cwd=tmp_path, env=env, capture_output=True,
                                text=True, encoding="utf-8", timeout=60)
        assert result.returncode == 0, result.stderr
        assert json.loads((tmp_path / f"ledger-{name}.jsonl").read_text())["agent"] == name

    append_worker("worker1")
    assert invoke("hermes")
    assert (tmp_path / ".gate_last_progress").read_text().strip() == "0|1|2|1"
    assert not invoke("codex")
    append_worker("worker2")
    assert invoke("codex")
    assert (tmp_path / ".gate_last_progress").read_text().strip() == "0|1|2|2"
    assert not invoke("ps")  # the cap remains reached across hosts
    plan.write_text("### Phase 1: Build\n**Status:** complete\n### Phase 2: Test\n**Status:** in_progress\n")
    assert invoke("sh")
    assert (tmp_path / ".stop_blocks").read_text().strip() == "1"
    assert (tmp_path / ".gate_last_complete").read_text().strip() == "1"
    assert not invoke("hermes")
