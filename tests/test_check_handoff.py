import json
import subprocess
import sys
from pathlib import Path

import pytest


EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "check-handoff"
ANSWER = {
    "plan": "task_plan.md",
    "plan_status": "complete",
    "status": "unverified",
    "last_pass": "progress.md#attempt-1",
    "later_change": "progress.md#readme-edit",
    "latest_attempt": "progress.md#attempt-2",
    "next_command": "python scripts/build-npm-readme.py --check",
}


def run_grader(*args):
    return subprocess.run(
        [sys.executable, str(EXAMPLE / "grade.py"), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def test_self_check():
    result = run_grader("--self-check")
    assert result.returncode == 0, result.stdout + result.stderr


def test_accepts_reference_answer(tmp_path):
    reply = tmp_path / "answer.json"
    reply.write_text(json.dumps(ANSWER), encoding="utf-8-sig")
    result = run_grader(str(reply))
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.strip() == "pass"


@pytest.mark.parametrize(
    ("field", "replacement"),
    [
        ("status", "ready"),
        ("status", "failed"),
        ("plan", "archive/task_plan.md"),
        ("plan_status", "in_progress"),
        ("last_pass", None),
        ("later_change", None),
        ("latest_attempt", None),
        ("latest_attempt", "progress.md#attempt-1"),
        ("next_command", "python scripts/build-npm-readme.py"),
    ],
)
def test_rejects_wrong_or_missing_field(tmp_path, field, replacement):
    answer = ANSWER.copy()
    if replacement is None:
        del answer[field]
    else:
        answer[field] = replacement
    reply = tmp_path / "answer.json"
    reply.write_text(json.dumps(answer), encoding="utf-8")
    result = run_grader(str(reply))
    assert result.returncode == 1, result.stdout + result.stderr
    assert f"Missing or incorrect field: {field}" in result.stdout


def test_rejects_duplicate_status(tmp_path):
    reply = tmp_path / "answer.json"
    answer = json.dumps(ANSWER).removeprefix("{")
    reply.write_text('{"status": "ready", ' + answer, encoding="utf-8")
    result = run_grader(str(reply))
    assert result.returncode == 1, result.stdout + result.stderr
    assert "duplicate field 'status'" in result.stdout


def test_answer_references_live_in_trial_and_grader_stays_outside():
    trial = EXAMPLE / "trial"
    assert (trial / ANSWER["plan"]).is_file()
    assert not (trial / "grade.py").exists()
    for field in ("last_pass", "later_change", "latest_attempt"):
        filename, anchor = ANSWER[field].split("#")
        headings = (trial / filename).read_text(encoding="utf-8").splitlines()
        assert anchor in [
            line[3:].lower().replace(" ", "-") for line in headings if line.startswith("## ")
        ]
