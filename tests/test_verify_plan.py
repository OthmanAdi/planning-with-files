"""Black-box checks for local outcome verification, independent of phase status."""

import json
import shutil
from pathlib import Path
import subprocess
import sys
import time

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "verify-plan.py"
RECEIPT = ".pwf-verification.json"
PLAN = """# Task Plan
## Goal
Prepare a private report.
## Current Phase
Phase 1
## Phases
### Phase 1: Report
- [x] Confirm total
**Status:** complete
## Checks
```sh
echo unsafe > markdown-ran
```
"""
CHECK = """from pathlib import Path
import sys
assert Path("report.txt").read_text() == "42"
assert sys.argv[1] == "synthetic-private-arg"
print("synthetic-private-output")
if Path("retry-fails").exists():
    sys.exit(7)
"""


@pytest.fixture
def project(tmp_path, monkeypatch):
    for key in ("PWF_PLAN_ROOT", "PLAN_ID", "PLANNING_DISABLED"):
        monkeypatch.delenv(key, raising=False)
    root = tmp_path / "report project"
    root.mkdir()
    (root / "task_plan.md").write_text(PLAN, encoding="utf-8")
    (root / "report.txt").write_text("42", encoding="utf-8")
    yield root
    assert not (root / "markdown-ran").exists()


def invoke(root, *args, ok=True):
    result = subprocess.run(
        [sys.executable, "-I", str(SCRIPT), *args],
        cwd=root, text=True, capture_output=True, timeout=15,
    )
    assert "Traceback" not in result.stderr, result.stderr
    assert (result.returncode == 0) == ok, (args, result.stdout, result.stderr)
    return result.stdout


def command(outcome="total", code=CHECK, inputs=("report.txt",)):
    flags = [arg for path in inputs for arg in ("--input", path)]
    return ["check", outcome, *flags, "--", sys.executable, "-I", "-c", code,
            "synthetic-private-arg"]


def status(root, **expected):
    passed = all(value == "passed" for value in expected.values())
    report = json.loads(invoke(root, "--json", "status", ok=passed))
    assert report["status"] == ("passed" if passed else "unverified")
    assert {k: v["status"] for k, v in report["outcomes"].items()} == expected


def passed_project(root):
    invoke(root, "init", "total")
    invoke(root, *command())
    status(root, total="passed")


def test_complete_plan_needs_every_outcome_and_status_is_read_only(project):
    invoke(project, "status", ok=False)
    assert not (project / RECEIPT).exists()
    invoke(project, "init", "total", "layout")
    status(project, total="unverified", layout="unverified")
    invoke(project, *command())
    status(project, total="passed", layout="unverified")
    invoke(project, *command("layout"))
    receipt = project / RECEIPT
    before = receipt.read_bytes()
    status(project, total="passed", layout="passed")
    assert receipt.read_bytes() == before
    assert b"synthetic-private" not in before
    assert (project / "task_plan.md").read_text(encoding="utf-8") == PLAN


def test_outcome_set_cannot_be_empty_or_silently_replaced(project):
    for names in [(), ("",), ("  ",), ("total", "total")]:
        invoke(project, "init", *names, ok=False)
        assert not (project / RECEIPT).exists()
    passed_project(project)
    invoke(project, "init", "other", ok=False)
    status(project, total="passed")
    invoke(project, "init", "other", "--replace")
    status(project, other="unverified")


def test_unknown_outcome_missing_input_and_outside_input_never_launch(project):
    invoke(project, "init", "total")
    (project.parent / "outside").write_text("42")
    code = "from pathlib import Path; Path('launched').touch()"
    for name, inputs in [("other", ("report.txt",)), ("total", ()), ("total", ("missing",)),
                         ("total", ("../outside",))]:
        invoke(project, *command(name, code, inputs), ok=False)
    assert not (project / "launched").exists()
    invoke(project, "status", ok=False)


def test_new_failure_replaces_old_pass_even_for_unchanged_inputs(project):
    passed_project(project)
    (project / "retry-fails").touch()
    invoke(project, *command(), ok=False)
    status(project, total="failed")


def test_status_rechecks_every_input_and_the_plan(project):
    extra = project / "formula.txt"
    extra.write_text("6*7")
    invoke(project, "init", "total")
    invoke(project, *command(inputs=("report.txt", "formula.txt")))
    status(project, total="passed")
    extra.write_text("6*8")
    status(project, total="stale")
    extra.write_text("6*7")
    status(project, total="passed")
    (project / "task_plan.md").write_text(PLAN.replace("private", "public"))
    invoke(project, "status", ok=False)
    (project / "task_plan.md").write_text(PLAN)
    extra.unlink()
    invoke(project, "status", ok=False)


def test_successful_process_that_changes_its_inputs_does_not_pass(project):
    invoke(project, "init", "total")
    code = CHECK + '\nPath("report.txt").write_text("43")'
    invoke(project, *command(code=code), ok=False)
    assert (project / "report.txt").read_text() == "43"
    invoke(project, "status", ok=False)


def test_task_binding_beats_pointer_and_copied_receipt(project, monkeypatch):
    alpha, beta = [project / ".planning" / slug for slug in ("alpha", "beta")]
    for task in (alpha, beta):
        task.mkdir(parents=True)
        (task / "task_plan.md").write_text(PLAN)
    (project / ".planning" / ".active_plan").write_text("beta\n")
    for selector in ("", "missing", "../outside"):
        monkeypatch.setenv("PLAN_ID", selector)
        invoke(project, "init", "total", ok=False)
        assert not list(project.rglob(RECEIPT))
    monkeypatch.setenv("PLAN_ID", "alpha")
    passed_project(project)
    assert not (project / RECEIPT).exists() and not (beta / RECEIPT).exists()
    (beta / RECEIPT).write_bytes((alpha / RECEIPT).read_bytes())
    monkeypatch.setenv("PLAN_ID", "beta")
    invoke(project, "status", ok=False)


def test_root_pin_refuses_bad_root_instead_of_falling_back(project, monkeypatch):
    passed_project(project)
    # A parent that actually has a passing task must remain out of bounds.
    (project.parent / "task_plan.md").write_text(PLAN)
    (project.parent / "report.txt").write_text("42")
    passed_project(project.parent)
    for bad in (".", str(project.parent), str(project / "missing")):
        monkeypatch.setenv("PWF_PLAN_ROOT", bad)
        invoke(project, "status", ok=False)
    monkeypatch.setenv("PWF_PLAN_ROOT", str(project))
    status(project, total="passed")


def test_damaged_receipt_never_counts_as_success(project):
    passed_project(project)
    for data in (b'{"status":"passed","outcomes":{}}', b'{"status":"passed",'):
        (project / RECEIPT).write_bytes(data)
        invoke(project, "status", ok=False)
        assert (project / RECEIPT).read_bytes() == data


def test_symlink_to_identical_input_invalidates_evidence(project):
    passed_project(project)
    original = project / "report.txt"
    moved = original.rename(project.parent / "outside.txt")
    try:
        original.symlink_to(moved)
    except OSError as exc:
        pytest.skip(f"symlink unavailable: {exc}")
    invoke(project, "status", ok=False)
    invoke(project, *command(), ok=False)


def test_interrupted_retry_cannot_leave_previous_pass_current(project):
    passed_project(project)
    code = CHECK + """
import time
Path("running").touch()
for _ in range(500):
    if Path("release").exists():
        break
    time.sleep(0.02)
Path("done").touch()
"""
    proc = subprocess.Popen(
        [sys.executable, "-I", str(SCRIPT), *command(code=code)], cwd=project,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 8
        while not (project / "running").exists():
            assert proc.poll() is None and time.monotonic() < deadline
            time.sleep(0.02)
        proc.terminate()  # Only the verifier process started by this test.
        proc.wait(timeout=5)
    finally:
        (project / "release").touch()
        if proc.poll() is None:
            proc.wait(timeout=15)
    deadline = time.monotonic() + 5
    while not (project / "done").exists():
        assert time.monotonic() < deadline
        time.sleep(0.02)
    invoke(project, "status", ok=False)


def test_require_prevents_silent_coverage_loss(project):
    passed_project(project)
    invoke(project, "status", "--require", "total")
    invoke(project, "status", "--require", "total", "layout", ok=False)
    invoke(project, "status", "--require", "total", "total", ok=False)
    invoke(project, "status", "--require", ok=False)


def test_refuse_plan_directory_as_project_root(project, monkeypatch):
    folder = project / ".planning" / "alpha"
    folder.mkdir(parents=True)
    (folder / "task_plan.md").write_text(PLAN)
    (folder / "report.txt").write_text("42")
    invoke(folder, "init", "total", ok=False)
    monkeypatch.setenv("PWF_PLAN_ROOT", str(folder))
    invoke(project, "init", "total", ok=False)
    assert not (folder / RECEIPT).exists()


def test_attestation_mismatch_blocks_check(project):
    passed_project(project)
    (project / ".mode").write_text("gate")
    invoke(project, "status", ok=False)
    (project / ".plan-attestation").write_text("f" * 64)
    invoke(project, *command(code="from pathlib import Path; Path('launched').touch()"), ok=False)
    assert not (project / "launched").exists()


def test_concurrent_retry_must_not_race_a_writer(project):
    passed_project(project)
    wait_for_release = CHECK + """
import time
Path("active").touch()
for _ in range(600):
    if Path("release").exists():
        break
    time.sleep(0.02)
sys.exit(1)
"""
    proc = subprocess.Popen([sys.executable, "-I", str(SCRIPT), *command(code=wait_for_release)],
                            cwd=project, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        deadline = time.monotonic() + 8
        while not (project / "active").exists():
            assert proc.poll() is None and time.monotonic() < deadline
            time.sleep(0.02)
        status(project, total="unverified")
        invoke(project, *command(), ok=False)
        invoke(project, "init", "other", "--replace", ok=False)
    finally:
        (project / "release").touch()
        proc.wait(timeout=15)
    status(project, total="failed")


def test_new_attempt_with_a_missing_dependency_retires_old_success(project):
    passed_project(project)
    code = "from pathlib import Path; Path('launched').touch()"
    invoke(project, *command(code=code, inputs=("report.txt", "late-source.csv")), ok=False)
    assert not (project / "launched").exists()
    status(project, total="unverified")
    (project / "late-source.csv").write_text("value")
    status(project, total="unverified")


def test_updated_inputs_cannot_revive_a_stale_attempt(project):
    invoke(project, "init", "total")
    code = CHECK + '\nPath("report.txt").write_text("43")'
    invoke(project, *command(code=code), ok=False)
    (project / "report.txt").write_text("42")
    status(project, total="stale")


def test_host_binding_must_match_before_read_or_write(project, monkeypatch):
    folder = project / ".planning"
    a, b = folder / "alpha", folder / "beta"
    for plan in (a, b):
        plan.mkdir(parents=True)
        (plan / "task_plan.md").write_text(PLAN)
    monkeypatch.setenv("PLAN_ID", "alpha")
    passed_project(project)
    monkeypatch.setenv("PLAN_ID", "beta")
    invoke(project, "init", "total")
    invoke(project, *command(code="raise SystemExit(1)"), ok=False)
    monkeypatch.setenv("PLAN_ID", "alpha")
    wrong = ["--expect-dir", str(b)]
    original = (a / RECEIPT).read_bytes()
    invoke(project, *wrong, "status", "--require", "total", ok=False)
    invoke(project, *wrong, "init", "total", "--replace", ok=False)
    code = "from pathlib import Path; Path('launched').touch()"
    invoke(project, *wrong, *command(code=code), ok=False)
    assert not (project / "launched").exists()
    assert (a / RECEIPT).read_bytes() == original
    report = json.loads(invoke(project, "--json", "--expect-dir", str(a), "status", "--require", "total"))
    assert Path(report["plan_dir"]) == a
    assert report["status"] == "passed"
    monkeypatch.setenv("PLAN_ID", "beta")
    report = json.loads(invoke(project, "--json", *wrong, "status", "--require", "total", ok=False))
    assert report["outcomes"]["total"]["status"] == "failed"


def test_real_readme_handoff_across_bundles(project, monkeypatch):
    # Reproduce a release handoff with independent agent installations. The
    # plan remains complete throughout, even after the input README changes.
    repo = SCRIPT.parents[1]
    package = ".pi/skills/planning-with-files"
    builder = "scripts/build-npm-readme.py"
    for relative in (builder, "README.md", package + "/README.md", package + "/package.json"):
        target = project / relative
        target.parent.mkdir(exist_ok=True, parents=True)
        shutil.copyfile(repo / relative, target)
    folder = project / ".planning" / "report"
    folder.mkdir(parents=True)
    shutil.copyfile(repo / "examples/check-handoff/trial/task_plan.md", folder / "task_plan.md")
    monkeypatch.setenv("PLAN_ID", "report")
    expected = ["--expect-dir", str(folder)]
    inputs = ["README.md", package + "/README.md", package + "/package.json", builder]
    check = [*expected, "check", "readme", *[arg for f in inputs for arg in ("--input", f)],
             "--", sys.executable, "-I", builder, "--check"]
    invoke(project, *expected, "init", "readme")
    invoke(project, *check)

    def resume(wanted):
        helper = repo / package / "scripts/verify-plan.py"
        proc = subprocess.run(
            [sys.executable, "-I", str(helper), "--json", *expected, "status", "--require", "readme"],
            cwd=project, text=True, capture_output=True, timeout=15,
        )
        assert proc.returncode == (0 if wanted == "passed" else 1), proc.stderr
        assert json.loads(proc.stdout)["outcomes"]["readme"]["status"] == wanted

    resume("passed")
    with (project / "README.md").open("a", encoding="utf-8") as file:
        file.write("\nA change after the accepted build.\n")
    resume("stale")
    invoke(project, *check, ok=False)
    resume("failed")
    subprocess.run([sys.executable, "-I", builder], cwd=project, check=True, timeout=15)
    resume("failed")
    invoke(project, *check)
    resume("passed")


def test_moved_legacy_record_only_reinitializes_explicitly(project, tmp_path):
    passed_project(project)
    destination = tmp_path / "moved project"
    shutil.copytree(project, destination)
    invoke(destination, "status", ok=False)
    invoke(destination, "init", "total", ok=False)
    invoke(destination, "init", "total", "--replace")
    status(destination, total="unverified")
