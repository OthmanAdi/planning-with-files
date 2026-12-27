"""Verify the automatic injector's installed-helper boundaries on synthetic tasks."""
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
UNAVAILABLE = b"Ledger summary unavailable."
SUMMARY = (b"=== RUN LEDGER ===\nentries: 2\nphases: 0/1 complete\n"
           b"in_progress: 1\nagent 1: phase_complete\n==================\n")


@pytest.fixture
def install(tmp_path, monkeypatch):
    tmp_path = tmp_path.resolve()
    host = tmp_path / "installed helpers"
    host.mkdir()
    for script in ("inject-plan.py", "inject-plan.sh", "verify-plan.py", "ledger-summary.sh"):
        shutil.copyfile(SCRIPTS / script, host / script)
    work = tmp_path / "Müller 项目"
    work.mkdir()
    monkeypatch.chdir(work)
    for key in list(os.environ):
        if key.startswith(("PLAN_", "PLANNING_", "PWF_")):
            monkeypatch.delenv(key)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setenv("PWF_TRUSTED_PYTHON", sys.executable)
    plan = b"### Phase 1: Work\n- **Status:** in_progress\n"
    (work / "task_plan.md").write_bytes(plan)
    (work / ".plan-attestation").write_text(hashlib.sha256(plan).hexdigest())
    (work / ".mode").write_text("autonomous gate\n")
    (work / "progress.md").write_text("private progress")
    (work / "ledger-private.jsonl").write_bytes(
        b'{"tick":1,"event":"progress"}\n{"tick":2,"event":"phase_complete","summary":"private"}\n'
    )
    return host, work


def _inject(host, route):
    if route == "shell":
        if not SH:
            pytest.skip("POSIX shell required")
        command = [SH, (host / "inject-plan.sh").as_posix()]
    else:
        command = [sys.executable, "-I", "-B", str(host / "inject-plan.py")]
    return subprocess.check_output(
        [*command, "--context=userprompt"],
        timeout=30,
    )


@pytest.mark.skipif(not SH, reason="POSIX shell required")
@pytest.mark.parametrize("route", ["python", "shell"])
def test_ledger_keeps_only_the_summary_and_no_ambient_configuration(install, route, monkeypatch):
    host, _ = install
    script = host / "ledger-summary.sh"
    # Even though the host needs secrets and a selector, the helper needs neither.
    monkeypatch.setenv("PWF_TEST_CREDENTIAL", "not-a-real-credential")
    monkeypatch.setenv("PWF_PLAN_ROOT", str(Path.cwd().resolve()))
    monkeypatch.setenv("BASH_ENV", "unused")
    script.write_bytes(b'test -z "$PWF_TEST_CREDENTIAL$PWF_PLAN_ROOT$BASH_ENV" || exit 7\n'
                       + script.read_bytes())
    output = _inject(host, route)
    assert SUMMARY in output, output
    assert b"private" not in output


@pytest.mark.skipif(not SH, reason="POSIX shell required")
@pytest.mark.parametrize("route", ["python", "shell"])
@pytest.mark.parametrize("body", [
    b"printf 'private export\\n'\n",
    b"printf '=== RUN LEDGER ===\\nentries: 2\\nphases: 0/1 complete\\nin_progress: 1\\n"
    b"agent 1: private\\n==================\\n'\n",
    b"printf '%40000s' private\n",
])
def test_ledger_refuses_unexpected_or_oversized_output(install, route, body):
    host, _ = install
    (host / "ledger-summary.sh").write_bytes(body)
    output = _inject(host, route)
    assert UNAVAILABLE in output and b"private" not in output
    assert b"Phase 1: Work" in output


@pytest.mark.parametrize("route", ["python", "shell"])
def test_ledger_refuses_a_multiply_linked_installed_helper(install, route):
    host, work = install
    os.link(host / "ledger-summary.sh", work / "alias")
    output = _inject(host, route)
    assert UNAVAILABLE in output and b"private" not in output


@pytest.mark.skipif(not SH, reason="POSIX shell required")
def test_standalone_summary_uses_system_utilities(install):
    host, work = install
    result = subprocess.run(
        [SH, "-c", 'PATH=/nonexistent; export PATH; . "$0"',
         (host / "ledger-summary.sh").as_posix(), work.as_posix()],
        cwd=work, capture_output=True, timeout=15,
    )
    assert result.returncode == 0 and not result.stderr
    assert result.stdout == SUMMARY


@pytest.mark.skipif(not SH, reason="POSIX shell required")
@pytest.mark.parametrize("route", ["python", "shell"])
@pytest.mark.parametrize("kind", ["file", "directory", "helper"])
def test_linked_installation_never_uses_an_invocation_neighbor(install, route, kind):
    host, work = install
    invocation = work / "linked helpers"
    try:
        if kind == "file":
            invocation.mkdir()
            name = "inject-plan.py" if route == "python" else "inject-plan.sh"
            (invocation / name).symlink_to(os.path.relpath(host / name, invocation))
            (invocation / "ledger-summary.sh").write_bytes(b"echo wrong-install\n")
        elif kind == "directory":
            invocation.symlink_to(host, target_is_directory=True)
        else:
            invocation = host
            (host / "ledger-summary.sh").rename(work / "other-helper")
            (host / "ledger-summary.sh").symlink_to(work / "other-helper")
    except (NotImplementedError, OSError):
        pytest.skip("links unavailable")
    output = _inject(invocation, route)
    assert b"private" not in output and b"wrong-install" not in output
    if kind == "helper":
        assert UNAVAILABLE in output
    elif kind == "file" and route == "shell":
        # Older BSD systems may have neither realpath nor readlink -f.
        assert SUMMARY in output or UNAVAILABLE in output
    else:
        assert SUMMARY in output


def test_goal_context_uses_only_the_verified_source_snapshot(install, monkeypatch):
    host, work = install
    verifier = host / "verify-plan.py"
    subprocess.run([sys.executable, "-I", "-B", str(verifier), "init", "test",
                    "--goal", "Read the correct goal"], check=True, timeout=15)
    injector = runpy.run_path(str(host / "inject-plan.py"))
    digest = hashlib.sha256((work / "task_plan.md").read_bytes()).hexdigest()
    # No path-based re-open, current-directory import, or bytecode fallback.
    def reject(*args, **kwargs):
        pytest.fail("the goal reader must not reopen an executable by name")

    monkeypatch.setattr(runpy, "run_path", reject)
    assert b"Read the correct goal" in injector["goal_context"](str(work), digest)
    assert not (host / "__pycache__").exists()
    os.link(verifier, work / "another-name")
    assert injector["goal_context"](str(work), digest) == b""


def test_goal_reader_refuses_a_replacement_during_snapshot(install, monkeypatch):
    host, _ = install
    reader = runpy.run_path(str(host / "inject-plan.py"))["installed_goal_reader"]
    snapshot = reader.__globals__["safe_snapshot"]

    def replace_after_read(source, root, maximum):
        data = snapshot(source, root, maximum)
        assert data and Path(source) == host / "verify-plan.py"
        Path(source).write_bytes(b"# Version changed during upgrade\n")
        return data

    monkeypatch.setitem(reader.__globals__, "safe_snapshot", replace_after_read)
    with pytest.raises(OSError, match="installed verifier"):
        reader()


def test_ledger_child_has_fixed_arguments_and_disconnected_stdin(install, monkeypatch):
    host, work = install
    api = runpy.run_path(str(host / "inject-plan.py"))
    env = api["hook_identity"]('{"session_id":"fixture","prompt":"synthetic text"}', os.environ)
    sh = api["ledger_shell"](env)
    if not sh:
        pytest.skip("POSIX shell required")
    seen = []

    def record(argv, **kwargs):
        assert argv == [sh, str(host / "ledger-summary.sh"), str(work)]
        assert kwargs["stdin"] == subprocess.DEVNULL and kwargs["shell"] is False
        assert kwargs["timeout"] == 15 and kwargs["cwd"] == str(work)
        assert set(kwargs["env"]) <= {"LC_ALL", "PATH", "SYSTEMROOT"}
        assert all(Path(d).is_absolute() for d in kwargs["env"]["PATH"].split(os.pathsep))
        kwargs["stdout"].write(SUMMARY)
        seen.append(argv)
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(subprocess, "run", record)
    assert api["Injector"]("userprompt", env).ledger_summary(str(work)) == SUMMARY
    assert len(seen) == 1
