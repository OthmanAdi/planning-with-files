"""Smoke tests for the v2.38.0 slash command files.

We do not invoke the commands (that requires Claude Code), but we verify the
markdown files exist, have valid frontmatter, and document the expected
composition with /goal and /loop. This catches accidental deletion + frontmatter
drift in CI.
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
COMMANDS_DIR = REPO_ROOT / "commands"

PLAN_GOAL = COMMANDS_DIR / "plan-goal.md"
PLAN_LOOP = COMMANDS_DIR / "plan-loop.md"
LOOP_TEMPLATE = REPO_ROOT / "templates" / "loop.md"
CANONICAL_LOOP_TEMPLATE = (
    REPO_ROOT / "skills" / "planning-with-files" / "templates" / "loop.md"
)
PACKAGED_LOOP_TEMPLATES = (
    CANONICAL_LOOP_TEMPLATE,
    *(
        REPO_ROOT / adapter / "skills" / "planning-with-files" / "templates" / "loop.md"
        for adapter in (".agents", ".codebuddy", ".codex", ".cursor", ".factory", ".gemini", ".opencode", ".pi")
    ),
)


def parse_frontmatter(text: str) -> dict:
    if not text.startswith("---\n"):
        return {}
    end = text.find("\n---\n", 4)
    if end == -1:
        return {}
    fm = text[4:end]
    out = {}
    for line in fm.splitlines():
        m = re.match(r'^(\w[\w\-]*):\s*"?(.*?)"?\s*$', line)
        if m:
            out[m.group(1)] = m.group(2)
    return out


class V238CommandFileTests(unittest.TestCase):
    def test_plan_goal_exists(self) -> None:
        self.assertTrue(PLAN_GOAL.is_file(), PLAN_GOAL)

    def test_plan_loop_exists(self) -> None:
        self.assertTrue(PLAN_LOOP.is_file(), PLAN_LOOP)

    def test_loop_template_exists(self) -> None:
        self.assertTrue(LOOP_TEMPLATE.is_file(), LOOP_TEMPLATE)

    def test_loop_template_is_shipped_with_each_documenting_package(self) -> None:
        self.assertEqual(
            LOOP_TEMPLATE.read_text(encoding="utf-8"),
            CANONICAL_LOOP_TEMPLATE.read_text(encoding="utf-8"),
        )
        expected = CANONICAL_LOOP_TEMPLATE.read_bytes()
        for packaged_template in PACKAGED_LOOP_TEMPLATES[1:]:
            with self.subTest(packaged_template=packaged_template):
                self.assertTrue(packaged_template.is_file(), packaged_template)
                self.assertEqual(expected, packaged_template.read_bytes())

    def test_plan_goal_frontmatter(self) -> None:
        fm = parse_frontmatter(PLAN_GOAL.read_text(encoding="utf-8"))
        self.assertIn("description", fm, "plan-goal.md missing description")
        self.assertTrue(
            "v2.38.0" in fm["description"],
            "plan-goal.md description should mark version availability",
        )

    def test_plan_loop_frontmatter(self) -> None:
        fm = parse_frontmatter(PLAN_LOOP.read_text(encoding="utf-8"))
        self.assertIn("description", fm)
        self.assertTrue("v2.38.0" in fm["description"])

    def test_plan_goal_mentions_goal_command(self) -> None:
        body = PLAN_GOAL.read_text(encoding="utf-8")
        # /plan-goal must compose with Claude Code's /goal, not replace it.
        self.assertIn("/goal", body)
        self.assertIn("4000-char", body, "should remind that /goal has a 4000 char limit")

    def test_plan_loop_mentions_loop_command(self) -> None:
        body = PLAN_LOOP.read_text(encoding="utf-8")
        self.assertIn("/loop", body)
        self.assertIn("interval", body.lower())

    def test_loop_template_mentions_planning_files(self) -> None:
        body = LOOP_TEMPLATE.read_text(encoding="utf-8")
        for f in ("task_plan.md", "progress.md", "findings.md"):
            self.assertIn(f, body, f"loop.md template should reference {f}")

    def test_goal_requires_completion_evidence_for_the_explicit_plan(self) -> None:
        body = PLAN_GOAL.read_text(encoding="utf-8")
        self.assertIn("actual absolute `task_plan.md` path", body)
        self.assertIn("check-complete.sh --validate", body)
        self.assertIn("check-complete.ps1 -Validate -PlanFile", body)
        self.assertIn("fresh affirmative completion report for the same path", body)
        self.assertIn("additional completion clause", body)

    def test_goal_falls_back_to_a_user_run_command(self) -> None:
        body = PLAN_GOAL.read_text(encoding="utf-8")
        self.assertIn("only if the host confirms activation", body)
        self.assertIn("exact command to paste at the Claude Code prompt", body)
        self.assertIn("check goal status before retrying", body)
        self.assertIn("Scheduled jobs have their own cancellation controls", body)
        self.assertNotIn("the goal stops the loop", body)

    def test_loop_runs_custom_work_only_after_binding_and_completion_checks(self) -> None:
        body = PLAN_LOOP.read_text(encoding="utf-8")
        guard = body.index("refuse a conflicting live")
        stale = body.index("the selector is stale or rejected")
        read = body.index("Read the captured `task_plan.md`")
        validation = body.index("check-complete.sh --validate <absolute-plan-path>")
        work = body.index("perform the optional task prompt within these guards")
        self.assertLess(guard, stale)
        self.assertLess(stale, read)
        self.assertLess(read, validation)
        self.assertLess(validation, work)
        self.assertIn("check-complete.ps1 -PlanFile <absolute-plan-path>", body)
        self.assertIn("Leave files unchanged on an idle tick", body)

    def test_loop_requires_host_confirmation_and_separate_cancellation(self) -> None:
        body = PLAN_LOOP.read_text(encoding="utf-8")
        self.assertIn("scheduler job ID only after the host confirms scheduling", body)
        self.assertIn("exact guarded `/loop` command to paste", body)
        self.assertIn("check scheduled tasks before retrying", body)
        self.assertIn("Cancel the scheduled job separately by ID only with user authorization", body)
        self.assertIn("Schedule only the task and interval the user authorized", body)
        self.assertIn("Do not create an operating system service", body)
        self.assertNotIn("the goal stops the loop", body)

    def test_attestation_command_requires_owner_and_target_for_writes(self) -> None:
        body = (COMMANDS_DIR / "plan-attest.md").read_text(encoding="utf-8")
        self.assertIn("Before recording or clearing a digest", body)
        self.assertIn("owner authorized that operation for the selected plan", body)
        self.assertIn("Showing a stored digest is read-only", body)

    def test_ticks_preserve_the_integrity_boundary(self) -> None:
        for path in (PLAN_LOOP, LOOP_TEMPLATE):
            body = path.read_text(encoding="utf-8")
            self.assertIn("[PLAN TAMPERED]", body)
            self.assertIn("dangling links", body)
            self.assertIn("UserPromptSubmit", body)
            self.assertIn("Pin the host", body)
            self.assertIn("Never re-attest on a tick", body)

    def test_bare_loop_template_requires_a_captured_binding_and_stays_read_only(self) -> None:
        body = LOOP_TEMPLATE.read_text(encoding="utf-8")
        self.assertIn("captured when it is scheduled", body)
        self.assertIn("stop without reading planning files", body)
        self.assertIn("refuse a conflicting live", body)
        self.assertIn("check-complete.ps1 -Validate -PlanFile <absolute-plan-path>", body)
        self.assertIn("Leave all files unchanged on a tick", body)
        self.assertIn("cancel the job separately by ID", body)


if __name__ == "__main__":
    unittest.main()
