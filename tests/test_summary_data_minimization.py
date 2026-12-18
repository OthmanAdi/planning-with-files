"""Model-facing ledger summaries contain only counters and fixed labels."""

import json
import os
from pathlib import Path
import shutil
import subprocess

import pytest


SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "planning-with-files" / "scripts"
EVENTS = ("progress", "phase_complete", "error", "gate_block", "attest", "note")


@pytest.fixture(params=["sh", "powershell"])
def summary(request, tmp_path):
    if request.param == "sh":
        exe = shutil.which("sh")
        args = [SCRIPTS / "ledger-summary.sh"]
    else:
        exe = shutil.which("pwsh") or shutil.which("powershell")
        args = ["-NoProfile", "-File", SCRIPTS / "ledger-summary.ps1"]
    if not exe:
        pytest.skip(f"{request.param} unavailable")
    env = {k: v for k, v in os.environ.items() if k not in {"PLAN_ID", "PWF_PLAN_ROOT"}}

    def run(**selectors):
        result = subprocess.run(
            [exe, *args], env={**env, **selectors}, cwd=tmp_path, capture_output=True,
            text=True, encoding="utf-8", timeout=30,
        )
        assert result.returncode == 0, result.stderr
        assert not result.stderr
        return result.stdout

    return run


def test_summary_redacts_headings_identifiers_and_unknown_events(summary, tmp_path):
    # Neither a normal slug nor a filename containing line breaks is a label.
    name = "agent label" if os.name == "nt" else "agent\nlabel"
    files = {
        "task_plan.md": (
            "### Phase 10: Finish [complete]\n"
            "### Phase 99: Heading_marker [in_progress]\n"
            "### Phase 100: Another [in_progress]\n"
        ),
        f"ledger-{name}.jsonl": '{"tick":1,"event":"UNRECOGNIZED"}\n',
        "ledger-worker_marker.jsonl": (
            '{"tick":2,"event":"error"}\n'
            '{"tick":3,"event":"progress","summary":"text_marker"}\n'
        ),
    }
    for path, data in files.items():
        (tmp_path / path).write_bytes(data.encode())
    expected = (
        "=== RUN LEDGER ===\n"
        "entries: 3\n"
        "phases: 1/3 complete\n"
        "in_progress: 2\n"
        "agent 1: none\n"
        "agent 2: progress\n"
        "==================\n"
    )
    assert summary() == expected
    assert summary() == expected
    for path, data in files.items():
        assert (tmp_path / path).read_bytes() == data.encode()


def test_summary_preserves_only_writer_event_vocabulary(summary, tmp_path):
    (tmp_path / "task_plan.md").write_text("### Phase 1 [complete]\n", encoding="utf-8")
    events = (*EVENTS, "PROGRESS", "note_text", "note\ntext")
    for index, event in reversed(list(enumerate(events, start=1))):
        (tmp_path / f"ledger-w{index}.jsonl").write_text(
            json.dumps({"tick": index, "event": event}) + "\n", encoding="utf-8"
        )
    (tmp_path / "ledger-z.jsonl").touch()
    assert summary().splitlines() == [
        "=== RUN LEDGER ===", "entries: 9", "phases: 1/1 complete", "in_progress: none",
        *(f"agent {n}: {event}" for n, event in enumerate(EVENTS, 1)),
        "agent 7: none", "agent 8: none", "agent 9: none", "agent 10: none",
        "==================",
    ]


def test_summary_respects_pins_and_rejects_bad_bindings(summary, tmp_path):
    (tmp_path / "task_plan.md").write_text("### Phase 1 [complete]\n", encoding="utf-8")
    project = tmp_path / "nested [project]"
    project.mkdir()
    (project / "task_plan.md").write_text("### Phase 1 [pending]\n", encoding="utf-8")
    assert "phases: 0/1 complete" in summary(PWF_PLAN_ROOT=str(project))
    plan = project / ".planning" / "work"
    plan.mkdir(parents=True)
    (plan / "task_plan.md").write_text("### Phase 1 [in_progress]\n", encoding="utf-8")
    assert "in_progress: 1" in summary(PWF_PLAN_ROOT=str(project), PLAN_ID="work")
    for selectors in (
        {"PWF_PLAN_ROOT": "nested [project]"},
        {"PWF_PLAN_ROOT": str(project), "PLAN_ID": ".."},
        {"PWF_PLAN_ROOT": str(project), "PLAN_ID": "other"},
    ):
        output = summary(**selectors)
        assert "ledger: unavailable" in output
        assert "phases:" not in output


def test_summary_rejects_ambiguous_named_plans(summary, tmp_path):
    for path in (tmp_path, tmp_path / ".planning/a", tmp_path / ".planning/b"):
        path.mkdir(parents=True, exist_ok=True)
        (path / "task_plan.md").write_text("### Phase 1 [complete]\n", encoding="utf-8")
    assert "ledger: unavailable" in summary()
    assert "phases: 1/1 complete" in summary(PLAN_ID="a")


@pytest.mark.parametrize("linked", [".planning", "plan", "task_plan.md", "ledger-worker.jsonl"])
def test_summary_refuses_linked_inputs(summary, tmp_path, linked):
    plan = tmp_path / ".planning" / "selected"
    plan.mkdir(parents=True)
    (plan / "task_plan.md").write_text("### Phase 1 [complete]\n", encoding="utf-8")
    (plan / "ledger-worker.jsonl").write_text('{"tick":1,"event":"error"}\n', encoding="utf-8")
    source = {".planning": plan.parent, "plan": plan}.get(linked, plan / linked)
    target = tmp_path / "target"
    source.rename(target)
    try:
        source.symlink_to(target, target_is_directory=target.is_dir())
    except (NotImplementedError, OSError):
        if os.name != "nt" or not target.is_dir():
            pytest.skip("symlink creation unavailable")
        subprocess.run(["cmd", "/d", "/c", "mklink", "/J", str(source), str(target)],
                       capture_output=True, check=True)
    output = summary(PLAN_ID="selected")
    assert "ledger: unavailable" in output
    assert "phases:" not in output
