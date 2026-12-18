"""Isolate UUID generation and require fresh framing nonces."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "skills/planning-with-files/scripts/init-session.sh"
SH = shutil.which("sh")


def test_uuid_isolated_on_every_python_path():
    code = SCRIPT.read_text(encoding="utf-8")
    calls = [line for line in code.splitlines() if '-c "import uuid' in line]
    assert len(calls) == 2
    assert all(" -I -B -c " in line for line in calls)


@pytest.mark.skipif(not SH, reason="needs sh")
def test_generated_id_ignores_project_module(tmp_path):
    # An empty module would shadow uuid.uuid4 in a non-isolated interpreter.
    (tmp_path / "uuid.py").touch()
    env = dict(os.environ, PYTHON_BIN=Path(sys.executable).as_posix(), PYTHONPATH=str(tmp_path))
    result = subprocess.run([SH, str(SCRIPT), "--plan-dir"], cwd=tmp_path, env=env,
                            text=True, capture_output=True, timeout=30, check=True)
    plan_id = (tmp_path / ".planning/.active_plan").read_text().strip()
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}-untitled-[a-f0-9]{8}", plan_id), result.stdout
    assert not (tmp_path / "__pycache__").exists()


def mode_functions():
    code = SCRIPT.read_text(encoding="utf-8")
    return code[code.index("gen_nonce() {"):code.index("# Apply v3 opt-in")]


@pytest.mark.skipif(not SH, reason="needs sh")
@pytest.mark.parametrize("python_only", [False, True])
def test_nonce_is_fresh_and_has_no_clock_fallback(tmp_path, python_only):
    functions = mode_functions()
    assert "short_uuid" not in functions and "date +" not in functions and "$$" not in functions
    if python_only:
        functions = functions.replace("/dev/urandom", "./missing-source")
        (tmp_path / "secrets.py").touch()
    env = dict(os.environ, PWF_TRUSTED_PYTHON=Path(sys.executable).as_posix())
    result = subprocess.run([SH, "-c", functions + "\ngen_nonce\ngen_nonce\n"],
                            cwd=tmp_path, env=env, text=True, capture_output=True,
                            timeout=15, check=True)
    values = result.stdout.splitlines()
    assert len(values) == 2 and values[0] != values[1]
    assert all(re.fullmatch(r"[0-9a-f]{16}", value) for value in values)


@pytest.mark.skipif(not SH, reason="needs sh")
def test_nonce_failure_preserves_existing_state(tmp_path):
    names = (".mode", ".stop_blocks", ".nonce", ".gate_last_progress")
    for name in names:
        (tmp_path / name).write_bytes(b"previous")
    functions = mode_functions().replace("/dev/urandom", "./missing-source")
    script = functions + "\nunset PWF_TRUSTED_PYTHON PYTHON_BIN\nPATH=/missing\nMODE=gated\nreset_mode_files .\n"
    result = subprocess.run([SH, "-c", script], cwd=tmp_path, text=True,
                            capture_output=True, timeout=15)
    assert result.returncode != 0
    assert "Secure randomness unavailable" in result.stderr
    for name in names:
        assert (tmp_path / name).read_bytes() == b"previous"
    assert not list(tmp_path.glob(".pwf-mode-*"))
