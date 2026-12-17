"""Exercise the advertised direct skill commands outside a repository install."""
from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import subprocess

import pytest


ROOT = Path(__file__).resolve().parents[1]
ADAPTERS = (".hermes", ".opencode", ".mastracode")
SH = shutil.which("sh")
PS = shutil.which("pwsh") or shutil.which("powershell")
RUNTIMES = (
    pytest.param("sh", marks=pytest.mark.skipif(not SH, reason="sh unavailable")),
    pytest.param("ps1", marks=pytest.mark.skipif(not PS, reason="PowerShell unavailable")),
)


def run(project, scripts, runtime, name, *args, **pins):
    launcher = [SH] if runtime == "sh" else [PS, "-NoProfile", "-NonInteractive", "-File"]
    env = {k: v for k, v in os.environ.items()
           if k not in {"PLAN_ID", "PWF_PLAN_ROOT", "PLANNING_DISABLED"}}
    return subprocess.run(
        [*launcher, str(scripts / f"{name}.{runtime}"), *args],
        cwd=project, input="{}", env={**env, **pins},
        capture_output=True, encoding="utf-8", errors="replace", timeout=30,
    )


@pytest.mark.parametrize("runtime", RUNTIMES)
@pytest.mark.parametrize("adapter", ADAPTERS)
def test_direct_bundle_named_plan_and_validation(tmp_path, runtime, adapter):
    # Copy the install as the host sees it. A missing sibling helper must fail
    # here, even if a full repository checkout would supply it by accident.
    skill = shutil.copytree(ROOT / adapter / "skills/planning-with-files", tmp_path / "installed skill")
    project = tmp_path / "my project"
    project.mkdir()
    decoy = project / "task_plan.md"
    decoy.write_bytes(b"# Unrelated root plan\n")
    scripts = skill / "scripts"
    init = run(project, scripts, runtime, "init-session", "Isolated Work")
    assert init.returncode == 0, init.stdout + init.stderr
    match = re.search(r"^PLAN_ID=(\d{4}-\d{2}-\d{2}-isolated-work)$", init.stdout, re.M)
    assert match, init.stdout
    plan_id = match.group(1)
    directory = project / ".planning" / plan_id
    plan = directory / "task_plan.md"
    assert (project / ".planning/.active_plan").read_text(encoding="utf-8-sig").strip() == plan_id
    for name in ("progress.md", "findings.md", "task_plan.md"):
        assert (directory / name).is_file()
    assert {p.name for p in project.iterdir()} == {".planning", "task_plan.md"}
    assert decoy.read_bytes() == b"# Unrelated root plan\n"

    flag = ["--validate"] if runtime == "sh" else ["-Validate", "-PlanFile"]
    before = plan.read_bytes()
    good = run(project, scripts, runtime, "check-complete", *flag, str(plan))
    assert good.returncode == 0, good.stdout + good.stderr
    assert "valid (5 phases)" in good.stdout, good.stdout
    # Even with the named plan selected, an explicit path wins and an invalid
    # phase layout must fail instead of returning an advisory exit code.
    bad = run(project, scripts, runtime, "check-complete", *flag, str(decoy), PLAN_ID=plan_id)
    assert bad.returncode == 1, bad.stdout + bad.stderr
    assert "invalid" in (bad.stdout + bad.stderr).lower()
    assert plan.read_bytes() == before
    assert decoy.read_text(encoding="utf-8") == "# Unrelated root plan\n"


@pytest.mark.parametrize("pin", ["PLAN_ID", "PWF_PLAN_ROOT"])
@pytest.mark.parametrize("runtime", RUNTIMES)
def test_rejected_selector_never_reports_or_gates_another_plan(tmp_path, runtime, pin):
    (tmp_path / "task_plan.md").write_text(
        "### Phase 1: Wrong task\n**Status:** in_progress\n", encoding="utf-8")
    (tmp_path / ".mode").write_text("autonomous gate\n", encoding="utf-8")
    pins = {pin: "missing" if pin == "PLAN_ID" else str(tmp_path / "missing")}
    for flags in ([], ["--gate" if runtime == "sh" else "-Gate"]):
        result = run(tmp_path, ROOT / "scripts", runtime, "check-complete", *flags, **pins)
        assert result.returncode == 0, result.stderr
        assert "0/1" not in result.stdout, result.stdout
        assert "block" not in result.stdout, result.stdout
        assert "Wrong task" not in result.stdout, result.stdout
        assert {p.name for p in tmp_path.iterdir()} == {".mode", "task_plan.md"}


@pytest.mark.parametrize("runtime", RUNTIMES)
def test_pinned_legacy_check_tracks_only_the_selected_project(tmp_path, runtime):
    project = tmp_path / "nested [work]"
    project.mkdir()
    decoy = tmp_path / "task_plan.md"
    decoy.write_text("### Phase 1: Wrong task\n**Status:** complete\n", encoding="utf-8")
    (project / "task_plan.md").write_text(
        "### Phase 1: Review\n**Status:** in_progress\n"
        "### Phase 2: Test\n**Status:** pending\n", encoding="utf-8")
    (project / ".mode").write_text("autonomous gate\n", encoding="utf-8")
    flags = (["--validate", "--phase-counts", "--gate"] if runtime == "sh"
             else ["-Validate", "-PhaseCounts", "-Gate"])

    def check(*args, **extra):
        return run(tmp_path, ROOT / "scripts", runtime, "check-complete", *args,
                   **{"PWF_PLAN_ROOT": str(project), **extra})

    report = check()
    assert report.returncode == 0
    assert "0/2" in report.stdout, report.stdout + report.stderr
    validated = check(flags[0])
    assert validated.returncode == 0 and "valid (2 phases)" in validated.stdout
    assert check(flags[1]).stdout.strip() == "2 0"
    gated = check(flags[2])
    assert '"block"' in gated.stdout and "Review" in gated.stdout, gated.stdout + gated.stderr
    assert (project / ".stop_blocks").read_text(encoding="utf-8-sig").strip() == "1"
    assert not (tmp_path / ".stop_blocks").exists()

    assert check(flags[0], PWF_PLAN_ROOT=project.name).returncode == 1
    assert check(flags[0], PLAN_ID="unknown").returncode == 1

    # A named plan wins over the same project's legacy file. Adding a second
    # one must create ambiguity instead of falling back to either root.
    for name in ("alpha", "beta"):
        named = project / ".planning" / name
        named.mkdir(parents=True)
        (named / "task_plan.md").write_text(
            "### Phase 1: Named task\n**Status:** pending\n", encoding="utf-8")
        if name == "alpha":
            assert check(flags[1]).stdout.strip() == "1 0"
    assert check(flags[0]).returncode == 1
    assert check(flags[1]).stdout.strip() == ""
    assert check(flags[1], PLAN_ID="alpha").stdout.strip() == "1 0"
