"""Named plan creation can target an explicit project from a child repo (#419)."""

import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


@pytest.fixture
def base(tmp_path):
    # macOS temp paths may start under the /var symlink.
    return tmp_path.resolve()


@pytest.fixture(params=["sh", "pwsh", "powershell"])
def launcher(request):
    executable = shutil.which(request.param)
    if not executable:
        pytest.skip(f"{request.param} unavailable")
    shell = request.param == "sh"
    command = [executable] if shell else [executable, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File"]
    extension = "sh" if shell else "ps1"

    def run(cwd, *args, script="init-session", **pins):
        env = dict(os.environ, PWF_TRUSTED_PYTHON=Path(sys.executable).as_posix())
        env.pop("PWF_SKILL_DIR", None)
        env.pop("PWF_PLAN_ROOT", None)
        env.pop("PLAN_ID", None)
        env.update(pins)
        return subprocess.run(
            [*command, str(SCRIPTS / f"{script}.{extension}"), *args], cwd=cwd,
            env=env, text=True, encoding="utf-8-sig", errors="replace",
            capture_output=True, timeout=30,
        )

    return run, ("--plan-root" if shell else "-PlanRoot"), ("--gated" if shell else "-Gated")


def test_gated_plan_resolves_from_child_with_explicit_root(base, launcher):
    run, option, gated = launcher
    workspace = base / "workspace [shared]"
    child = workspace / "child"
    child.mkdir(parents=True)
    other = base / "other"
    other.mkdir()
    extra_env = {}
    if os.name != "nt":
        # The Unix attester runs dirname. A relative PATH entry must not
        # change meaning when an initializer publishes in another project.
        tools = workspace / "tools"
        tools.mkdir()
        shim = tools / "dirname"
        shim.write_text('#!/bin/sh\n: > "$PWF_TEST_LOG"\nexit 1\n', encoding="ascii")
        shim.chmod(0o700)
        extra_env.update(PATH="tools:" + os.environ["PATH"], PWF_TEST_LOG=str(base / "invoked"))
    result = run(child, gated, option, str(workspace), "Root Selection",
                 PWF_PLAN_ROOT=str(other), PLAN_ID="stale", **extra_env)
    assert not (base / "invoked").exists()
    assert result.returncode == 0, result.stdout + result.stderr
    assert "attested, gate counter reset" in result.stdout
    planning = workspace / ".planning"
    plan_id = (planning / ".active_plan").read_text(encoding="utf-8-sig").strip()
    assert f"PLAN_ID={plan_id}" in result.stdout and plan_id.endswith("-root-selection")
    plan = planning / plan_id
    assert (plan / "findings.md").is_file() and (plan / "progress.md").is_file()
    assert (plan / ".mode").read_text(encoding="ascii").strip() == "autonomous gate"
    digest = hashlib.sha256((plan / "task_plan.md").read_bytes()).hexdigest()
    assert (plan / ".attestation").read_text(encoding="ascii").strip() == digest
    resolved = run(child, script="resolve-plan-dir", PWF_PLAN_ROOT=str(workspace), PLAN_ID=plan_id)
    assert resolved.returncode == 0, resolved.stderr
    assert Path(resolved.stdout.strip()) == plan
    assert not list(child.iterdir()) and not list(other.iterdir())


def test_selected_root_supplies_mode_and_preserves_previous_plan(base, launcher):
    run, option, _ = launcher
    child = base / "child"
    child.mkdir()
    (base / ".mode").write_text("autonomous gate\n", encoding="ascii")
    planning = base / ".planning"
    prior = planning / "existing"
    prior.mkdir(parents=True)
    (prior / "task_plan.md").write_bytes(b"keep")
    pointer = planning / ".active_plan"
    pointer.write_bytes(b"existing\n")
    result = run(child, option, str(base), "New plan")
    assert result.returncode == 0, result.stderr
    selected = planning / pointer.read_text(encoding="utf-8-sig").strip()
    assert selected.name.endswith("-new-plan")
    assert (selected / ".mode").read_text(encoding="ascii").strip() == "autonomous gate"
    assert (selected / ".attestation").is_file()
    assert (prior / "task_plan.md").read_bytes() == b"keep"
    assert not list(child.iterdir())


def test_generated_plan_id_and_help(base, launcher):
    run, option, _ = launcher
    child = base / "child"
    child.mkdir()
    shell = option == "--plan-root"
    help_text = run(child, "--help" if shell else "-Help")
    assert help_text.returncode == 0 and option in help_text.stdout
    assert not list(child.iterdir())
    # PowerShell accepted -Plan as a shorthand for -PlanDir before #419.
    result = run(child, option, str(base), "--plan-dir" if shell else "-Plan")
    assert result.returncode == 0, result.stderr
    planning = base / ".planning"
    plan_id = (planning / ".active_plan").read_text(encoding="utf-8-sig").strip()
    assert "-untitled-" in plan_id and (planning / plan_id / "task_plan.md").is_file()
    assert not list(child.iterdir())


def test_bad_root_never_falls_back_to_cwd(base, launcher):
    run, option, _ = launcher
    child = base / "child"
    child.mkdir()
    plain_file = base / "file"
    plain_file.write_bytes(b"keep")
    for args in [
        ("Test", option), (option, ".", "Test"), (option, str(plain_file), "Test"),
        (option, str(base / "missing"), "Test"), (option, str(base)),
    ]:
        result = run(child, *args, PWF_PLAN_ROOT=str(base))
        assert result.returncode != 0, (args, result.stdout, result.stderr)
        assert not list(child.iterdir())
        assert set(base.iterdir()) == {plain_file, child}


@pytest.mark.parametrize("redirect", ["ancestor", "planning", "pointer"])
def test_refuse_redirect_before_creating_plan(base, launcher, redirect):
    run, option, _ = launcher
    child = base / "child"
    child.mkdir()
    outside = base / "outside"
    outside.mkdir()
    workspace = base / "workspace"
    if redirect == "ancestor":
        (outside / "nested").mkdir()
        link = workspace
        workspace = link / "nested"
    else:
        workspace.mkdir()
        link = workspace / ".planning"
        if redirect == "pointer":
            link.mkdir()
            link = link / ".active_plan"
    if os.name == "nt":
        subprocess.run(["cmd", "/d", "/c", "mklink", "/J", str(link), str(outside)],
                       check=True, capture_output=True)
    elif redirect == "pointer":
        (outside / "sentinel").write_bytes(b"keep")
        link.symlink_to(outside / "sentinel")
    else:
        link.symlink_to(outside, target_is_directory=True)
    result = run(child, option, str(workspace), "Test")
    assert result.returncode != 0, result.stdout
    assert not list(child.iterdir())
    assert link.exists()
    if redirect == "pointer" and os.name != "nt":
        assert (outside / "sentinel").read_bytes() == b"keep"
    assert not list(base.rglob("task_plan.md"))
