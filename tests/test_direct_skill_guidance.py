"""Exercise the instructions available to users installing a single host bundle."""
import re
from pathlib import Path
from urllib.parse import unquote, urlsplit

import pytest


ROOT = Path(__file__).resolve().parents[1]
HOSTS = (
    "codebuddy", "codex", "continue", "cursor", "factory",
    "gemini", "hermes", "mastracode", "opencode",
)


@pytest.mark.parametrize("host", HOSTS)
def test_direct_skill_stands_alone(host):
    directory = ROOT / f".{host}" / "skills" / "planning-with-files"
    body = (directory / "SKILL.md").read_text(encoding="utf-8").split("---", 2)[2]
    for href in re.findall(r"\[[^\]\n]+\]\(([^)\s]+)\)", body):
        parsed = urlsplit(href)
        if parsed.scheme or parsed.netloc or not parsed.path:
            continue
        target = (directory / unquote(parsed.path)).resolve()
        assert target.is_relative_to(directory.resolve()) and target.exists(), href

    for marker in ("--quick", "-Quick", "verify-plan.py", "](verification.md)"):
        assert marker in body
    for script in ("init-session.sh", "init-session.ps1", "verify-plan.py"):
        assert (directory / "scripts" / script).is_file()
    if host == "opencode":
        assert "pwf_status" in body and "pwf_select" in body and "plan_dir" in body


@pytest.mark.parametrize("host", HOSTS)
def test_session_history_examples_require_consent_first(host):
    directory = ROOT / f".{host}" / "skills" / "planning-with-files"
    body = (directory / "SKILL.md").read_text(encoding="utf-8").split("---", 2)[2]
    before_example, example, _ = body.partition("```bash")
    assert example and "--metadata" in before_example and "--replay" in before_example
    assert "explicit" in before_example and "request" in before_example


@pytest.mark.parametrize("entry", (*HOSTS, "continue-prompt"))
def test_tracked_goal_instructions_available_at_entry_point(entry):
    if entry == "continue-prompt":
        path = ROOT / ".continue/prompts/planning-with-files.prompt"
    else:
        path = ROOT / f".{entry}/skills/planning-with-files/SKILL.md"
    body = path.read_text(encoding="utf-8").split("---", 2)[2]
    guide = re.search(r"\[[^\]\n]+\]\(([^)\s]*verification\.md)\)", body)
    assert guide and (path.parent / guide[1]).is_file()
    # Each tracked check needs the accepted scope, even when guard also has it.
    assert re.search(r"`check`[^\n]*--scope", body)
    assert re.search(r"`guard`[^\n]*--expect-dir[^\n]*--scope[^\n]*--require", body)
    for marker in (
        "verify-plan.py", "--goal", "`brief`", "`correct`", "`retire`",
        "`--json status`", "`pending`",
        "`fix`", "`recheck`", "`handoff`", "`finish`",
    ):
        assert marker in body, marker
