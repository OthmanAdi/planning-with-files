"""Install examples must work from a consumer project with no PWF checkout."""

import os
from pathlib import Path
import re
import shutil
import subprocess

import pytest


ROOT = Path(__file__).resolve().parents[1]


def document(name):
    return (ROOT / "docs" / f"{name}.md").read_text(encoding="utf-8")


@pytest.fixture
def consumer(tmp_path):
    if not shutil.which("sh"):
        pytest.skip("requires a POSIX sh")
    project = tmp_path / "consumer project"
    home = tmp_path / "new home"
    project.mkdir()
    home.mkdir()
    env = os.environ.copy()
    for key in ("PLAN_ID", "PWF_PLAN_ROOT", "PWF_SKILL_DIR", "PLANNING_DISABLED"):
        env.pop(key, None)
    env["HOME"] = home.as_posix()
    return project, home, env


def run_example(consumer, guide, *commands):
    project, _, env = consumer
    # Execute only known commands, never arbitrary Markdown from the guide.
    for command in commands:
        assert command in document(guide)
    return subprocess.run(
        ["sh", "-ec", "\n".join(commands)], cwd=project, env=env, input="", text=True,
        capture_output=True, check=True, timeout=60,
    ).stdout


@pytest.mark.parametrize("global_install", [False, True])
def test_continue_copy_into_existing_config(consumer, global_install):
    project, home, env = consumer
    env["PWF_SOURCE"] = (ROOT / ".continue").as_posix()
    config = (home if global_install else project) / ".continue"
    config.mkdir()
    (config / "config.yaml").write_text("keep me", encoding="utf-8")
    destination = "$HOME/.continue" if global_install else "$PWD/.continue"
    commands = f'''mkdir -p "{destination}/skills" "{destination}/prompts"
cp -R "$PWF_SOURCE/skills/planning-with-files" "{destination}/skills/"
cp "$PWF_SOURCE/prompts/planning-with-files.prompt" "{destination}/prompts/"
PWF_SKILL_DIR="{destination}/skills/planning-with-files"'''
    if global_install:
        decoy = project / ".continue/skills/planning-with-files/scripts"
        decoy.mkdir(parents=True)
        (decoy / "init-session.sh").write_text("exit 83\n", encoding="utf-8")
    run_example(consumer, "continue", commands, 'sh "$PWF_SKILL_DIR/scripts/init-session.sh" "Task name"')
    assert (config / "config.yaml").read_text(encoding="utf-8") == "keep me"
    assert not (config / ".continue").exists()
    assert (config / "prompts/planning-with-files.prompt").is_file()
    skill = config / "skills/planning-with-files"
    assert (skill / "scripts/verify-plan.py").is_file()
    assert (skill / "verification.md").is_file()
    assert len(list(project.glob(".planning/*/task_plan.md"))) == 1
    assert not (skill / ".planning").exists()


def test_continue_prompt_uses_one_trusted_install_for_all_helpers():
    prompt = (ROOT / ".continue/prompts/planning-with-files.prompt").read_text(encoding="utf-8")
    assert "~/.continue/skills/planning-with-files" in prompt
    assert "trusted" in prompt and "Never fall back to a project copy" in prompt
    assert ".continue/skills/planning-with-files/scripts/" not in prompt
    for helper in ("resolve-plan-dir", "init-session", "check-complete"):
        assert f'"$PWF_SKILL_DIR/scripts/{helper}.sh"' in prompt
        assert f'"$env:PWF_SKILL_DIR/scripts/{helper}.ps1"' in prompt
    assert '"$PWF_SKILL_DIR/scripts/verify-plan.py"' in prompt
    assert '"$env:PWF_SKILL_DIR/scripts/verify-plan.py"' in prompt


def test_doctor_checks_project_from_standalone_install(consumer):
    project, home, _ = consumer
    shutil.copytree(ROOT / "skills/planning-with-files", home / ".claude/skills/planning-with-files")
    (project / "task_plan.md").write_text("### Phase 1\n**Status:** pending\n", encoding="utf-8")
    command = 'sh "$HOME/.claude/skills/planning-with-files/scripts/plan-doctor.sh"'
    assert "PASS  resolver: legacy root plan" in run_example(consumer, "installation", command)
    assert "/planning-with-files:plan-doctor" in document("installation")


@pytest.mark.parametrize("guide", ["quickstart", "languages"])
def test_claude_plugin_plan_command_is_qualified(guide):
    text = document(guide)
    assert "`/planning-with-files:plan`" in text
    assert "`/plan`" not in text
    assert not re.search(r"^\s*\./scripts/", text, re.MULTILINE)


def test_openclaw_uses_owner_scoped_clawhub_install_and_skill_lookup():
    text = document("openclaw")
    assert "openclaw skills install @othmanadi/planning-with-files" in text
    assert "openclaw skills info planning-with-files" in text
    assert not re.search(r"^claw install\b", text, re.MULTILINE)


def test_installation_matrix_matches_native_plugin_guides():
    matrix = document("installation")
    assert "`plugins` on v2" in matrix and "`plugin` on v1" in matrix
    for event in ("`session/event`", "`compaction/end`"):
        assert event in matrix and event in document("deepseek-harness")
    opencode = document("opencode")
    assert opencode.index("mkdir -p ~/.config/opencode/commands") < opencode.index(
        "-o ~/.config/opencode/commands/pwf.md"
    )
