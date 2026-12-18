"""A readability probe opens a file, even when no phase data is printed."""
import re
import shutil
import subprocess

import pytest

from test_plan_listing import SCRIPTS, assert_counts, make_symlink, plan, run_selector, runtime
from test_plan_listing_json import clean_env, inventory


def shell_file_checks(root, *args):
    # A missing row alone cannot detect an earlier open followed by rejection.
    result = subprocess.run(
        [shutil.which("sh"), "-x", str(SCRIPTS / "set-active-plan.sh"), "--list", *args],
        cwd=root, env=clean_env({"PS4": "+ "}), text=True, encoding="utf-8",
        errors="replace", capture_output=True, timeout=60,
    )
    assert result.returncode == 0, result.stderr
    return re.findall(r"^\++\s*(is_within_root|can_open|phase_status) .*?/([^/\r\n]+)/task_plan\.md",
                      result.stderr, re.MULTILINE)


@pytest.mark.parametrize("archived", [False, True], ids=["named", "archived"])
def test_plain_and_json_listing_skip_linked_plan_files(runtime, tmp_path, archived):
    root = tmp_path / "project"
    planning = root / ".planning"
    base = planning / ".archive" if archived else planning
    safe = plan(root, ".archive/safe" if archived else "safe", "### Phase 1 [pending]\n")
    pointer = planning / ".active_plan"
    pointer.write_bytes(b"safe\n")
    before = pointer.stat().st_mtime_ns
    outside = tmp_path / "outside.md"
    outside.write_text("### Phase 1 [complete]\n", encoding="utf-8")
    for name, target in (("internal", safe), ("external", outside)):
        (base / name).mkdir()
        make_symlink(base / name / "task_plan.md", target, directory=False)

    args = ("--archived",) if archived else ()
    result = run_selector(runtime, root, "--list", *args)
    assert result.returncode == 0 and not result.stderr.strip(), result.stdout + result.stderr
    assert_counts(result.stdout, "safe", 0, 1, pending=1)
    assert "- internal" not in result.stdout and "- external" not in result.stdout
    if runtime[0] == "sh":
        probes = [name for check, name in shell_file_checks(root, *args) if check == "can_open"]
        assert probes == ["safe"]
    report = inventory(runtime, root, *args)
    assert [entry["plan_id"] for entry in report["candidates"]] == ["safe"]
    assert report["limits"]["skipped"] >= 2
    assert pointer.read_bytes() == b"safe\n" and pointer.stat().st_mtime_ns == before


@pytest.mark.skipif(shutil.which("sh") is None, reason="sh is not installed")
@pytest.mark.parametrize("archived", [False, True], ids=["named", "archived"])
def test_shell_checks_leaf_containment_before_readability(tmp_path, archived):
    plan(tmp_path, ".archive/safe" if archived else "safe")
    args = ("--archived",) if archived else ()
    checks = [check for check, name in shell_file_checks(tmp_path, *args) if name == "safe"]
    assert checks == ["is_within_root", "can_open", "phase_status"]
