"""Quick plans use the existing selector, phase parser, and opt-in mode files."""

import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess

import pytest


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills" / "planning-with-files" / "scripts"
RUNTIMES = [name for name in ("sh", "pwsh", "powershell") if shutil.which(name)]
FILES = {"task_plan.md", "findings.md", "progress.md"}


def invoke(root, runtime, script, *args, success=True):
    env = {
        k: v for k, v in os.environ.items()
        if k not in {"PLAN_ID", "PWF_PLAN_ROOT", "PLANNING_DISABLED", "CDPATH"}
    }
    shell = runtime == "sh"
    command = [runtime] if shell else [runtime, "-NoProfile", "-File"]
    path = SCRIPTS / (script + (".sh" if shell else ".ps1"))
    result = subprocess.run(
        [*command, path.as_posix(), *args], cwd=root, env=env, text=True,
        encoding="utf-8-sig", errors="replace", capture_output=True, timeout=60,
    )
    assert (result.returncode == 0) == success, result.stdout + result.stderr
    return result.stdout + result.stderr


def read(path):
    return path.read_text(encoding="utf-8-sig")


def assert_checkpoint(log):
    tail = log.strip().splitlines()[-1].lower()
    for field in ("checkpoint", "scope", "outcome", "tested inputs", "latest result",
                  "evidence source", "next action", "superseded"):
        assert field in tail


@pytest.mark.parametrize("runtime", RUNTIMES)
def test_quick_root_is_trackable_and_preserves_existing_work(tmp_path, runtime):
    quick = "--quick" if runtime == "sh" else "-Quick"
    invoke(tmp_path, runtime, "init-session", quick)
    assert {p.name for p in tmp_path.iterdir()} == FILES
    plan = read(tmp_path / "task_plan.md")
    assert [s for s in plan.splitlines() if s.startswith("### Phase ")] == [
        "### Phase 1: Deliver and verify"
    ]
    assert plan.count("**Status:**") == 1
    assert "- **Status:** in_progress" in plan
    for s in ("## Goal", "## Next Step", "## Current Phase\nPhase 1", "## Phases",
              "- [ ]", "Expected evidence", "## Follow-up"):
        assert s in plan
    assert_checkpoint(read(tmp_path / "progress.md"))
    assert sum(len(read(tmp_path / p).split()) for p in FILES) < 150
    validate = "--validate" if runtime == "sh" else "-Validate"
    assert "Plan format valid" in invoke(tmp_path, runtime, "check-complete", validate)
    assert "0/1" in invoke(tmp_path, runtime, "check-complete")
    for p in FILES:
        (tmp_path / p).write_text("Owner's draft for " + p, encoding="utf-8")
    invoke(tmp_path, runtime, "init-session", quick)
    for p in FILES:
        assert read(tmp_path / p) == "Owner's draft for " + p


@pytest.mark.parametrize("runtime", RUNTIMES)
@pytest.mark.parametrize("mode,marker", [("autonomous", "autonomous"), ("gated", "autonomous gate")])
def test_named_quick_mode_uses_selector_and_attests_exact_plan(tmp_path, runtime, mode, marker):
    opts = ["--quick", "--" + mode] if runtime == "sh" else ["-Quick", "-" + mode.title()]
    output = invoke(tmp_path, runtime, "init-session", *opts, "Draft Review")
    pointer = read(tmp_path / ".planning" / ".active_plan").strip()
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}-draft-review", pointer)
    assert f"PLAN_ID={pointer}" in output
    assert not (tmp_path / "task_plan.md").exists()
    selected = tmp_path / ".planning" / pointer
    assert FILES.issubset(p.name for p in selected.iterdir())
    assert read(selected / ".mode").strip() == marker
    plan = selected / "task_plan.md"
    assert read(plan).count("### Phase ") == 1
    assert read(selected / ".attestation").strip() == hashlib.sha256(plan.read_bytes()).hexdigest()
    args = ["--validate"] if runtime == "sh" else ["-Validate", "-PlanFile"]
    assert "Plan format valid" in invoke(tmp_path, runtime, "check-complete", *args, plan.as_posix())


@pytest.mark.parametrize("runtime", RUNTIMES)
def test_quick_and_analytics_do_not_silently_override_each_other(tmp_path, runtime):
    quick, template = ("--quick", "--template") if runtime == "sh" else ("-Quick", "-Template")
    for flags in ([quick, template, "analytics"], [template, "analytics", quick]):
        result = invoke(tmp_path, runtime, "init-session", *flags, "Conflict", success=False)
        assert "quick" in result.lower() and "analytics" in result.lower()
        assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("runtime", RUNTIMES)
def test_quick_help_and_checkpoint_for_long_plan(tmp_path, runtime):
    help_flag = "--help" if runtime == "sh" else "-Help"
    assert "quick" in invoke(tmp_path, runtime, "init-session", help_flag).lower()
    assert not list(tmp_path.iterdir())
    invoke(tmp_path, runtime, "init-session")
    assert read(tmp_path / "task_plan.md").count("### Phase ") == 5
    assert_checkpoint(read(tmp_path / "progress.md"))
    assert_checkpoint(read(SCRIPTS.parent / "templates" / "progress.md"))


@pytest.mark.parametrize("runtime", RUNTIMES)
def test_quick_mode_cannot_reattest_an_existing_root_plan(tmp_path, runtime):
    opts = ["--quick", "--gated"] if runtime == "sh" else ["-Quick", "-Gated"]
    (tmp_path / "task_plan.md").write_bytes(b"Unreviewed owner changes")
    (tmp_path / ".plan-attestation").write_bytes(b"0" * 64)
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    invoke(tmp_path, runtime, "init-session", *opts, success=False)
    assert before == {p.name: p.read_bytes() for p in tmp_path.iterdir()}


@pytest.mark.parametrize("runtime", RUNTIMES)
def test_quick_template_alias_in_isolated_directory(tmp_path, runtime):
    opts = (["--template", "quick", "--plan-dir"] if runtime == "sh" else
            ["-Template", "quick", "-PlanDir"])
    invoke(tmp_path, runtime, "init-session", *opts)
    pointer = read(tmp_path / ".planning" / ".active_plan").strip()
    selected = tmp_path / ".planning" / pointer
    assert "-untitled-" in pointer
    assert read(selected / "task_plan.md").count("### Phase ") == 1
    assert {p.name for p in selected.iterdir()} == FILES
