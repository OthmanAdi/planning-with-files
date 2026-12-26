"""Hermes outcome mode shares the gate marker with the shell and Node adapters."""
import importlib
from pathlib import Path
import sys
import types

import pytest


PLAN = """### Phase 1: Work
**Status:** in_progress
- [ ] verify
### Phase 2: Release
**Status:** pending
"""


@pytest.fixture
def gate(tmp_path, monkeypatch):
    pkg = types.ModuleType("pwf_hermes_outcomes")
    pkg.__path__ = [str(Path(__file__).resolve().parents[1] / ".hermes/plugins/planning-with-files")]
    monkeypatch.setitem(sys.modules, pkg.__name__, pkg)
    adapter = importlib.import_module(pkg.__name__ + ".planning_files")
    monkeypatch.setenv("PWF_GATE_PROGRESS", "outcomes")
    monkeypatch.delenv("PLANNING_DISABLED", raising=False)
    monkeypatch.delenv("PWF_GATE_CAP", raising=False)
    (tmp_path / ".mode").write_text("autonomous gate\n")
    (tmp_path / "task_plan.md").write_text(PLAN)
    return adapter


def test_counts_only_real_phase_tasks_and_ignores_reports(gate, tmp_path, monkeypatch):
    def reject_log_read(path):
        pytest.fail(f"unexpected progress or ledger read: {path}")

    monkeypatch.setattr(gate, "_regular_file_line_count", reject_log_read)
    marker = tmp_path / ".gate_last_progress"
    plan = tmp_path / "task_plan.md"
    examples = """- [x] before a phase
### Phase 1: Work
**Status:** in_progress
    - [x] indented code
> - [x] quote
```
- [x] fenced example
```
<!--
- [x] hidden
-->
- [x]missing space
- [ ] verify
## Notes
- [x] outside a phase
"""
    plan.write_text(examples)
    assert "gate block 1/20" in gate.evaluate_gate(tmp_path, tmp_path)
    assert marker.read_text().strip() == "outcomes|0|0"
    for filename in ("progress.md", "ledger-worker.jsonl"):
        (tmp_path / filename).write_text("waiting for approval\n" * 3)
        assert gate.evaluate_gate(tmp_path, tmp_path) is None

    plan.write_text(examples.replace("- [ ] verify", "- [X] verify\n  1. [x] nested"))
    assert "gate block 2/20" in gate.evaluate_gate(tmp_path, tmp_path)
    assert marker.read_text().strip() == "outcomes|0|2"
    plan.write_text(PLAN.replace("pending", "in_progress"))
    assert gate.evaluate_gate(tmp_path, tmp_path) is None
    assert marker.read_text().strip() == "outcomes|0|2"


def test_switch_to_outcomes_baselines_and_keeps_budget(gate, tmp_path, monkeypatch):
    monkeypatch.setenv("PWF_GATE_PROGRESS", "other")
    marker = tmp_path / ".gate_last_progress"
    plan = tmp_path / "task_plan.md"
    assert "gate block 1/20" in gate.evaluate_gate(tmp_path, tmp_path)
    (tmp_path / "progress.md").write_text("waiting\n")
    assert "gate block 2/20" in gate.evaluate_gate(tmp_path, tmp_path)
    assert marker.read_text().strip() == "0|1|1|0"
    monkeypatch.setenv("PWF_GATE_PROGRESS", "outcomes")
    assert gate.evaluate_gate(tmp_path, tmp_path) is None
    assert marker.read_text().strip() == "outcomes|0|0"
    checked = PLAN.replace("[ ]", "[x]")
    plan.write_text(checked)
    monkeypatch.setenv("PWF_GATE_CAP", "2")
    assert gate.evaluate_gate(tmp_path, tmp_path) is None
    assert (tmp_path / ".stop_blocks").read_text().strip() == "2"
    plan.write_text(checked.replace("in_progress", "complete").replace("pending", "in_progress"))
    assert "gate block 1/2" in gate.evaluate_gate(tmp_path, tmp_path)
    assert marker.read_text().strip() == "outcomes|1|1"


@pytest.mark.parametrize("kind", ["file", "directory", "dangling"])
def test_tracked_task_yields_without_touching_gate_state(gate, tmp_path, kind):
    target = tmp_path / ".pwf-verification.json"
    if kind == "file":
        target.write_text("invalid receipt")
    elif kind == "directory":
        target.mkdir()
    else:
        try:
            target.symlink_to(tmp_path / "missing")
        except OSError:
            pytest.skip("symlinks unavailable")
    assert gate.evaluate_gate(tmp_path, tmp_path) is None
    assert not list(tmp_path.glob(".gate*"))
    assert not (tmp_path / ".stop_blocks").exists()
