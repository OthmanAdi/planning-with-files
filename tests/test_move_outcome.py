"""Distinguish a refused move from an applied move needing inspection (SDI-4)."""
import os
import shutil
import subprocess

import pytest

from test_plan_archive import fixture, tree
from test_plan_listing import SCRIPTS, run_selector, runtime


def interrupt_move(runtime, project, operation, *, sh, ps, when="after"):
    """Run a copy with one deterministic filesystem event around a real rename."""
    host, executable = runtime
    if host == "sh":
        path = project / "move.sh"
        source = (SCRIPTS / "set-active-plan.sh").read_text(encoding="utf-8")
        if when in ("before", "archive-swap"):
            marker = next(line for line in source.splitlines() if 'mv -n -- "$_mp_src"' in line)
            replacement = sh + "\n" + marker
        else:
            marker = next(line for line in source.splitlines() if 'fail "could not move ' in line) + "\n    fi"
            replacement = marker + "\n    " + sh
        command = [executable, str(path)]
    else:
        path = project / "move.ps1"
        source = (SCRIPTS / "set-active-plan.ps1").read_text(encoding="ascii")
        marker = "[IO.Directory]::Move($source, $destination)"
        if when in ("archive-race", "archive-swap"):
            source = source.replace(marker, "throw 'injected rename refusal'")
            marker = "throw 'injected rename refusal'"
            if when == "archive-race":
                marker = "if ($archive -and -not (Test-Path -LiteralPath $ArchiveRoot -PathType Container)) {"
        replacement = ps + "; " + marker if when in ("before", "archive-swap") else marker + "\n" + ps
        command = [executable, "-NoLogo", "-NoProfile", "-NonInteractive",
                   "-ExecutionPolicy", "Bypass", "-File", str(path)]
    assert source.count(marker) == 1
    path.write_text(source.replace(marker, replacement), encoding="utf-8", newline="\n")
    env = {k: v for k, v in os.environ.items() if k not in ("PLAN_ID", "PWF_PLAN_ROOT")}
    return subprocess.run([*command, "--" + operation, "alpha", "--yes"], cwd=project, env=env,
                          text=True, capture_output=True, encoding="utf-8", errors="replace", timeout=60)


@pytest.mark.parametrize("operation", ["archive", "restore"])
def test_missing_post_move_evidence_is_partial_success(runtime, tmp_path, operation):
    fixture(tmp_path, "alpha", "beta", pointer=b"alpha\n" if operation == "archive" else b"beta\n")
    planning = tmp_path / ".planning"
    live, archived = planning / "alpha", planning / ".archive" / "alpha"
    if operation == "restore":
        archived.parent.mkdir()
        live.rename(archived)
    source, destination = (live, archived) if operation == "archive" else (archived, live)
    original = (source / "task_plan.md").read_bytes()
    result = interrupt_move(
        runtime, tmp_path, operation,
        sh='mv -- "$_mp_dest/task_plan.md" "$_mp_dest/task_plan.pending"',
        ps="[IO.File]::Move((Join-Path $destination 'task_plan.md'), (Join-Path $destination 'task_plan.pending'))",
    )
    assert result.returncode == 2, result
    assert not result.stdout.strip()
    message = result.stderr.replace("\\", "/")
    assert "Partial success" in message and "rename succeeded" in message
    assert "/.planning/alpha" in message and "/.planning/.archive/alpha" in message
    assert not source.exists()
    assert (destination / "task_plan.pending").read_bytes() == original
    if operation == "archive":
        assert ".active_plan: cleared" in message
        assert not (planning / ".active_plan").exists()
    else:
        assert (planning / ".active_plan").read_bytes() == b"beta\n"
    assert not (planning / ".active_plan.lock").exists()


@pytest.mark.parametrize("inspectable", [True, False])
def test_replacement_pointer_survives_archive(runtime, tmp_path, inspectable):
    fixture(tmp_path, "alpha", "beta", pointer=b"alpha\n")
    sh = 'printf beta > "$ACTIVE_FILE"'
    ps = "[IO.File]::WriteAllText($ActiveFile, 'beta')"
    if not inspectable:
        sh += '; mv -- "$_mp_dest/task_plan.md" "$_mp_dest/task_plan.pending"'
        ps += "; [IO.File]::Move((Join-Path $destination 'task_plan.md'), (Join-Path $destination 'task_plan.pending'))"
    result = interrupt_move(runtime, tmp_path, "archive", sh=sh, ps=ps)
    if inspectable:
        assert result.returncode == 0, result
        assert "Archived plan: alpha" in result.stdout and "Cleared" not in result.stdout
    else:
        assert result.returncode == 2, result
        assert ".active_plan: new selection kept" in result.stderr
    assert (tmp_path / ".planning/.active_plan").read_bytes() == b"beta"
    assert (tmp_path / ".planning/.archive/alpha").is_dir()


def test_unsafe_replacement_pointer_is_left_alone_with_partial_status(runtime, tmp_path):
    fixture(tmp_path, "alpha", pointer=b"alpha\n")
    result = interrupt_move(
        runtime, tmp_path, "archive",
        sh='mv -- "$ACTIVE_FILE" "$ACTIVE_FILE.old"; mkdir "$ACTIVE_FILE"',
        ps="[IO.File]::Move($ActiveFile, $ActiveFile + '.old'); [IO.Directory]::CreateDirectory($ActiveFile) | Out-Null",
    )
    assert result.returncode == 2, result
    assert "Partial success" in result.stderr and ".active_plan" in result.stderr
    assert (tmp_path / ".planning/.active_plan.old").read_bytes() == b"alpha\n"
    assert (tmp_path / ".planning/.active_plan").is_dir()
    assert (tmp_path / ".planning/.archive/alpha/task_plan.md").is_file()


def test_another_writer_lock_blocks_mutations_but_not_preview(runtime, tmp_path):
    fixture(tmp_path, "alpha", "beta", pointer=b"alpha\n")
    (tmp_path / ".planning/.active_plan.lock").write_bytes(b"other writer")
    before = tree(tmp_path)
    assert run_selector(runtime, tmp_path, "--archive", "alpha").returncode == 0
    for args in [("--archive", "alpha", "--yes"), ("beta",)]:
        result = run_selector(runtime, tmp_path, *args)
        assert result.returncode == 1, result
        assert ".active_plan.lock" in result.stderr
        assert tree(tmp_path) == before


@pytest.mark.parametrize("operation", ["archive", "restore"])
@pytest.mark.parametrize("populated", [False, True])
def test_concurrent_destination_never_nests_or_overwrites(runtime, tmp_path, operation, populated):
    fixture(tmp_path, "alpha", "beta", pointer=b"alpha\n")
    planning = tmp_path / ".planning"
    live, archived = planning / "alpha", planning / ".archive" / "alpha"
    archived.parent.mkdir()
    if operation == "restore":
        live.rename(archived)
    source, destination = (live, archived) if operation == "archive" else (archived, live)
    before = tree(source)
    sh = 'mkdir "$_mp_dest"'
    ps = "[IO.Directory]::CreateDirectory($destination) | Out-Null"
    if populated:
        sh += '; printf competing > "$_mp_dest/task_plan.md"'
        ps += "; [IO.File]::WriteAllText((Join-Path $destination 'task_plan.md'), 'competing')"
    result = interrupt_move(runtime, tmp_path, operation, sh=sh, ps=ps, when="before")
    assert result.returncode == 1, result
    assert not result.stdout.strip()
    assert "could not move" in result.stderr
    assert tree(source) == before
    assert destination.is_dir() and not (destination / "alpha").exists()
    if populated:
        assert (destination / "task_plan.md").read_bytes() == b"competing"
    else:
        assert not list(destination.iterdir())
    assert (planning / ".active_plan").read_bytes() == b"alpha\n"
    assert not (planning / ".active_plan.lock").exists()


def test_failed_archive_must_not_remove_a_competing_archive_directory(runtime, tmp_path):
    if runtime[0] == "sh":
        pytest.skip("sh uses exclusive mkdir")
    fixture(tmp_path, "alpha", pointer=b"alpha\n")
    result = interrupt_move(
        runtime, tmp_path, "archive", sh="", when="archive-race",
        ps="[IO.Directory]::CreateDirectory($ArchiveRoot) | Out-Null",
    )
    assert result.returncode == 1, result
    assert (tmp_path / ".planning/.archive").is_dir()
    assert (tmp_path / ".planning/alpha/task_plan.md").exists()
    assert (tmp_path / ".planning/.active_plan").read_bytes() == b"alpha\n"
    assert not list((tmp_path / ".planning").glob(".archive.*"))


def test_failed_archive_leaves_replacement_archive_intact(runtime, tmp_path):
    fixture(tmp_path, "alpha", pointer=b"alpha\n")
    result = interrupt_move(
        runtime, tmp_path, "archive", when="archive-swap",
        sh='mv -- "$ARCHIVE_ROOT" "$ARCHIVE_ROOT.previous"; mkdir "$ARCHIVE_ROOT"; mv() { return 1; }',
        ps="[IO.Directory]::Move($ArchiveRoot, $ArchiveRoot + '.previous'); "
           "[IO.Directory]::CreateDirectory($ArchiveRoot) | Out-Null",
    )
    assert result.returncode == 1, result
    assert (tmp_path / ".planning/.archive.previous").is_dir()
    assert (tmp_path / ".planning/.archive").is_dir()
    assert (tmp_path / ".planning/alpha/task_plan.md").exists()
    assert (tmp_path / ".planning/.active_plan").read_bytes() == b"alpha\n"


def test_busy_pointer_lock_does_not_publish_a_half_initialized_plan(runtime, tmp_path):
    fixture(tmp_path, "alpha", pointer=b"alpha\n")
    (tmp_path / ".planning/.active_plan.lock").write_bytes(b"other writer")
    before = tree(tmp_path)
    env = {k: v for k, v in os.environ.items() if k not in ("PLAN_ID", "PWF_PLAN_ROOT")}
    name, executable = runtime
    if name == "sh":
        command = [executable, str(SCRIPTS / "init-session.sh")]
    else:
        command = [executable, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                   "-File", str(SCRIPTS / "init-session.ps1")]
    result = subprocess.run([*command, "another plan"], cwd=tmp_path, env=env, capture_output=True, timeout=60)
    assert result.returncode == 1, result
    assert b".active_plan.lock" in result.stderr or b"active plan pointer" in b" ".join(result.stderr.split())
    assert tree(tmp_path) == before


@pytest.mark.skipif(shutil.which("sh") is None, reason="sh unavailable")
@pytest.mark.parametrize("operation", ["archive", "restore"])
@pytest.mark.parametrize("when", ["before", "after"])
def test_shell_interruption_at_rename_is_not_an_ordinary_refusal(tmp_path, operation, when):
    fixture(tmp_path, "alpha", "beta", pointer=b"alpha\n" if operation == "archive" else b"beta\n")
    planning = tmp_path / ".planning"
    live, archived = planning / "alpha", planning / ".archive" / "alpha"
    if operation == "restore":
        archived.parent.mkdir()
        live.rename(archived)
    source, destination = (live, archived) if operation == "archive" else (archived, live)
    original = tree(source)
    # Signal only the disposable script process that this test launches.
    result = interrupt_move(("sh", shutil.which("sh")), tmp_path, operation,
                            sh='kill -TERM "$$"', ps="", when=when)
    assert result.returncode == 2, result
    assert not result.stdout.strip()
    message = result.stderr.replace("\\", "/")
    assert "interrupted" in message and ".active_plan:" in message
    assert "/.planning/alpha" in message and "/.planning/.archive/alpha" in message
    assert not (planning / ".active_plan.lock").exists()
    if when == "before":
        assert "rename outcome unconfirmed" in message
        assert tree(source) == original and not destination.exists()
    else:
        assert "rename observed at destination" in message
        assert tree(destination) == original and not source.exists()
    if operation == "archive" and when == "after":
        assert ".active_plan: cleared" in message
        assert not (planning / ".active_plan").exists()
    else:
        expected = b"alpha\n" if operation == "archive" else b"beta\n"
        assert (planning / ".active_plan").read_bytes() == expected


@pytest.mark.skipif(shutil.which("sh") is None, reason="sh unavailable")
def test_interrupted_mv_that_renamed_keeps_a_new_selection(tmp_path):
    fixture(tmp_path, "alpha", "beta", pointer=b"alpha\n")
    # Model a child terminated after the filesystem accepted the rename.
    result = interrupt_move(
        ("sh", shutil.which("sh")), tmp_path, "archive", when="before", ps="",
        sh='mv() { command mv "$@" || return 1; printf beta > "$ACTIVE_FILE"; return 143; }',
    )
    assert result.returncode == 2, result
    assert "rename observed at destination" in result.stderr
    assert ".active_plan: new selection kept" in result.stderr
    assert (tmp_path / ".planning/.active_plan").read_bytes() == b"beta"
    assert not (tmp_path / ".planning/.active_plan.lock").exists()
    assert (tmp_path / ".planning/.archive/alpha/task_plan.md").is_file()


def test_late_pointer_contention_reports_surviving_plan(runtime, tmp_path):
    name, executable = runtime
    if name == "sh":
        pytest.skip("sh claims the lock before creating the plan directory")
    fixture(tmp_path, "alpha", pointer=b"alpha\n")
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    shutil.copyfile(SCRIPTS / "set-active-plan.ps1", bundle / "set-active-plan.ps1")
    script = bundle / "init-session.ps1"
    source = (SCRIPTS / "init-session.ps1").read_text(encoding="utf-8-sig")
    marker = "$pointerSet = $false"
    assert source.count(marker) == 1
    script.write_text(source.replace(marker, marker + "\n"
                      "[IO.File]::WriteAllText((Join-Path $PlanningRoot '.active_plan.lock'), 'another writer')"),
                      encoding="utf-8-sig", newline="\n")
    env = {k: v for k, v in os.environ.items() if k not in ("PLAN_ID", "PWF_PLAN_ROOT")}
    command = [executable, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
               "-File", str(script), "-Gated", "Late lock"]
    result = subprocess.run(command, cwd=tmp_path, env=env, text=True, capture_output=True,
                            encoding="utf-8", errors="replace", timeout=60)
    assert result.returncode == 2, result
    assert "Partial success" in result.stderr and ".active_plan" in result.stderr
    assert "Automatic attestation has not run" in result.stderr
    assert "Active plan recorded" not in result.stdout and "Planning files initialized!" not in result.stdout
    planning = tmp_path / ".planning"
    created, = planning.glob("*-late-lock")
    assert str(created) in result.stderr
    assert not (created / ".attestation").exists()
    assert all((created / f).is_file() for f in ("task_plan.md", "progress.md", "findings.md"))
    assert (planning / ".active_plan").read_bytes() == b"alpha\n"
    assert (planning / ".active_plan.lock").read_bytes() == b"another writer"
