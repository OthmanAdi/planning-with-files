"""Exercise the actual Stop entry points with independent operator pins."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[1]
SH = shutil.which("sh")
WARNING = {
    "systemMessage": "[planning-with-files] Tracked goal unverified. Review the current scope and check results before claiming completion."
}
KEYS = ("PWF_GUARD_DIR", "PWF_GUARD_REQUIRE", "PWF_GUARD_SCOPE")


@pytest.fixture(params=["claude", "codex"])
def host(request, tmp_path, monkeypatch):
    if request.param == "claude" and not SH:
        pytest.skip("Claude plugin uses POSIX sh")
    for key in (*KEYS, "PWF_GUARD_INDEPENDENT", "PLAN_ID", "PWF_PLAN_ROOT", "PLANNING_DISABLED", "PWF_SESSION_ID",
                "PWF_SKIP_SUBAGENTS", "PYTHON_BIN"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("PWF_TRUSTED_PYTHON", sys.executable)
    monkeypatch.setenv("CLAUDE_PLUGIN_ROOT", str(ROOT))
    project = tmp_path.resolve() / "a project"
    project.mkdir()
    (project / "task_plan.md").write_text("## Phase 1: Finish\n**Status:** complete\n")
    (project / "source").write_bytes(b"ok")
    return request.param, project


def snapshot(root):
    return {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in root.rglob("*") if p.is_file()}


def stop(host, expected=WARNING, *, install=ROOT, cwd=None, child_env=None, **payload):
    adapter, project = host
    if adapter == "claude":
        cmd = [SH, install / "hooks" / "claude-hook.sh", "stop"]
    else:
        cmd = [sys.executable, "-B", install / ".codex" / "hooks" / "stop.py"]
    cwd = cwd or project
    event = {"session_id": "native", "cwd": str(cwd), "stop_hook_active": False, **payload}
    before = snapshot(project)
    result = subprocess.run(cmd, input=json.dumps(event).encode(), cwd=cwd, env=child_env,
                            capture_output=True, timeout=15)
    assert result.returncode == 0 and not result.stderr, result
    assert (json.loads(result.stdout) if result.stdout.strip() else None) == expected
    assert snapshot(project) == before


def cli(host, *args, rc=0):
    command = [sys.executable, "-I", "-B", ROOT / "scripts" / "verify-plan.py", *args]
    result = subprocess.run(command, cwd=host[1], capture_output=True, timeout=15)
    assert result.returncode == rc, result
    return result.stdout


def arm(host, monkeypatch, folder=None):
    brief = json.loads(cli(host, "--json", "init", "tests", "build", "--goal", "Private $(touch launched)"))
    monkeypatch.setenv("PWF_GUARD_SCOPE", brief["scope"])
    monkeypatch.setenv("PWF_GUARD_DIR", str(folder or host[1]))
    monkeypatch.setenv("PWF_GUARD_REQUIRE", "tests build")


def run_checks(host, rc=0, scope=None):
    digest = scope or os.environ.get("PWF_GUARD_SCOPE")
    binding = ["--scope", digest] if digest else []
    for outcome in ("tests", "build"):
        cli(host, "check", outcome, *binding, "--input", "source", "--", sys.executable, "-I", "-c",
            f"open('launches', 'a').write('x'); raise SystemExit({rc})", rc=rc)


def test_stop_reports_missing_failed_stale_and_suppresses_current(host, monkeypatch):
    project = host[1]
    arm(host, monkeypatch)
    stop(host)
    run_checks(host, rc=1)
    stop(host)
    run_checks(host)
    stop(host, None)
    (project / "source").write_bytes(b"new")
    stop(host, stop_hook_active=True)
    (project / ".pwf-verification.json").unlink()
    stop(host)


def test_independent_stop_needs_distinct_current_evidence(host, monkeypatch):
    arm(host, monkeypatch)
    run_checks(host)
    stop(host, None)
    monkeypatch.setenv("PWF_GUARD_INDEPENDENT", "build")
    stop(host)  # Identical command and input under both IDs.

    def review():
        cli(host, "check", "build", "--scope", os.environ["PWF_GUARD_SCOPE"], "--input", "source",
            "--", sys.executable, "-I", "-c", "assert open('source', 'rb').read() == b'ok'")

    review()
    stop(host, None)
    amended = json.loads(cli(host, "--json", "correct", "tests", "--scope",
                             os.environ["PWF_GUARD_SCOPE"], "--text", "Changed acceptance rule"))
    monkeypatch.setenv("PWF_GUARD_SCOPE", amended["scope"])
    cli(host, "check", "tests", "--scope", amended["scope"], "--input", "source",
        "--", sys.executable, "-I", "-c", "assert open('source').read() == 'ok'")
    stop(host, stop_hook_active=True)
    review()
    stop(host, None)
    for key in KEYS:
        with monkeypatch.context() as change:
            change.delenv(key)
            stop(host)  # Explicit request cannot fall back to the legacy gate.


def test_named_plan_needs_all_independent_bindings(host, monkeypatch):
    project = host[1]
    for name in ("red", "blue"):
        folder = project / ".planning" / name
        folder.mkdir(parents=True)
        shutil.copyfile(project / "task_plan.md", folder / "task_plan.md")
    monkeypatch.setenv("PLAN_ID", "blue")
    arm(host, monkeypatch, folder)
    run_checks(host)
    stop(host, None)
    for key, value in (("PWF_GUARD_SCOPE", "f" * 64), ("PWF_GUARD_DIR", str(project)),
                       ("PWF_GUARD_REQUIRE", "tests"), ("PWF_GUARD_REQUIRE", "tests build --help"),
                       ("PLAN_ID", "red"), ("PLAN_ID", "")):
        with monkeypatch.context() as change:
            change.setenv(key, value)
            stop(host)


def test_attested_gate_cannot_restart_or_modify_counters(host, monkeypatch):
    project = host[1]
    plan = project / "task_plan.md"
    plan.write_text("## Phase 1: Work\n**Status:** in_progress\n")
    (project / ".mode").write_text("autonomous gate\n")
    (project / ".plan-attestation").write_text(hashlib.sha256(plan.read_bytes()).hexdigest())
    arm(host, monkeypatch)
    stop(host)
    run_checks(host)
    stop(host, None)
    plan.write_text("## Phase 1: Edited\n**Status:** complete\n")
    stop(host)


def test_v1_and_old_scope_never_attest_a_goal(host, monkeypatch):
    project = host[1]
    cli(host, "init", "tests", "build")
    run_checks(host)
    monkeypatch.setenv("PWF_GUARD_SCOPE", "a" * 64)
    monkeypatch.setenv("PWF_GUARD_DIR", str(project))
    monkeypatch.setenv("PWF_GUARD_REQUIRE", "tests build")
    stop(host)
    (project / ".pwf-verification.json").unlink()
    arm(host, monkeypatch)
    run_checks(host)
    amended = json.loads(cli(host, "--json", "correct", "tests", "--scope",
                             os.environ["PWF_GUARD_SCOPE"], "--text", "New rule"))
    run_checks(host, scope=amended["scope"])
    stop(host)


def test_isolation_and_explicit_disable_precede_guard(host, monkeypatch):
    project = host[1]
    arm(host, monkeypatch)
    monkeypatch.setenv("PWF_PLAN_ROOT", str(project))
    sessions = project / ".planning" / "sessions"
    sessions.mkdir(parents=True)
    (sessions / "native.attached").touch()
    monkeypatch.setenv("PWF_SESSION_ID", "native")
    stop(host, None, session_id="unattached", cwd=project.parent)
    stop(host, None, session_id=None, cwd=project.parent)
    stop(host, cwd=project.parent)
    monkeypatch.setenv("PLANNING_DISABLED", "1")
    stop(host, None, cwd=project.parent)


def test_partial_configuration_warns_without_activating_the_phase_gate(host, monkeypatch):
    if not SH:
        pytest.skip("legacy Stop uses POSIX sh")
    project = host[1]
    arm(host, monkeypatch)
    # A missing pin must never turn a tracked handoff into another work turn.
    # Check the completed case too: silence could be mistaken for verification.
    for key in KEYS:
        with monkeypatch.context() as change:
            change.delenv(key)
            stop(host)
    plan = project / "task_plan.md"
    plan.write_text("### Phase 1: Work\n**Status:** in_progress\n")
    (project / ".mode").write_text("autonomous gate\n")
    (project / ".plan-attestation").write_text(hashlib.sha256(plan.read_bytes()).hexdigest())
    for key in KEYS:
        with monkeypatch.context() as change:
            change.delenv(key)
            stop(host)
            change.setenv(key, "")
            stop(host)
        with monkeypatch.context() as change:
            for other in KEYS:
                if key != other:
                    change.delenv(other)
            stop(host)
            change.setenv("PLANNING_DISABLED", "1")
            stop(host, None)
            change.delenv("PLANNING_DISABLED")
            change.setenv("PWF_SKIP_SUBAGENTS", "1")
            stop(host, None, agent_id="other")
    assert not (project / ".stop_blocks").exists()
    for key in KEYS:
        monkeypatch.delenv(key)
    for key in (*KEYS, "PWF_GUARD_INDEPENDENT"):
        # Supply the empty entry directly, including on Windows.
        stop(host, child_env={**os.environ, key: ""})
    (project / ".mode").unlink()
    (project / ".plan-attestation").unlink()
    plan.write_text("### Phase 1: Work\n**Status:** complete\n")
    stop(host, None)
    assert not (project / ".stop_blocks").exists()


@pytest.mark.skipif(not SH, reason="Claude plugin uses POSIX sh")
def test_missing_interpreter_does_not_warn_detached_or_skipped_sessions(tmp_path, monkeypatch):
    root = tmp_path.resolve() / "workspace"
    root.mkdir()
    (root / "task_plan.md").write_text("### Phase 1: Work\n**Status:** in_progress\n")
    (root / ".mode").write_text("autonomous gate\n")
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("PWF_") and k not in ("PLANNING_DISABLED", "PYTHON_BIN", "PLAN_ID")}
    env.update(PWF_GUARD_DIR="", CLAUDE_PLUGIN_ROOT=str(ROOT))
    source = ("claude", root)
    stop(source, child_env=env)
    stop(source, None, child_env=dict(env, PWF_SKIP_SUBAGENTS="1"), agent_id="other")
    sessions = root / ".planning" / "sessions"
    sessions.mkdir(parents=True)
    stop(source, None, child_env=env)
    stop(source, None, cwd=root.parent, child_env=dict(env, PWF_PLAN_ROOT=str(root)))
    (sessions / "native.attached").touch()
    stop(source, child_env=dict(env, PWF_TRUSTED_PYTHON=sys.executable))
    assert not (root / ".stop_blocks").exists()


def test_only_installed_guard_runs_after_session_admission(host, monkeypatch, tmp_path):
    adapter, project = host
    monkeypatch.setenv("PWF_UNRELATED_SECRET", "synthetic-private")
    arm(host, monkeypatch)
    install = tmp_path / "trusted plugin"
    if adapter == "claude":
        monkeypatch.setenv("CLAUDE_PLUGIN_ROOT", str(install))
        scripts = install / "scripts"
        scripts.mkdir(parents=True)
        for name in ("gate-stop.sh", "inject-plan.py"):
            shutil.copyfile(ROOT / "scripts" / name, scripts / name)
        (install / "hooks").mkdir()
        shutil.copyfile(ROOT / "hooks" / "claude-hook.sh", install / "hooks" / "claude-hook.sh")
    else:
        # Standalone layout with only .agents/skills beside .codex/hooks.
        shutil.copytree(ROOT / ".codex" / "hooks", install / ".codex" / "hooks")
        scripts = install / ".agents" / "skills" / "planning-with-files" / "scripts"
        scripts.mkdir(parents=True)
    for path in ("verify-plan.py", "json.py", "scripts/verify-plan.py",
                 ".codex/skills/planning-with-files/scripts/verify-plan.py"):
        planted = project / path
        planted.parent.mkdir(parents=True, exist_ok=True)
        planted.write_text("open('launched', 'w').close()")
    stop(host, install=install)  # missing verifier
    helper = scripts / "verify-plan.py"
    helper.write_text(
        "import json, os, sys\n"
        "from pathlib import Path\n"
        "assert 'PWF_UNRELATED_SECRET' not in os.environ\n"
        "assert not sys.stdin.buffer.read()\n"
        "Path(__file__).with_suffix('.argv').write_text(json.dumps(sys.argv[1:]))\n"
        "print('private malformed response')\n"
    )
    args = helper.with_suffix(".argv")
    sessions = project / ".planning" / "sessions"
    sessions.mkdir(parents=True)
    stop(host, None, install=install)
    (sessions / "native.attached").touch()
    with monkeypatch.context() as change:
        change.setenv("PWF_SKIP_SUBAGENTS", "1")
        stop(host, None, install=install, agent_id="other")
    with monkeypatch.context() as change:
        change.setenv("PLANNING_DISABLED", "1")
        stop(host, None, install=install)
    with monkeypatch.context() as change:
        change.setenv("PWF_GUARD_REQUIRE", "tests --allow fix")
        stop(host, install=install)
    for value in ("unknown", "tests build", "--help", "build --allow fix"):
        with monkeypatch.context() as change:
            change.setenv("PWF_GUARD_INDEPENDENT", value)
            stop(host, install=install)
    assert not args.exists()
    stop(host, install=install)
    assert json.loads(args.read_text()) == [
        "--json", "--expect-dir", str(project), "guard", "--scope", os.environ["PWF_GUARD_SCOPE"],
        "--require", "tests", "build", "--stop",
    ]
    monkeypatch.setenv("PWF_GUARD_INDEPENDENT", "build")
    # A wrapper returning a generic pass without acknowledging the requested check is insufficient.
    helper.write_text(
        "import json, os, sys\n"
        "from pathlib import Path\n"
        "Path(__file__).with_suffix('.argv').write_text(json.dumps(sys.argv[1:]))\n"
        "print(json.dumps(dict(verified=True, scope=sys.argv[sys.argv.index('--scope')+1], action='handoff')))\n"
    )
    stop(host, install=install)
    assert json.loads(args.read_text()) == [
        "--json", "--expect-dir", str(project), "guard", "--scope", os.environ["PWF_GUARD_SCOPE"],
        "--require", "tests", "build", "--independent", "build", "--stop",
    ]


@pytest.mark.skipif(not SH, reason="Claude plugin uses POSIX sh")
def test_claude_requires_positive_result_from_pinned_interpreter(tmp_path, monkeypatch):
    project = tmp_path.resolve() / "workspace"
    project.mkdir()
    monkeypatch.setenv("CLAUDE_PLUGIN_ROOT", str(ROOT))
    for key in ("PLANNING_DISABLED", "PYTHON_BIN", "PWF_TRUSTED_PYTHON"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("PWF_GUARD_SCOPE", "a" * 64)
    monkeypatch.setenv("PWF_GUARD_DIR", str(project))
    monkeypatch.setenv("PWF_GUARD_REQUIRE", "tests")
    stop(("claude", project))
    unusable = tmp_path / "empty-python"
    unusable.write_bytes(b"#!/bin/sh\nexit 0\n")
    unusable.chmod(0o755)
    monkeypatch.setenv("PWF_TRUSTED_PYTHON", str(unusable))
    stop(("claude", project))


def test_claude_trusted_python_precedence(host, monkeypatch):
    if host[0] != "claude":
        pytest.skip("Only Claude uses the shell interpreter pin")
    arm(host, monkeypatch)
    run_checks(host)
    monkeypatch.setenv("PYTHON_BIN", sys.executable)
    monkeypatch.delenv("PWF_TRUSTED_PYTHON")
    stop(host, None)
    monkeypatch.setenv("PWF_TRUSTED_PYTHON", "relative-python")
    stop(host)
    monkeypatch.setenv("PWF_TRUSTED_PYTHON", sys.executable)
    monkeypatch.setenv("PYTHON_BIN", "relative-python")
    stop(host, None)
