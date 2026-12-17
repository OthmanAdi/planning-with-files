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


@pytest.fixture(params=(*HOSTS, "continue-prompt"))
def direct_entry(request):
    if request.param == "continue-prompt":
        path = ROOT / ".continue/prompts/planning-with-files.prompt"
    else:
        path = ROOT / f".{request.param}/skills/planning-with-files/SKILL.md"
    return path, path.read_text(encoding="utf-8").split("---", 2)[2]


def test_working_loop_precedes_optional_tracking(direct_entry):
    _, body = direct_entry
    opening = body.split("verify-plan.py", 1)[0]
    for marker in (
        "directly", "in chat", "--quick", "-Quick", "one phase", "read-only",
        "before major decisions", "reread the selected", "`task_plan.md`",
        "`progress.md`", "`findings.md`", "latest user directions", "actual work",
        "Recheck prior refusals", "If both can hold", "full assertion", "confirm the save",
        "changed or conditional request", "accepted with an observable check",
        "deferred with the conflicting constraint", "unresolved with the open question",
        "compatible additions", "one current `## Next Step`", "smaller authorized edits",
        "recheck earlier requirements", "Never weaken a test", "superseded rule",
        "latest result for each requirement", "bounded example", "would catch its own bug",
        "unchanged baseline under the same conditions",
    ):
        assert marker in opening, marker


def test_tracked_goal_instructions_available_at_entry_point(direct_entry):
    path, body = direct_entry
    guide = re.search(r"\[[^\]\n]+\]\(([^)\s]*verification\.md)\)", body)
    assert guide and (path.parent / guide[1]).is_file()
    # Each tracked check needs the accepted scope, even when guard also has it.
    assert re.search(r"`check`[^\n]*--scope", body)
    assert re.search(r"`guard`[^\n]*--expect-dir[^\n]*--scope[^\n]*--require", body)
    assert re.search(r"`guard`[^\n]*--unresolved", body)
    assert re.search(r"`finish`[^\n]*only the declared IDs", body)
    for marker in (
        "verify-plan.py", "--independent ID", "--goal", "`brief`", "`correct`", "`retire`",
        "`--json status`", "`pending`",
        "`fix`", "`recheck`", "`handoff`", "`finish`",
    ):
        assert marker in body, marker
