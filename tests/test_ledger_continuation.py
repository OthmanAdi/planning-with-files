"""Regression coverage for the run-ledger writer across supported shell platforms."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "ledger-append.sh"
unix = pytest.mark.skipif(os.name != "posix", reason="Unix ledger writer")


def append(cwd, *options, **settings):
    env = os.environ.copy()
    for name in ("PWF_PLAN_ROOT", "PLAN_ID"):
        env.pop(name, None)
    env.update(PWF_TRUSTED_PYTHON=sys.executable)
    env.update(settings)
    return subprocess.run(
        ["sh", str(SCRIPT), "note", "entry", *options],
        cwd=cwd, env=env, text=True, capture_output=True, timeout=15,
    )


@unix
@pytest.mark.parametrize("pinned", [False, True])
def test_root_alias(tmp_path, pinned):
    project = tmp_path / "project"
    plan = project / ".planning" / "alpha"
    plan.mkdir(parents=True)
    alias = tmp_path / "alias"
    alias.symlink_to(project, target_is_directory=True)
    if pinned:
        result = append(tmp_path, PLAN_ID="alpha", PWF_PLAN_ROOT=str(alias))
    else:
        result = append(alias, PLAN_ID="alpha", PWD=str(alias))
    assert result.returncode == 0, result.stderr
    assert json.loads((plan / "ledger-main.jsonl").read_text())["tick"] == 1


@unix
@pytest.mark.parametrize("row_count", [1024, 1500])
def test_full_ledger_continues_under_new_agent_name(tmp_path, row_count):
    # An older ledger can exceed today's per-agent limit. Put the highest
    # tick first to verify that all historical rows contribute.
    rows = []
    for tick in range(row_count, 0, -1):
        row = json.dumps({"tick": tick, "event": "note", "summary": "done"})
        rows.append(row.ljust(255) + "\n")
    full = "".join(rows).encode("ascii")
    ledger = tmp_path / "ledger-main.jsonl"
    ledger.write_bytes(full)
    result = append(tmp_path)
    assert result.returncode != 0
    assert "Agent ledger capacity reached" in result.stderr
    assert ledger.read_bytes() == full

    result = append(tmp_path, "--agent", "main-part2")
    assert result.returncode == 0, result.stderr
    assert json.loads((tmp_path / "ledger-main-part2.jsonl").read_text())["tick"] == row_count + 1
    assert sum(len(f.read_bytes().splitlines()) for f in tmp_path.glob("ledger-*.jsonl")) == row_count + 1


@unix
def test_history_above_combined_budget_directs_operator_to_rollover(tmp_path):
    path = tmp_path / "ledger-main.jsonl"
    row = b'{"tick":1}'.ljust(255) + b"\n"
    path.write_bytes(row * (32 * 1024 + 1))
    result = append(tmp_path, "--agent", "main-part2")
    assert result.returncode != 0
    assert "legacy ledger rollover" in result.stderr
    assert not (tmp_path / "ledger-main-part2.jsonl").exists()


@unix
@pytest.mark.parametrize(("original", "next_tick"), [(None, 32), (b"", 31), (b'{"tick":100}\n', 101)])
def test_fsync_failure_restores_ledger_and_free_slot(tmp_path, original, next_tick):
    ledger = tmp_path / "ledger-main.jsonl"
    if original is not None:
        ledger.write_bytes(original)
    # Use 31 slots, including the target if it already exists.
    for number in range(31 - int(original is not None)):
        (tmp_path / f"ledger-{number}.jsonl").write_text(json.dumps({"tick": number + 1}) + "\n")

    # Run the shipped helper in an isolated interpreter with a failing sync.
    helper = SCRIPT.read_text().split("<<'PWF_LEDGER_PY'\n", 1)[1].split("\nPWF_LEDGER_PY", 1)[0]
    driver = ("import sys\nfrom unittest.mock import patch\n"
              "with patch('os.fsync', side_effect=OSError('simulated sync failure')):\n"
              "    exec(sys.stdin.read())")
    result = subprocess.run(
        [sys.executable, "-I", "-c", driver, ".", str(tmp_path), "main", "note", "entry", "", ""],
        cwd=tmp_path, env={**os.environ, "PWF_PLAN_ROOT": ""}, input=helper, text=True,
        capture_output=True, timeout=15,
    )
    assert result.returncode != 0
    assert "Refused" in result.stderr
    if original is None:
        assert not ledger.exists()
    else:
        assert ledger.read_bytes() == original
    assert append(tmp_path, "--agent", "next").returncode == 0
    row = json.loads((tmp_path / "ledger-next.jsonl").read_text())
    assert row["tick"] == next_tick


@unix
def test_status_pipe_failure_does_not_invalidate_commit(tmp_path):
    read_fd, write_fd = os.pipe()
    os.close(read_fd)
    try:
        # No reader exists before the writer starts. Its status line will fail.
        result = subprocess.run(
            ["sh", str(SCRIPT), "note", "entry"], cwd=tmp_path, stdout=write_fd,
            stderr=subprocess.PIPE, timeout=15,
            env={**os.environ, "PWF_PLAN_ROOT": "", "PLAN_ID": "", "PWF_TRUSTED_PYTHON": sys.executable},
        )
    finally:
        os.close(write_fd)
    assert result.returncode == 0, result.stderr
    assert json.loads((tmp_path / "ledger-main.jsonl").read_text())["tick"] == 1


@unix
def test_slow_status_reader_releases_ledger_lock(tmp_path):
    import fcntl
    import time

    read_fd, write_fd = os.pipe()
    try:
        os.set_blocking(write_fd, False)
        try:
            while True:
                os.write(write_fd, b"." * 4096)
        except BlockingIOError:
            pass
        os.set_blocking(write_fd, True)
        with subprocess.Popen(
            ["sh", str(SCRIPT), "note", "entry"], cwd=tmp_path, stdout=write_fd,
            env={**os.environ, "PWF_PLAN_ROOT": "", "PLAN_ID": "", "PWF_TRUSTED_PYTHON": sys.executable},
        ) as writer:
            try:
                ledger = tmp_path / "ledger-main.jsonl"
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline:
                    if ledger.exists() and ledger.stat().st_size:
                        with (tmp_path / ".ledger_lock").open() as lock:
                            try:
                                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                                break
                            except BlockingIOError:
                                pass
                    time.sleep(0.01)
                else:
                    pytest.fail("The ledger lock remained held while stdout was full")
                assert writer.poll() is None
            finally:
                os.close(read_fd)
                read_fd = None
    finally:
        if read_fd is not None:
            os.close(read_fd)
        os.close(write_fd)


@unix
def test_last_tick_cannot_poison_subsequent_reads(tmp_path):
    ledger = tmp_path / "ledger-main.jsonl"
    ledger.write_text(json.dumps({"tick": 2**63 - 3}) + "\n")
    assert append(tmp_path).returncode == 0
    intact = ledger.read_bytes()
    assert json.loads(intact.splitlines()[-1])["tick"] == 2**63 - 2
    result = append(tmp_path)
    assert result.returncode != 0
    assert "tick limit" in result.stderr
    assert ledger.read_bytes() == intact


@pytest.mark.skipif(os.name != "nt" or not shutil.which("sh"), reason="Git Bash ledger fallback")
def test_flock_timeout_fails_without_acknowledging_an_entry(tmp_path):
    commands = tmp_path / "bin"
    commands.mkdir()
    (commands / "flock").write_bytes(b"#!/bin/sh\nexit 1\n")
    result = append(tmp_path, PATH=str(commands) + os.pathsep + os.environ["PATH"])
    assert result.returncode != 0
    assert "Could not lock" in result.stderr
    assert "tick" not in result.stdout
    assert not (tmp_path / "ledger-main.jsonl").exists()
