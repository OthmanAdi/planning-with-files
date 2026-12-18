"""Opt-in initialization must replace controls and refuse unsafe prior state."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/planning-with-files/scripts"
POWERSHELLS = [shell for shell in ("powershell", "pwsh") if shutil.which(shell)]
RUNTIMES = (["sh"] if shutil.which("sh") else []) + POWERSHELLS
CONTROLS = (".stop_blocks", ".nonce", ".mode")
STALE = (".gate_last_complete", ".gate_last_progress", ".gate_last_ledger")


def run_init(root, shell, *args, script=None):
    if shell == "sh":
        cmd = [shell, str(SCRIPTS / "init-session.sh"), "--gated"]
    else:
        cmd = [shell, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
               "-File", str(script or SCRIPTS / "init-session.ps1"), "-Gated"]
    env = dict(os.environ, PWF_TRUSTED_PYTHON=Path(sys.executable).as_posix())
    for key in ("PLAN_ID", "PWF_PLAN_ROOT", "PYTHON_BIN", "CDPATH"):
        env.pop(key, None)
    return subprocess.run(cmd + list(args), cwd=root, env=env, text=True,
                          capture_output=True, errors="replace", timeout=45)


@pytest.mark.parametrize("shell", RUNTIMES)
@pytest.mark.parametrize("unsafe", [*CONTROLS, STALE[-1]])
def test_linked_marker_refused_before_any_reset(tmp_path, shell, unsafe):
    root = tmp_path / "project"
    root.mkdir()
    peer = tmp_path / "peer"
    peer.write_bytes(b"keep")
    for name in CONTROLS + STALE:
        if name == unsafe:
            os.link(peer, root / name)
        else:
            (root / name).write_bytes(b"previous")
    result = run_init(root, shell)
    assert result.returncode != 0, result.stdout
    assert "Planning files initialized!" not in result.stdout
    assert peer.read_bytes() == b"keep"
    assert (root / unsafe).samefile(peer)
    for name in CONTROLS + STALE:
        if name != unsafe:
            assert (root / name).read_bytes() == b"previous"
    assert not list(root.glob(".pwf-mode-*"))


@pytest.mark.parametrize("shell", RUNTIMES)
def test_dangling_nonce_refused(tmp_path, shell):
    root = tmp_path / "project"
    root.mkdir()
    target = tmp_path / "missing"
    try:
        (root / ".nonce").symlink_to(target)
    except (OSError, NotImplementedError) as error:
        pytest.skip(f"file symlinks unavailable: {error}")
    result = run_init(root, shell)
    assert result.returncode != 0
    assert not target.exists()
    assert (root / ".nonce").is_symlink()
    assert not (root / ".stop_blocks").exists()


@pytest.mark.parametrize("shell", RUNTIMES)
@pytest.mark.skipif(os.name != "nt" or not POWERSHELLS, reason="Windows junctions")
def test_stale_marker_junction_is_left_in_place(tmp_path, shell):
    root = tmp_path / "project"
    root.mkdir()
    peer = tmp_path / "peer"
    peer.mkdir()
    (peer / "keep").touch()
    marker = root / ".gate_last_ledger"
    subprocess.run([POWERSHELLS[0], "-NoProfile", "-NonInteractive", "-Command",
                    "New-Item -ItemType Junction -Path .gate_last_ledger "
                    "-Target (Resolve-Path ../peer).Path -ErrorAction Stop"],
                   cwd=root, capture_output=True, check=True, timeout=15)
    result = run_init(root, shell)
    assert result.returncode != 0, result.stdout
    assert marker.samefile(peer)
    assert (peer / "keep").is_file()
    assert not (root / ".stop_blocks").exists()


@pytest.mark.parametrize("shell", RUNTIMES)
def test_regular_markers_replaced_and_stale_state_cleared(tmp_path, shell):
    for name in CONTROLS + STALE:
        (tmp_path / name).write_bytes(b"previous")
    old = {name: (tmp_path / name).stat() for name in CONTROLS}
    result = run_init(tmp_path, shell)
    assert result.returncode == 0, result.stdout + result.stderr
    for name in CONTROLS:
        assert not os.path.samestat(old[name], (tmp_path / name).stat()), name
    for name in STALE:
        assert not (tmp_path / name).exists()
    assert (tmp_path / ".stop_blocks").read_bytes() == b"0\n"
    assert (tmp_path / ".mode").read_text().strip() == "autonomous gate"
    assert re.fullmatch("[0-9a-f]{16}", (tmp_path / ".nonce").read_text().strip())
    assert not list(tmp_path.glob(".pwf-mode-*"))


@pytest.mark.parametrize("shell", POWERSHELLS)
def test_named_mode_setup_failure_preserves_prior_pointer(tmp_path, shell):
    planning = tmp_path / ".planning"
    previous = planning / "existing"
    previous.mkdir(parents=True)
    (previous / "task_plan.md").write_text("# Prior plan\n")
    pointer = planning / ".active_plan"
    pointer.write_bytes(b"existing\n")
    # Simulate an unavailable marker immediately after the plan files are written.
    wrapper = tmp_path / "fixture.ps1"
    initializer = str(SCRIPTS / "init-session.ps1").replace("'", "''")
    wrapper.write_text(
        """function Out-File {
    [CmdletBinding()]
    param([Parameter(ValueFromPipeline=$true)] $InputObject, $LiteralPath, $Encoding)
    process {
        $InputObject | Microsoft.PowerShell.Utility\\Out-File -LiteralPath $LiteralPath -Encoding $Encoding
        if ([IO.Path]::GetFileName($LiteralPath) -eq 'progress.md') {
            [IO.Directory]::CreateDirectory((Join-Path (Split-Path $LiteralPath) '.nonce')) | Out-Null
        }
    }
}
""" + f"& '{initializer}' -Gated 'Unavailable'\nexit $LASTEXITCODE\n",
        encoding="utf-8-sig",
    )
    result = run_init(tmp_path, shell, script=wrapper)
    assert result.returncode != 0, result.stdout + result.stderr
    assert "Planning files initialized!" not in result.stdout
    assert pointer.read_bytes() == b"existing\n"
    plan = planning / f"{date.today().isoformat()}-unavailable"
    assert (plan / ".nonce").is_dir()
    assert not (plan / ".stop_blocks").exists()
    assert not (plan / ".mode").exists()


@pytest.mark.parametrize("shell", POWERSHELLS)
def test_concurrent_named_plans_reserve_distinct_ids(tmp_path, shell):
    with ThreadPoolExecutor(max_workers=3) as pool:
        runs = [pool.submit(run_init, tmp_path, shell, "Same") for _ in range(3)]
        for run in runs:
            result = run.result()
            assert result.returncode == 0, result.stdout + result.stderr
    planning = tmp_path / ".planning"
    base = f"{date.today().isoformat()}-same"
    ids = {base, base + "-2", base + "-3"}
    assert {file.parent.name for file in planning.glob("*/task_plan.md")} == ids
    assert (planning / ".active_plan").read_text(encoding="utf-8-sig").strip() in ids
    assert not list(planning.glob(".init-claim-*"))
