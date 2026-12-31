"""Regression cases for closing and reporting phases with unfinished work."""
import json
import os
from pathlib import Path
import shutil
import subprocess

import pytest


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


@pytest.fixture(params=["sh", "powershell"])
def run_script(request, tmp_path):
    shell = request.param == "sh"
    executable = shutil.which("sh") if shell else shutil.which("pwsh") or shutil.which("powershell")
    if executable is None:
        pytest.skip(f"{request.param} unavailable")

    def run(name, *args):
        path = SCRIPTS / f"{name}.{'sh' if shell else 'ps1'}"
        cmd = [executable] if shell else [executable, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File"]
        switches = {"--gate": "-Gate", "--validate": "-Validate", "--phase-counts": "-PhaseCounts"}
        args = args if shell else [switches.get(arg, arg) for arg in args]
        env = {k: v for k, v in os.environ.items() if not k.startswith("PWF_") and k not in {"PLAN_ID", "PLANNING_DISABLED"}}
        return subprocess.run([*cmd, str(path), *args], cwd=tmp_path, env=env, input="{}",
                              text=True, encoding="utf-8", capture_output=True, timeout=15)

    return run


def test_open_task_after_status_prevents_close_and_false_success(tmp_path, run_script):
    path = tmp_path / "task_plan.md"
    original = "### Phase 1: Verify\r\n- **Status:** in_progress\r\n- [x] Build\r\n    2) [ ] Verify implementation\r\n"
    path.write_bytes(original.encode())
    result = run_script("phase-status", "1", "complete")
    assert result.returncode != 0 and "unchecked" in result.stderr.lower()
    assert "line 4" in result.stderr
    assert path.read_bytes() == original.encode()
    assert not list(tmp_path.glob("task_plan.md.tmp.*"))

    path.write_bytes(original.replace("in_progress", "complete").encode())
    before = path.read_bytes()
    (tmp_path / ".mode").write_text("gate\n", encoding="ascii")
    report = run_script("check-complete")
    assert report.returncode == 0 and "0/1 phases complete" in report.stdout
    assert "unchecked" in report.stdout.lower()
    assert run_script("check-complete", "--phase-counts").stdout.strip() == "1 0"
    assert run_script("check-complete", "--validate").returncode == 0
    gate = json.loads(run_script("check-complete", "--gate").stdout)
    assert gate["decision"] == "block" and "Phase 1: Verify" in gate["reason"]
    assert path.read_bytes() == before


def test_writer_ignores_example_tasks_and_other_phases(tmp_path, run_script):
    path = tmp_path / "task_plan.md"
    plan = (
        "~~~markdown\n### Phase 1: Example\n**Status:** pending\n- [ ] example\n~~~\n"
        "### Phase 1: Real\n```markdown\n**Status:** pending\n- [ ] example\n```\n"
        "<!-- template\n- [ ] hidden task\n**Status:** pending\n-->\n"
        "Ordinary paragraph.\n\n    - [ ] indented sample\n"
        "- A list containing a fenced sample\n\n    ~~~md\n    - [ ] nested fence sample\n    ~~~\n"
        "> - [ ] quoted\n- [X] Verified item\n- **Status:** in_progress\n"
        "## Notes\n- [ ] idea\n### Phase 2: Later\n+ [ ] unfinished\n**Status:** pending\n"
    )
    path.write_text(plan, encoding="utf-8")
    result = run_script("phase-status", "1", "complete")
    assert result.returncode == 0, result.stderr
    assert path.read_text(encoding="utf-8-sig") == plan.replace("**Status:** in_progress", "**Status:** complete")
    assert "1/2 phases complete" in run_script("check-complete").stdout


def test_status_change_keeps_the_text_after_the_value(tmp_path, run_script):
    path = tmp_path / "task_plan.md"
    plan = (
        "### Phase 1: Deploy\n- **Status:** in_progress (blocked: staging key, ask Dana)\n"
        "### Phase 2: Docs\n**Status:** pending <!-- after\n### Phase 9: Old -->\n"
        "### Phase 3: Review\n**Status:** <!-- pending | in_progress | complete -->\n"
        "### Phase 4: Ship\n**Status:** not started\n"
    )
    expected = (
        plan.replace("in_progress (blocked", "complete (blocked")
        .replace("pending <!-- after", "complete <!-- after")
        .replace("**Status:** <!--", "**Status:** complete <!--")
        .replace("not started", "complete")
    )
    path.write_text(plan, encoding="utf-8")
    for phase in "1234":
        result = run_script("phase-status", phase, "complete")
        assert result.returncode == 0, result.stderr
    assert path.read_text(encoding="utf-8-sig") == expected
    assert run_script("check-complete", "--phase-counts").stdout.strip() == "4 4"


def test_status_change_on_a_first_line_with_a_bom(tmp_path, run_script, request):
    path = tmp_path / "task_plan.md"
    path.write_text("### Phase 1: A **Status:** pending (note)\n", encoding="utf-8-sig")
    result = run_script("phase-status", "1", "complete")
    assert result.returncode == 0, result.stderr
    assert path.read_text(encoding="utf-8-sig") == "### Phase 1: A **Status:** complete (note)\n"
    if "[sh]" in request.node.name:  # PowerShell writes the plan without a BOM
        assert path.read_bytes().startswith(b"\xef\xbb\xbf")
    else:
        assert not path.read_bytes().startswith(b"\xef\xbb\xbf")


def test_status_change_preserves_comments_and_original_record_endings(tmp_path, run_script):
    path = tmp_path / "task_plan.md"
    original = (
        "### Phase 1: Release\n"
        "<!-- **Status:** complete --> **Status:**\t<!-- 旧 --> in_progress  (تحقق)\t\r\n"
        "- [x] Verified"
    ).encode()
    path.write_bytes(original)
    result = run_script("phase-status", "1", "complete")
    assert result.returncode == 0, result.stderr
    assert path.read_bytes() == original.replace(b"in_progress", b"complete")
    assert run_script("check-complete", "--phase-counts").stdout.strip() == "1 1"


def test_status_change_keeps_ambiguous_second_status_visible(tmp_path, run_script):
    path = tmp_path / "task_plan.md"
    original = b"### Phase 1: Verify\n**Status:** in_progress (see [pending] deployment)"
    path.write_bytes(original)
    assert run_script("check-complete", "--phase-counts").stdout == ""
    result = run_script("phase-status", "1", "complete")
    assert result.returncode == 0, result.stderr
    assert path.read_bytes() == original.replace(b"in_progress", b"complete")
    assert run_script("check-complete", "--phase-counts").stdout == ""


def test_numeric_report_is_silent_without_a_trackable_plan(tmp_path, run_script):
    assert run_script("check-complete", "--phase-counts").stdout == ""
    path = tmp_path / "task_plan.md"
    path.write_text("### Phase 1: Missing status\n- [ ] Task\n", encoding="utf-8")
    assert run_script("check-complete", "--phase-counts").stdout == ""


def test_compact_nested_open_task_after_hidden_example(tmp_path, run_script):
    path = tmp_path / "task_plan.md"
    content = ("### Phase 1: Release\n<!--\n- [ ] hidden\n-->\n"
               "- **Status:** in_progress\n1. - [x] Build\n- - [ ] Verify implementation\n"
               "- - Parent\n      - [ ] Verify nested continuation\n")
    path.write_text(content, encoding="utf-8")
    refusal = run_script("phase-status", "1", "complete")
    assert refusal.returncode == 1 and "line 7" in refusal.stderr
    assert path.read_text(encoding="utf-8-sig") == content
    first_done = content.replace("[ ] Verify implementation", "[x] Verify implementation")
    path.write_text(first_done, encoding="utf-8")
    refusal = run_script("phase-status", "1", "complete")
    assert refusal.returncode == 1 and "line 9" in refusal.stderr
    path.write_text(first_done.replace("[ ] Verify nested", "[x] Verify nested"), encoding="utf-8")
    assert run_script("phase-status", "1", "complete").returncode == 0


@pytest.mark.parametrize("heading", ["###  Phase 2: Verify", "###\tPhase 2: Verify"])
def test_extra_heading_whitespace_still_counts_each_phase(tmp_path, run_script, heading):
    path = tmp_path / "task_plan.md"
    path.write_text(
        "### Phase 1: Export\n- [x] Create export\n- **Status:** complete\n\n"
        f"{heading}\n- [ ] Reopen the export\n- **Status:** in_progress\n",
        encoding="utf-8",
    )
    assert run_script("check-complete", "--phase-counts").stdout.strip() == "2 1"
    assert run_script("check-complete", "--validate").returncode == 0
    assert "1/2 phases complete" in run_script("check-complete").stdout
    (tmp_path / ".mode").write_text("gate\n", encoding="ascii")
    gate = json.loads(run_script("check-complete", "--gate").stdout)
    assert gate["decision"] == "block"
    assert "phase 'Phase 2: Verify'" in gate["reason"]


def test_status_writer_targets_only_the_visible_spaced_phase(tmp_path, run_script):
    path = tmp_path / "task_plan.md"
    original = (
        "~~~md\n###  Phase 2: Example\n**Status:** pending\n~~~\n"
        "###  Phase 20: Later\n**Status:** pending\n"
        "###  Phase 2a: Not phase two\n**Status:** pending\n"
        "###  Phase 2.1: Subtask\n**Status:** pending\n"
        "   ###\t  Phase 2: Real\n**Status:** in_progress\n- [ ] Reopen the export\n"
        "### Phase 3: Next\n**Status:** pending\n"
    )
    path.write_bytes(original.encode())
    refusal = run_script("phase-status", "2", "complete")
    assert refusal.returncode == 1 and "unchecked" in refusal.stderr.lower()
    assert path.read_bytes() == original.encode()
    checked = original.replace("[ ]", "[x]")
    path.write_bytes(checked.encode())
    changed = run_script("phase-status", "2", "complete")
    assert changed.returncode == 0, changed.stderr
    assert path.read_text(encoding="utf-8-sig") == checked.replace("in_progress", "complete")


def test_status_writer_refuses_duplicate_spaced_phase_numbers(tmp_path, run_script):
    path = tmp_path / "task_plan.md"
    original = (
        "###  Phase 2: First\n**Status:** pending\n"
        "### Phase 2: Second\n**Status:** in_progress\n"
    )
    path.write_bytes(original.encode())
    result = run_script("phase-status", "2", "complete")
    assert result.returncode == 1 and "more than once" in result.stderr
    assert path.read_bytes() == original.encode()
    assert not list(tmp_path.glob("task_plan.md.tmp.*"))


LETTERED_PHASES = (
    "### Phase 1: Import\n**Status:** pending\n\n"
    "### Phase 1b: Clean data\n**Status:** pending\n\n"
    "### Phase 1bc: Not a single suffix\n**Status:** pending\n\n"
    "### Phase 10: Publish\n**Status:** pending\n"
)


@pytest.mark.parametrize("phase", ["1", "1b", "10"])
def test_status_writer_keeps_lettered_phases_distinct(tmp_path, run_script, phase):
    path = tmp_path / "task_plan.md"
    path.write_bytes(LETTERED_PHASES.encode())
    assert run_script("check-complete", "--validate").returncode == 0
    result = run_script("phase-status", phase, "in_progress")
    assert result.returncode == 0, result.stderr
    before, heading, after = LETTERED_PHASES.partition(f"### Phase {phase}:")
    expected = before + heading + after.replace("pending", "in_progress", 1)
    assert path.read_text(encoding="utf-8-sig") == expected


@pytest.mark.parametrize("phase", ["1B", "1c"])
def test_status_writer_reports_unknown_lettered_phases(tmp_path, run_script, phase):
    path = tmp_path / "task_plan.md"
    path.write_bytes(LETTERED_PHASES.encode())
    result = run_script("phase-status", phase, "in_progress")
    assert result.returncode == 1 and "not found" in result.stderr
    assert path.read_bytes() == LETTERED_PHASES.encode()


@pytest.mark.parametrize("phase", ["1bb", "b", "1.2", "1-b"])
def test_status_writer_refuses_malformed_phase_numbers(tmp_path, run_script, phase):
    path = tmp_path / "task_plan.md"
    # A matching heading proves the identifier is refused, not merely missing.
    original = LETTERED_PHASES + f"\n### Phase {phase}: Malformed\n**Status:** pending\n"
    path.write_bytes(original.encode())
    result = run_script("phase-status", phase, "in_progress")
    assert result.returncode == 1
    assert path.read_bytes() == original.encode()


@pytest.mark.skipif(os.name == "nt" or shutil.which("sh") is None, reason="POSIX shell locale")
def test_shell_status_writer_refuses_accented_suffixes(tmp_path):
    env = {k: v for k, v in os.environ.items() if not k.startswith("PWF_") and k != "PLAN_ID"}
    env["LC_ALL"] = "en_US.UTF-8"
    # Without this locale behavior even a plain [A-Za-z] check would pass the test.
    probe = subprocess.run(
        ["sh", "-c", 'case "$1" in [A-Za-z]) echo match ;; esac', "sh", "\u00e4"],
        env=env, capture_output=True, timeout=15,
    )
    if probe.stdout.strip() != b"match":
        pytest.skip("sh does not match accented letters with [A-Za-z] in en_US.UTF-8")
    path = tmp_path / "task_plan.md"
    original = "### Phase 1\u00e4: Accented\n**Status:** pending\n".encode()
    path.write_bytes(original)
    result = subprocess.run(
        ["sh", str(SCRIPTS / "phase-status.sh"), "1\u00e4", "complete"],
        cwd=tmp_path, env=env, capture_output=True, timeout=15,
    )
    assert result.returncode == 1
    assert path.read_bytes() == original


def test_status_writer_does_not_mistake_a_lettered_phase_for_its_number(tmp_path, run_script):
    path = tmp_path / "task_plan.md"
    original = "### Phase 1b: Clean data\n**Status:** pending\n"
    path.write_bytes(original.encode())
    result = run_script("phase-status", "1", "complete")
    assert result.returncode == 1 and "not found" in result.stderr
    assert path.read_bytes() == original.encode()
