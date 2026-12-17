"""Execute the standalone manifest, including both user and checkout anchors."""
from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[1]
BUILD = [sys.executable, "-IB", str(ROOT / "scripts/build-codex-hooks.py")]
STANDALONE = json.loads((ROOT / ".codex/hooks.json").read_text(encoding="utf-8"))


def test_standalone_manifest_matches_builder_and_only_calls_installed_helpers():
    env = dict(os.environ, SYSTEMROOT=r"C:\Windows")
    built = subprocess.check_output(BUILD, encoding="utf-8", env=env)
    assert json.loads(built) == STANDALONE
    for event, groups in STANDALONE["hooks"].items():
        hook = groups[0]["hooks"][0]
        assert '"$HOME/.codex/hooks/' in hook["command"], event
        assert " .codex/hooks/" not in hook["command"], event
        launcher, encoded = hook["commandWindows"].split(" -EncodedCommand ")
        assert launcher.lower().startswith("c:\\windows\\system32\\"), event
        decoded = base64.b64decode(encoded).decode("utf-16-le")
        assert "$r=$env:USERPROFILE" in decoded, event
        assert r"Join-Path $r '.codex\hooks\pwf-hook.cmd'" in decoded, event
        assert "python3" not in decoded


def test_builder_never_overwrites_an_existing_manifest(tmp_path):
    dest = tmp_path / "hooks.json"
    dest.write_bytes(b"existing")
    result = subprocess.run([*BUILD, "--output", str(dest)], capture_output=True)
    assert result.returncode != 0
    assert dest.read_bytes() == b"existing"


def install(root):
    shutil.copytree(ROOT / ".codex/hooks", root / ".codex/hooks")
    scripts = Path(".agents/skills/planning-with-files/scripts")
    (root / scripts).mkdir(parents=True)
    for name in ("resolve-plan-dir.sh", "check-complete.sh"):
        shutil.copyfile(ROOT / scripts / name, root / scripts / name)


def hook_env(home, cwd):
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("PWF_") and k not in ("PLANNING_DISABLED", "PLAN_ID", "PYTHON_BIN")}
    env.update(HOME=str(home), USERPROFILE=str(home), PYTHONPATH=str(cwd),
               XDG_CACHE_HOME=str(home / ".cache"))
    return env


def shadow_hooks(cwd):
    hooks = cwd / ".codex/hooks"
    hooks.mkdir(parents=True)
    marker = 'from pathlib import Path\nPath("wrong-helper").touch()\n'
    for path in (ROOT / ".codex/hooks").glob("*.py"):
        (hooks / path.name).write_text(marker, encoding="utf-8")
    (hooks / "pwf-hook.cmd").write_bytes(b"@echo shadow > wrong-helper\r\n")
    (cwd / "sitecustomize.py").write_text(marker, encoding="utf-8")


def run_hook(event, manifest, home, cwd, windows):
    hook = manifest["hooks"][event][0]["hooks"][0]
    env = hook_env(home, cwd)
    if windows:
        command = hook["commandWindows"]
    else:
        shell = shutil.which("sh")
        if os.name == "nt":
            sys.path.insert(0, str(ROOT / ".codex/hooks"))
            try:
                import codex_hook_adapter as adapter

                shell, _ = adapter._windows_git_bash()
            finally:
                sys.path.pop(0)
        if not shell:
            pytest.skip("POSIX shell unavailable")
        # Git Bash often has only a Windows Store python3 alias.
        prefix = 'python3() { "$TEST_PYTHON" "$@"; }; ' if os.name == "nt" else ""
        env["TEST_PYTHON"] = sys.executable
        command = [shell, "-c", prefix + hook["command"]]
    payload = {"cwd": str(cwd), "hook_event_name": event, "tool_name": "apply_patch"}
    result = subprocess.run(command, shell=windows, env=env, cwd=cwd,
                            input=json.dumps(payload), text=True, encoding="utf-8",
                            capture_output=True, timeout=30)
    assert not (cwd / "wrong-helper").exists(), event
    assert result.returncode == 0, (event, result.stderr)
    return result.stdout


@pytest.mark.parametrize("project", [False, True], ids=["user", "project"])
@pytest.mark.parametrize("windows", [False, True] if os.name == "nt" else [False])
def test_hooks_ignore_cwd_and_nested_checkout_helpers(tmp_path, project, windows):
    home = tmp_path / "test home"
    repo = tmp_path / "owner's repo & files"
    install(repo if project else home)
    cwd = repo / "subdir" / "nested"
    cwd.mkdir(parents=True)
    (cwd / ".git/objects").mkdir(parents=True)
    (cwd / ".git/refs").mkdir()
    (cwd / ".git/HEAD").write_text("ref: refs/heads/main\n", encoding="ascii")
    shadow_hooks(cwd)
    if project:
        shadow_hooks(home)
        manifest = json.loads(subprocess.check_output([*BUILD, "--project", str(repo)], cwd=cwd))
    else:
        manifest = STANDALONE
    (cwd / "task_plan.md").write_text(
        "# Nested work\n### Phase 1: Nested work\n- **Status:** in_progress\n", encoding="utf-8")

    expected = {
        "SessionStart": "Nested work", "UserPromptSubmit": "Nested work",
        "PreToolUse": "Nested work", "PermissionRequest": "Active plan",
        "PostToolUse": "progress.md", "PreCompact": "PreCompact", "Stop": "Task in progress",
    }
    for event, fragment in expected.items():
        output = run_hook(event, manifest, home, cwd, windows)
        assert output, event
        assert fragment in str(json.loads(output)), (event, output)


def test_missing_personal_install_never_falls_back_to_cwd(tmp_path):
    cwd = tmp_path / "unrelated"
    shadow_hooks(cwd)
    home = tmp_path / "empty home"
    home.mkdir()
    for windows in ([False, True] if os.name == "nt" else [False]):
        assert not run_hook("SessionStart", STANDALONE, home, cwd, windows)


@pytest.mark.skipif(os.name != "nt", reason="requires Windows PowerShell")
def test_powershell_launch_with_reduced_path_and_explicit_python(tmp_path):
    home, cwd = tmp_path / "home with spaces", tmp_path / "work"
    install(home)
    shadow_hooks(cwd)
    helper = home / ".codex/hooks/permission_request.py"
    helper.write_text('print("trusted")\n', encoding="utf-8")
    env = hook_env(home, cwd)
    env.update(PYTHON_BIN=sys.executable, PATH=os.environ["SystemRoot"] + r"\System32")
    command = STANDALONE["hooks"]["PermissionRequest"][0]["hooks"][0]["commandWindows"]
    result = subprocess.run(
        [command.split()[0], "-NoProfile", "-NonInteractive", "-Command", command],
        cwd=cwd, env=env, input="{}", text=True, capture_output=True, timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "trusted", result.stderr
    assert not (cwd / "wrong-helper").exists()
