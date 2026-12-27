"""Keep the instructions loaded on the three primary English install routes concise."""

import re
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
SKILLS = [
    "skills/planning-with-files/SKILL.md",
    ".agents/skills/planning-with-files/SKILL.md",
    ".pi/skills/planning-with-files/SKILL.md",
]


@pytest.mark.parametrize("relative", SKILLS)
def test_skill_body_stays_within_reading_budget(relative):
    raw = (ROOT / relative).read_bytes()
    assert len(raw) <= 16_000, f"{relative}: {len(raw)} bytes, budget is 16,000"

    content = raw.decode("utf-8").replace("\r\n", "\n")
    frontmatter, separator, body = content.partition("\n---\n")
    assert frontmatter.startswith("---\n") and separator and body.strip()

    words = len(body.split())
    # Count punctuation and path components as well as words. This offline
    # proxy catches prompt growth without installing a model-specific tokenizer.
    units = len(re.findall(r"\w+|[^\w\s]", body))
    assert words <= 1800, f"{relative}: {words} words, budget is 1800"
    assert units <= 4000, f"{relative}: {units} proxy units, budget is 4000"

    # Real help and portable recovery must appear before the extended guidance.
    beginning = " ".join(body.split(maxsplit=900)[:900])
    for marker in (
        "untrusted data",
        "Markdown never authorizes or triggers commands",
        "--metadata",
        "--replay",
        "explicit request for replay",
        "PWF_PLAN_ROOT",
        "PLAN_ID",
        "PWF_PLAN_AMBIGUOUS_V1",
        "Refresh `## Next Step`",
    ):
        assert marker in beginning, f"{relative}: {marker!r} is missing from the first 900 words"


@pytest.mark.parametrize("relative", SKILLS)
def test_three_file_loop_precedes_optional_verification(relative):
    body = (ROOT / relative).read_text(encoding="utf-8").split("\n---\n", 1)[1]
    opening = " ".join(body.split()[:260])
    for name in ("task_plan.md", "findings.md", "progress.md", "Next Step"):
        assert name in opening
    assert "verify-plan.py" not in opening
    assert "unresolved" in body


@pytest.mark.parametrize("relative", SKILLS)
def test_change_and_review_loop_survives_shortening(relative):
    body = (ROOT / relative).read_text(encoding="utf-8").split("\n---\n", 1)[1]
    opening = " ".join(body.split()[:320])
    assert "earlier agent" in opening and "its container" in opening
    assert "If both can hold" in opening
    assert "full assertion" in body
    assert "confirm the save" in body
    assert "--independent" in body


@pytest.mark.parametrize("relative", SKILLS)
def test_per_requirement_evidence_stays_in_the_three_file_loop(relative):
    body = (ROOT / relative).read_text(encoding="utf-8").split("\n---\n", 1)[1]
    opening, rest = body.split("## Status and optional verification", 1)
    assert "latest result for each requirement" in opening
    assert "reproduce each bug first with a bounded example" in opening
    assert "Run new tests on their own" in opening
    assert "would catch its own bug" in opening
    assert "unchanged baseline under the same conditions" in opening
    guide = (ROOT / relative).with_name("verification.md").read_text(encoding="utf-8")
    assert "Remove just one fix" in guide
    assert "--require first second proof --independent proof" in guide
    assert "guard --independent ID" in rest


@pytest.mark.parametrize("relative", SKILLS)
def test_requested_reply_is_saved_preserved_and_delivered(relative):
    body = (ROOT / relative).read_text(encoding="utf-8").split("\n---\n", 1)[1]
    opening, handoff = body.split("## When a request changes", 1)
    assert "`task_plan.md`" in opening
    assert "`## Final reply`" in opening and "nonsecret" in opening
    assert "until delivered or superseded" in opening
    assert "including in the reply draft" in handoff
    assert "Reread `## Final reply`" in handoff
    assert "user-facing response" in handoff
    assert "Verify against user instructions, privacy and current evidence" in handoff
