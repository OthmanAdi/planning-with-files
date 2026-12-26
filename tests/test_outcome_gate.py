"""Outcome gating must not spend another turn on a repeated status report (#423)."""

import json
import os
from pathlib import Path
import shutil
import subprocess

import pytest


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills" / "planning-with-files" / "scripts"
ACTIVE = "### Phase 1: Release\n**Status:** in_progress\n"
RECEIPT = ".pwf-verification.json"


@pytest.fixture
def plan(tmp_path):
    task = tmp_path / ".planning" / "release"
    task.mkdir(parents=True)
    (tmp_path / ".mode").write_text("autonomous gate\n")
    (task / "task_plan.md").write_text(ACTIVE)
    return task


def gate(plan, runtime, *, progress="outcomes", cap=20, active=False):
    env = {k: v for k, v in os.environ.items() if not k.startswith("PWF_") and k != "PLANNING_DISABLED"}
    env.update(PLAN_ID=plan.name, PWF_GATE_PROGRESS=progress, PWF_GATE_CAP=str(cap))
    if runtime == "sh":
        if not shutil.which("sh"):
            pytest.skip("sh unavailable")
        command = ["sh", str(SCRIPTS / "check-complete.sh"), "--gate"]
    else:
        ps = shutil.which("powershell.exe") or shutil.which("pwsh")
        if not ps:
            pytest.skip("PowerShell unavailable")
        command = [ps, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
                   str(SCRIPTS / "check-complete.ps1"), "-Gate"]
    result = subprocess.run(command, cwd=plan.parent.parent, env=env, capture_output=True, timeout=30,
                            input=json.dumps({"stop_hook_active": active}).encode())
    assert result.returncode == 0 and not result.stderr, result
    return any(json.loads(line)["decision"] == "block" for line in result.stdout.splitlines()
               if line.startswith(b"{"))


@pytest.mark.parametrize("runtime", ["sh", "ps"])
def test_only_checked_tasks_inside_phases_advance_the_gate(plan, runtime):
    marker = plan / ".gate_last_progress"
    task = plan / "task_plan.md"
    task.write_text(ACTIVE + "- [x] built\n- [ ] publish\n")
    assert gate(plan, runtime)
    assert marker.read_bytes() == b"outcomes|0|1\n"
    for path in ("progress.md", "ledger-worker.jsonl"):
        (plan / path).write_text('{"message":"still awaiting approval"}\n')
    task.write_text("- [x] preamble\n" + ACTIVE + """
    - [x] indented code
> - [x] quote
<!--
- [X] comment
-->
```md
- [x] fenced example
```
- [x]no-space
- [x] built
- [ ] publish
### Phase 2: Docs
**Status:** in_progress
## Notes
- [x] outside
""")
    assert not gate(plan, runtime)
    task.write_text(ACTIVE + "- [ ] reopened\n")
    assert not gate(plan, runtime)
    assert marker.read_bytes() == b"outcomes|0|1\n"
    task.write_text(ACTIVE + "- [x] built\n  1. [X] signed\n")
    assert not gate(plan, runtime, active=True)
    assert gate(plan, runtime)
    assert marker.read_bytes() == b"outcomes|0|2\n"
    assert not gate(plan, runtime)
    assert (plan / ".stop_blocks").read_text().strip() == "2"


@pytest.mark.parametrize("runtime", ["sh", "ps"])
@pytest.mark.parametrize("kind", ["file", "directory", "dangling"])
def test_tracked_or_unsafe_receipt_yields_without_writing_gate_state(plan, runtime, kind):
    receipt = plan / RECEIPT
    if kind == "file":
        receipt.write_bytes(b"invalid receipt")
    elif kind == "directory":
        receipt.mkdir()
    else:
        try:
            receipt.symlink_to(plan / "missing")
        except OSError:
            pytest.skip("symlinks unavailable")
    assert not gate(plan, runtime)
    assert {p.name for p in plan.iterdir()} == {"task_plan.md", RECEIPT}


@pytest.mark.parametrize("runtime", ["sh", "ps"])
def test_switching_from_legacy_preserves_budget_and_establishes_a_baseline(plan, runtime):
    marker = plan / ".gate_last_progress"
    # A receipt in a different task must not affect the selected one.
    (plan.parent.parent / RECEIPT).write_text("{}")
    assert gate(plan, runtime, progress="OUTCOMES")
    assert marker.read_text().strip() == "0|1|0|0"
    (plan / "progress.md").write_text("still waiting\n")
    assert gate(plan, runtime, progress="")
    assert not gate(plan, runtime)
    assert marker.read_text().strip() == "outcomes|0|0"
    assert (plan / ".stop_blocks").read_text().strip() == "2"
    (plan / "task_plan.md").write_text(ACTIVE + "- [x] built\n")
    assert not gate(plan, runtime, cap=2)
    assert gate(plan, runtime, cap=3)


def test_shell_and_powershell_share_outcomes_and_phase_reset(plan):
    assert gate(plan, "sh", cap=1)
    task = plan / "task_plan.md"
    task.write_text(ACTIVE + "- [x] signed\n")
    assert not gate(plan, "ps", cap=1)
    assert gate(plan, "ps", cap=2)
    assert not gate(plan, "sh")
    task.write_text("### Phase 1: Release\n**Status:** complete\n"
                    "### Phase 2: Check\n**Status:** in_progress\n")
    assert gate(plan, "sh", cap=1)
    assert (plan / ".gate_last_progress").read_bytes() == b"outcomes|1|0\n"
    assert (plan / ".stop_blocks").read_text().strip() == "1"
    assert not gate(plan, "ps")
