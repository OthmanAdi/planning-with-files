"""A missing ledger helper must never opt a user into sharing their raw notes."""
import hashlib
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills/planning-with-files/scripts"
SH = shutil.which("sh")


@pytest.mark.parametrize("mode", ["autonomous", "autonomous gate"])
@pytest.mark.parametrize("summary", [None, "exit 0", "echo partial; exit 1"])
def test_summary_unavailable_keeps_plan_private(tmp_path, mode, summary):
    project = tmp_path / "work"
    project.mkdir()
    helpers = tmp_path / "installed"
    helpers.mkdir()
    for name in ("inject-plan.py", "inject-plan.sh"):
        shutil.copyfile(SCRIPTS / name, helpers / name)
    if summary is not None:
        (helpers / "ledger-summary.sh").write_bytes(("#!/bin/sh\n" + summary + "\n").encode())
    plan = b"# Checked plan\n### Phase 1: Work\n- **Status:** in_progress\n"
    (project / "task_plan.md").write_bytes(plan)
    (project / ".plan-attestation").write_bytes(hashlib.sha256(plan).hexdigest().encode())
    (project / "progress.md").write_bytes(b"PRIVATE-WORKER-NOTE\n")
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("PLAN_", "PLANNING_", "PWF_"))}
    env.update(XDG_CACHE_HOME=str(tmp_path / "cache"), PWF_TRUSTED_PYTHON=Path(sys.executable).as_posix())
    commands = [[sys.executable, "-I", "-B", str(helpers / "inject-plan.py")]]
    if SH:
        commands.append([SH, (helpers / "inject-plan.sh").as_posix()])
    for label in (mode, "legacy"):
        (project / ".mode").write_bytes((label + "\n").encode())
        for cmd in commands:
            raw = subprocess.check_output(cmd + ["--context=userprompt"], env=env, cwd=project, timeout=30)
            assert b"Checked plan" in raw
            if label == "legacy":
                assert b"PRIVATE-WORKER-NOTE" in raw
            else:
                assert b"Ledger summary unavailable." in raw
                assert b"PRIVATE-WORKER-NOTE" not in raw
                assert b"partial" not in raw


def test_ledger_shell_ignores_cwd_and_relative_search_entries(tmp_path, monkeypatch):
    shell = runpy.run_path(str(SCRIPTS / "inject-plan.py"))["ledger_shell"]
    monkeypatch.chdir(tmp_path)
    # No test executable or command is launched by this check.
    env = {"PATH": os.pathsep.join(["", ".", "bin", str(tmp_path)])}
    if os.name == "nt":
        with monkeypatch.context() as m:
            m.setattr(os.path, "isfile", lambda path: True)
            assert shell(env) == ""
            other = tmp_path.parent / "host bin"
            env["PATH"] += os.pathsep + str(other)
            assert Path(shell(env)) == other / "sh.exe"
            env["PWF_PLAN_ROOT"] = str(other)
            assert shell(env) == ""
    else:
        assert shell(env) in ("/bin/sh", "/usr/bin/sh")
