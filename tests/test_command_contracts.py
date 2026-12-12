"""Check the prompt contracts for Claude's start, status and attestation commands."""

from pathlib import Path


COMMANDS_DIR = Path(__file__).resolve().parents[1] / "commands"


def read_command(command: str) -> str:
    return (COMMANDS_DIR / f"{command}.md").read_text(encoding="utf-8")


def test_plan_and_pwf_forward_the_same_request_and_modes():
    plan = read_command("plan")
    pwf = read_command("pwf")
    plan_header, plan_body = plan[4:].split("\n---\n", 1)
    pwf_header, pwf_body = pwf[4:].split("\n---\n", 1)
    assert plan_body == pwf_body
    assert "argument-hint:" in plan_header and "argument-hint:" in pwf_header
    assert "$ARGUMENTS" in plan_body
    assert plan_body.index("Restore before creating") < plan_body.index("init-session.sh")
    for flag in ("--autonomous", "-Autonomous", "--gated", "-Gated"):
        assert flag in plan_body


def test_attest_maps_targets_and_excludes_combined_operations():
    command = read_command("plan-attest")
    assert "$ARGUMENTS" in command
    assert "`--target root` or `--target <plan-id>`" in command
    assert "`-Target root` or `-Target <plan-id>`" in command
    assert "`-Target` is a separate parameter set from `-Show` and `-Clear`" in command
    assert "without changing the active pointer" in command


def test_status_preserves_selected_scope_and_reports_unknown_completion():
    command = read_command("status")
    assert "without reading a root plan" in command
    assert "exist without loading their contents" in command
    assert "with an unchecked task counts as `in_progress`" in command
    assert "missing, repeated, or invalid status is unknown" in command
    assert "completion count is unavailable" in command
    assert "Count only data rows in the selected plan's `## Errors Encountered` table" in command
