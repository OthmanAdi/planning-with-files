"""Write selection is stricter than reader recovery, on both script routes."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest


SCRIPTS = Path(__file__).resolve().parents[1] / "skills/planning-with-files/scripts"
PLAN = b"# Test\n### Phase 1: Work\n- **Status:** pending\n"
LEDGER = "ledger-main.jsonl"


def plan(directory):
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "task_plan.md").write_bytes(PLAN)
    return directory


@pytest.fixture(params=["sh", "ps1"])
def run(request):
    shell = request.param == "sh"
    executable = shutil.which("sh") if shell else shutil.which("pwsh") or shutil.which("powershell")
    if not executable:
        pytest.skip(f"{request.param} unavailable")

    def invoke(cwd, name, *args, **settings):
        script = SCRIPTS / f"{name}.{request.param}"
        command = [executable]
        if not shell:
            command.extend(["-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File"])
        if name == "resolve-plan-dir" and args:
            args = [f"--writer={args[0]}"] if shell else ["-Writer", args[0]]
        env = {k: v for k, v in os.environ.items()
               if not k.startswith("PWF_") and k not in {"PLAN_ID", "PLANNING_DISABLED", "PYTHON_BIN"}}
        env.update(PWF_TRUSTED_PYTHON=sys.executable, **settings)
        return subprocess.run([*command, str(script), *args], cwd=cwd, env=env, timeout=30,
                              capture_output=True, text=True, encoding="utf-8", errors="replace")

    return invoke


def reject_both(run, cwd, *other, **settings):
    for name, args in [("ledger-append", ("note", "entry")), ("phase-status", ("1", "complete"))]:
        result = run(cwd, name, *args, **settings)
        assert result.returncode != 0, (name, result.stdout)
    for directory in (cwd, *other):
        assert not (directory / LEDGER).exists()
        assert not (directory / ".ledger_lock").exists()
        assert not (directory / ".pwf-locks").exists()
        if (directory / "task_plan.md").is_file():
            assert (directory / "task_plan.md").read_bytes() == PLAN


@pytest.mark.parametrize("selection", ["root", "pinned-root", "pointer", "pinned-child"])
def test_writers_select_only_the_requested_plan(run, tmp_path, selection):
    cwd = plan(tmp_path / "cwd")
    root = cwd if selection == "root" else plan(tmp_path / "the [project]")
    settings = {} if root == cwd else {"PWF_PLAN_ROOT": str(root)}
    target = root
    if selection in {"pointer", "pinned-child"}:
        target = plan(root / ".planning/work-2.0")
        pointer = root / ".planning/.active_plan"
        if selection == "pointer":
            pointer.write_bytes(b"\xef\xbb\xbfwork-2.0\r\n")
        else:
            plan(root / ".planning/other")
            pointer.write_bytes(b"other\n")
            settings["PLAN_ID"] = "work-2.0"

    ledger = run(cwd, "ledger-append", "note", "entry", **settings)
    assert ledger.returncode == 0, ledger.stderr
    row = json.loads((target / LEDGER).read_text(encoding="utf-8-sig"))
    assert (row["tick"], row["summary"]) == (1, "entry")
    phase = run(cwd, "phase-status", "1", "complete", **settings)
    assert phase.returncode == 0, phase.stderr
    assert b"**Status:** complete" in (target / "task_plan.md").read_bytes()
    assert not list(target.glob("task_plan.md.tmp.*"))
    assert list(tmp_path.rglob(LEDGER)) == [target / LEDGER]
    for path in tmp_path.rglob("task_plan.md"):
        if path.parent != target:
            assert path.read_bytes() == PLAN


@pytest.mark.parametrize("kind", ["relative-root", "missing-root", "missing-id", "invalid-id",
                                  "ambiguous", "disabled", "unsafe-pointer", "archived", "incomplete"])
def test_refused_selection_has_no_side_effects(run, tmp_path, kind):
    cwd = plan(tmp_path / "cwd")
    live = plan(cwd / ".planning/live")
    outside = plan(tmp_path / "outside")
    settings = {}
    if kind == "relative-root":
        settings["PWF_PLAN_ROOT"] = "../outside"
    elif kind == "missing-root":
        settings["PWF_PLAN_ROOT"] = str(tmp_path / "missing")
    elif kind == "missing-id":
        settings["PLAN_ID"] = "missing"
    elif kind == "invalid-id":
        settings["PLAN_ID"] = "../../outside"
    elif kind == "disabled":
        settings["PLANNING_DISABLED"] = "1"
    elif kind == "ambiguous":
        outside = plan(cwd / ".planning/other")
    else:
        pointer = cwd / ".planning/.active_plan"
        if kind == "unsafe-pointer":
            pointer.write_bytes(b"../../outside\n")
        elif kind == "archived":
            outside = plan(cwd / ".planning/.archive/done")
            pointer.write_bytes(b"done\n")
        else:
            outside = cwd / ".planning/interrupted"
            outside.mkdir()
            pointer.write_bytes(b"interrupted\n")
    reject_both(run, cwd, live, outside, **settings)


def test_stale_pointer_recovery_is_read_only(run, tmp_path):
    plan(tmp_path / ".planning/live")
    (tmp_path / ".planning/.active_plan").write_bytes(b"missing\n")
    reader = run(tmp_path, "resolve-plan-dir")
    assert reader.returncode == 0 and reader.stdout.strip().endswith("live"), reader.stderr
    for writer in ("phase-status", "ledger-append"):
        strict = run(tmp_path, "resolve-plan-dir", writer)
        assert strict.returncode == 0 and not strict.stdout, strict.stderr


def test_explicit_ledger_directory_without_plan_is_supported(run, tmp_path):
    target = tmp_path / ".planning/empty"
    target.mkdir(parents=True)
    result = run(tmp_path, "ledger-append", "note", "entry", PLAN_ID="empty")
    assert result.returncode == 0, result.stderr
    assert json.loads((target / LEDGER).read_text(encoding="utf-8-sig"))["tick"] == 1
    assert run(tmp_path, "phase-status", "1", "complete", PLAN_ID="empty").returncode != 0


@pytest.mark.parametrize("filename", ["task_plan.md", ".active_plan"])
def test_writers_reject_multiply_linked_selection_files(run, tmp_path, filename):
    cwd = tmp_path / "cwd"
    live = cwd / ".planning/live"
    live.mkdir(parents=True)
    if filename == ".active_plan":
        plan(live)
    outside = tmp_path / "outside"
    outside.write_bytes(PLAN if filename == "task_plan.md" else b"live\n")
    link = (live if filename == "task_plan.md" else live.parent) / filename
    try:
        os.link(outside, link)
    except OSError as exc:
        pytest.skip(f"Hard links unavailable: {exc}")
    reject_both(run, cwd, live)
    assert os.path.samefile(link, outside)


@pytest.mark.parametrize("name", [".ledger_lock", LEDGER, "ledger-other.jsonl"])
def test_ledger_rejects_multiply_linked_files(run, tmp_path, name):
    cwd = plan(tmp_path / "cwd")
    peer = tmp_path / "outside"
    peer.write_bytes(b'{"tick":9}\n')
    try:
        os.link(peer, cwd / name)
    except OSError as exc:
        pytest.skip(f"Hard links unavailable: {exc}")
    result = run(cwd, "ledger-append", "note", "entry")
    assert result.returncode != 0, result.stdout
    assert peer.read_bytes() == b'{"tick":9}\n'
    assert os.path.samefile(peer, cwd / name)
    if name != LEDGER:
        assert not (cwd / LEDGER).exists()


def test_ledger_lock_directory_survives_refusal(run, tmp_path):
    (tmp_path / ".ledger_lock").mkdir()
    result = run(tmp_path, "ledger-append", "note", "entry")
    assert result.returncode != 0, result.stdout
    assert not (tmp_path / LEDGER).exists()
    assert (tmp_path / ".ledger_lock").is_dir()


@pytest.mark.skipif(os.name != "nt", reason="Windows handle-sharing contract")
def test_held_ledger_lock_cannot_be_bypassed_or_removed(run, tmp_path):
    import _winapi

    lock = tmp_path / ".ledger_lock"
    lock.write_bytes(b"held")
    handle = _winapi.CreateFile(str(lock), _winapi.GENERIC_READ, 0, 0, _winapi.OPEN_EXISTING, 0, 0)
    try:
        result = run(tmp_path, "ledger-append", "note", "entry")
    finally:
        _winapi.CloseHandle(handle)
    assert result.returncode != 0, result.stdout
    assert lock.read_bytes() == b"held"
    assert not (tmp_path / LEDGER).exists()


def link_directory(link, target):
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
    else:
        link.symlink_to(target, target_is_directory=True)


@pytest.mark.parametrize("kind", ["planning", "child", "lock-root", "lock-dir"])
def test_redirected_directories_are_rejected(run, tmp_path, kind):
    cwd = plan(tmp_path / "cwd")
    other = plan(tmp_path / "outside")
    if kind == "planning":
        link_directory(cwd / ".planning", other)
        reject_both(run, cwd, plan(other / "live"), PLAN_ID="live")
    elif kind == "child":
        (cwd / ".planning").mkdir()
        link_directory(cwd / ".planning/live", other)
        reject_both(run, cwd, other, PLAN_ID="live")
    else:
        link = cwd / ".pwf-locks"
        if kind == "lock-dir":
            link.mkdir()
            link /= "phase-status.lock"
        link_directory(link, other)
        result = run(cwd, "phase-status", "1", "complete")
        assert result.returncode != 0, result.stdout
        assert (cwd / "task_plan.md").read_bytes() == PLAN
        assert [p.name for p in other.iterdir()] == ["task_plan.md"]


@pytest.mark.parametrize("filename", ["task_plan.md", ".active_plan", LEDGER, ".ledger_lock"])
def test_redirected_files_are_rejected(run, tmp_path, filename):
    cwd = tmp_path / "cwd"
    live = cwd / ".planning/live"
    live.mkdir(parents=True)
    pointer = live.parent / ".active_plan"
    outside = tmp_path / "outside"
    content = b"live\n" if filename == ".active_plan" else PLAN
    outside.write_bytes(content)
    if filename != "task_plan.md":
        plan(live)
    link = pointer if filename == ".active_plan" else live / filename
    try:
        link.symlink_to(outside)
    except OSError as exc:
        pytest.skip(f"Symlinks unavailable: {exc}")
    if filename in {LEDGER, ".ledger_lock"}:
        result = run(cwd, "ledger-append", "note", "entry")
        assert result.returncode != 0, result.stdout
    else:
        reject_both(run, cwd, live)
    assert link.is_symlink() and outside.read_bytes() == content
