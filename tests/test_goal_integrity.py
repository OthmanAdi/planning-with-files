"""The local checksum detects corruption, but a valid checksum alone is insufficient."""
import hashlib
import json
from pathlib import Path
import runpy
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "verify-plan.py"
api = runpy.run_path(str(SCRIPT))


@pytest.fixture
def checked(tmp_path, monkeypatch):
    for key in ("PLAN_ID", "PWF_PLAN_ROOT", "PLANNING_DISABLED"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.chdir(tmp_path)
    root = Path.cwd().resolve()
    (root / "task_plan.md").write_text("# A private report\n")
    (root / "report").write_text("1")
    prefix = [sys.executable, "-I", str(SCRIPT), "--expect-dir", str(root)]
    scope = json.loads(subprocess.check_output(
        [*prefix, "--json", "init", "data", "layout", "--goal", "Check report"]
    ))["scope"]
    for name in ("data", "layout"):
        subprocess.run(
            [*prefix, "check", name, "--scope", scope, "--input", "report",
             "--", sys.executable, "-I", "-c",
             "from pathlib import Path; assert Path('report').read_text() == '1'", name],
            check=True,
        )
    return root, prefix[3:] + ["--json", "guard", "--scope", scope, "--require", "layout", "data"]


def test_bad_attempt_metadata_and_duplicate_fields_refuse_even_with_a_checksum(checked):
    root, args = checked
    path = root / api["RECEIPT"]
    original = path.read_bytes()
    for field in ("time", "command_sha256", "plan", "exit", "revision"):
        record = json.loads(original)["record"]
        record["attempts"]["data"][field] = False if field in ("exit", "revision") else None
        api["store"](path, record)
        rc = subprocess.run([sys.executable, "-I", str(SCRIPT), *args], capture_output=True)
        assert rc.returncode == 2 and not json.loads(rc.stdout)["verified"], field
    path.write_bytes(original.replace(b'{"record":', b'{"record":{},"record":', 1))
    with pytest.raises(ValueError, match="duplicate"):
        api["main"](args)


def test_one_snapshot_per_input_and_changes_during_read_do_not_pass(checked, monkeypatch):
    root, args = checked
    globals_ = api["main"].__globals__
    real = globals_["read_file"]
    seen = []

    def spy(path, limit, hash_only=False):
        if hash_only:
            seen.append(path)
        return real(path, limit, hash_only)

    monkeypatch.setitem(globals_, "read_file", spy)
    assert api["main"](args) == 0
    assert seen == [root / "report"]

    def swap(path, limit, hash_only=False):
        content = real(path, limit, hash_only)
        if hash_only:
            replacement = root / "updated"
            replacement.write_text("2")
            replacement.replace(path)
        return content

    monkeypatch.setitem(globals_, "read_file", swap)
    assert api["main"](args) != 0


def test_rejected_goal_extension_never_partially_writes(checked):
    root, args = checked
    receipt = root / api["RECEIPT"]
    before = hashlib.sha256(receipt.read_bytes()).digest()
    proc = subprocess.run(
        [sys.executable, "-I", str(SCRIPT), *args[:2], "correct", "data",
         "--scope", args[args.index("--scope") + 1], "--text", "東京" * 1000],
        capture_output=True,
    )
    assert proc.returncode == 2
    assert before == hashlib.sha256(receipt.read_bytes()).digest()
    assert api["main"](args) == 0
