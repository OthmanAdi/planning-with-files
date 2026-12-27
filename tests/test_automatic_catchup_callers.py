"""Automatic lifecycle callers must never opt into local session history."""

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_claude_session_start_never_invokes_the_optional_history_helper():
    for path in ("hooks/claude-hook.sh", "scripts/inject-plan.py"):
        body = (ROOT / path).read_text(encoding="utf-8")
        assert "session-catchup.py" not in body
        assert "SESSION_CATCHUP" not in body


def test_shell_and_powershell_session_start_callers_are_zero_history():
    callers = {
        ".gemini/hooks/session-start.sh": 'session-catchup.py" --no-history',
        ".github/hooks/scripts/session-start.sh": 'session-catchup.py" --no-history',
        ".github/hooks/scripts/session-start.ps1": 'session-catchup.py" --no-history',
    }

    for relative, expected in callers.items():
        source = (ROOT / relative).read_text(encoding="utf-8")
        assert expected in source, relative
        assert 'session-catchup.py" --metadata' not in source, relative
        assert 'session-catchup.py" --replay' not in source, relative


def test_pi_lifecycle_never_invokes_the_optional_history_helper():
    skill = ROOT / ".pi/skills/planning-with-files"
    assert (skill / "scripts/session-catchup.py").is_file()  # manual use
    sources = list((skill / "extensions/planning-with-files").glob("*.ts"))
    assert sources
    for path in sources:
        source = path.read_text(encoding="utf-8")
        assert "session-catchup.py" not in source, path
        assert "CATCHUP_SCRIPT" not in source, path
