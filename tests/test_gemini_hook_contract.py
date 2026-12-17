"""Gemini CLI hooks must use the event-specific output schema.

Gemini's current hook contract injects turn context from BeforeAgent and
post-tool context from AfterTool through hookSpecificOutput.additionalContext.
BeforeTool is for argument validation/rewriting and BeforeModel does not expose
an additionalContext field, so neither event should carry plan recitation.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


REPO = Path(__file__).resolve().parents[1]
GEMINI_DIR = REPO / ".gemini"
GEMINI_HOOKS = GEMINI_DIR / "hooks"
SETTINGS = GEMINI_DIR / "settings.json"
GEMINI_DOC = REPO / "docs" / "gemini.md"
SH = shutil.which("sh")
BASH = (
    shutil.which("bash", path=str(Path(SH).parent))
    if os.name == "nt" and SH
    else shutil.which("bash")
)


def shell_python_is_usable() -> bool:
    if not BASH:
        return False
    result = subprocess.run(
        [
            str(BASH),
            "-c",
            'python3 -I -c "import json" || python -I -c "import json"',
        ],
        capture_output=True,
        text=True,
        timeout=10,
    )
    return result.returncode == 0


@unittest.skipUnless(BASH, "bash is not available")
class GeminiHookContractTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.cwd = Path(self._tmp.name)
        (self.cwd / "task_plan.md").write_text(
            "# Gemini schema fixture\n"
            "## Current Phase\n"
            "### Phase 1: align hooks\n"
            "**Status:** in_progress\n",
            encoding="utf-8",
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def run_hook(self, name: str, input_data: str = "{}", **pins) -> dict:
        env = {k: v for k, v in os.environ.items()
               if not k.startswith(("PLAN", "PWF_", "GEMINI_"))}
        env.update(pins, PYTHONUTF8="1", GEMINI_PROJECT_DIR=self.cwd.as_posix(),
                   XDG_CACHE_HOME=(self.cwd / "cache").as_posix())
        result = subprocess.run(
            [str(BASH), str(GEMINI_HOOKS / name)],
            cwd=str(self.cwd),
            env=env,
            input=input_data,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )
        self.assertEqual(0, result.returncode, result.stderr)
        return json.loads(result.stdout.lstrip("\ufeff"))

    def test_settings_register_supported_context_events(self) -> None:
        hooks = json.loads(SETTINGS.read_text(encoding="utf-8"))["hooks"]
        self.assertEqual(
            {"SessionStart", "BeforeAgent", "AfterTool", "SessionEnd"},
            set(hooks),
        )
        before_agent = hooks["BeforeAgent"][0]["hooks"][0]
        self.assertEqual("planning-before-agent", before_agent["name"])
        self.assertTrue(before_agent["command"].endswith("/.gemini/hooks/before-agent.sh"))

    def test_docs_follow_registered_events(self) -> None:
        doc = GEMINI_DOC.read_text(encoding="utf-8")
        self.assertIn("BeforeAgent", doc)
        self.assertIn("before-agent.sh", doc)
        self.assertIn("SessionEnd", doc)
        self.assertNotIn("before-tool.sh", doc)
        self.assertNotIn("before-model.sh", doc)
        self.assertFalse((GEMINI_HOOKS / "before-tool.sh").exists())
        self.assertFalse((GEMINI_HOOKS / "before-model.sh").exists())

    def test_skill_metadata_lists_registered_events(self) -> None:
        hooks = json.loads(SETTINGS.read_text(encoding="utf-8"))["hooks"]
        skill = (GEMINI_DIR / "skills" / "planning-with-files" / "SKILL.md").read_text(
            encoding="utf-8"
        )
        frontmatter = skill.split("---", 2)[1]
        line = next(
            entry for entry in frontmatter.splitlines()
            if entry.strip().startswith("hooks:")
        )
        listed = line[line.index("(") + 1:line.rindex(")")]
        self.assertEqual(set(hooks), {event.strip() for event in listed.split(",")})

    def test_before_agent_injects_plan_as_hook_specific_context(self) -> None:
        if not shell_python_is_usable():
            self.skipTest("shell Python is not usable")
        payload = self.run_hook("before-agent.sh", '{"prompt":"continue the work"}')
        self.assertNotIn("additionalContext", payload)
        self.assertNotIn("systemMessage", payload)
        context = payload["hookSpecificOutput"]["additionalContext"]
        self.assertIn("Gemini schema fixture", context)
        self.assertIn("align hooks", context)

    def test_recovery_hooks_use_only_the_selected_attested_plan(self):
        if not shell_python_is_usable():
            self.skipTest("shell Python is not usable")
        planning = self.cwd / ".planning"
        for name in ("assigned", "other"):
            directory = planning / name
            directory.mkdir(parents=True)
            (directory / "task_plan.md").write_text(
                f"# {name} work\n" + "line\n" * 29 + "BEYOND_PREVIEW\n", encoding="utf-8"
            )
            (directory / "progress.md").write_text("PRIVATE_LOG", encoding="utf-8")
        (planning / ".active_plan").write_text("other\n", encoding="utf-8")
        selected = planning / "assigned"
        (selected / ".mode").write_text("autonomous\n", encoding="utf-8")
        digest = hashlib.sha256((selected / "task_plan.md").read_bytes()).hexdigest()
        attestation = selected / ".attestation"

        for name in ("session-start.sh", "before-agent.sh"):
            with self.subTest(hook=name):
                self.assertEqual({}, self.run_hook(name))  # ambiguous
                self.assertEqual({}, self.run_hook(name, PLAN_ID="unknown"))
                self.assertEqual({}, self.run_hook(name, PWF_PLAN_ROOT="relative"))
                attestation.write_text("0" * 64, encoding="utf-8")
                blocked = self.run_hook(name, PLAN_ID="assigned")
                self.assertNotIn("assigned work", json.dumps(blocked))
                self.assertNotIn("Gemini schema fixture", json.dumps(blocked))
                self.assertNotIn("other work", json.dumps(blocked))
                attestation.write_text(digest, encoding="utf-8")
                payload = self.run_hook(name, PLAN_ID="assigned")
                context = payload["hookSpecificOutput"]["additionalContext"]
                self.assertNotIn("Gemini schema fixture", context)
                self.assertNotIn("other work", context)
                self.assertNotIn("BEYOND_PREVIEW", context)
                self.assertNotIn("PRIVATE_LOG", context)
                if name == "before-agent.sh":
                    self.assertIn("assigned work", context)
                    self.assertIn("===BEGIN-PWF-DATA kind=plan ", context)
                else:
                    self.assertIn("progress.md", context)

    def test_write_and_end_hooks_follow_a_named_task_and_withhold_on_refusal(self):
        if not shell_python_is_usable():
            self.skipTest("shell Python is not usable")
        scripts = self.cwd / ".gemini/skills/planning-with-files/scripts"
        scripts.mkdir(parents=True)
        for helper in ("check-complete.sh", "resolve-plan-dir.sh"):
            shutil.copyfile(REPO / "scripts" / helper, scripts / helper)
        (self.cwd / "task_plan.md").unlink()
        planning = self.cwd / ".planning"
        selected = planning / "assigned"
        selected.mkdir(parents=True)
        plan = selected / "task_plan.md"
        plan.write_text(
            "# PRIVATE_TITLE\n### Phase 1: Work\n**Status:** complete\n", encoding="utf-8"
        )
        (selected / ".mode").write_text("gate\n", encoding="utf-8")
        attestation = selected / ".attestation"
        attestation.write_text(hashlib.sha256(plan.read_bytes()).hexdigest(), encoding="utf-8")

        for name in ("after-tool.sh", "session-end.sh"):
            with self.subTest(hook=name):
                output = self.run_hook(name, PLAN_ID="assigned")
                self.assertNotIn("PRIVATE_TITLE", json.dumps(output))
                if name == "after-tool.sh":
                    self.assertIn("progress.md", output["hookSpecificOutput"]["additionalContext"])
                else:
                    self.assertEqual({"systemMessage"}, set(output))
                    self.assertIn("1/1", output["systemMessage"])

        (self.cwd / "task_plan.md").write_text(
            "### Phase 1: unrelated\n**Status:** in_progress\n", encoding="utf-8"
        )
        (planning / "other").mkdir()
        (planning / "other/task_plan.md").write_text("# OTHER", encoding="utf-8")
        (planning / ".active_plan").write_text("other\n", encoding="utf-8")
        self.assertIn("1/1", self.run_hook("session-end.sh", PLAN_ID="assigned")["systemMessage"])
        for name in ("after-tool.sh", "session-end.sh"):
            self.assertEqual({}, self.run_hook(name))
            self.assertEqual({}, self.run_hook(name, PLAN_ID="missing"))
        (planning / "sessions").mkdir()
        for name in ("after-tool.sh", "session-end.sh"):
            self.assertEqual({}, self.run_hook(name, PLAN_ID="assigned", PWF_SESSION_ID="new"))
        (planning / "sessions/new.attached").touch()
        for name in ("after-tool.sh", "session-end.sh"):
            self.assertTrue(self.run_hook(name, PLAN_ID="assigned", PWF_SESSION_ID="new"))
        attestation.write_text("0" * 64, encoding="utf-8")
        for name in ("after-tool.sh", "session-end.sh"):
            self.assertEqual({}, self.run_hook(name, PLAN_ID="assigned", PWF_SESSION_ID="new"))
        self.assertFalse((selected / ".stop_blocks").exists())

    def test_after_tool_nudge_is_agent_context_not_user_message(self) -> None:
        payload = self.run_hook(
            "after-tool.sh",
            '{"tool_name":"write_file","tool_input":{},"tool_response":{}}',
        )
        self.assertNotIn("additionalContext", payload)
        self.assertNotIn("systemMessage", payload)
        context = payload["hookSpecificOutput"]["additionalContext"]
        self.assertIn("progress.md", context)
        self.assertIn("task_plan.md", context)

    def test_context_hooks_are_noop_without_a_plan(self) -> None:
        (self.cwd / "task_plan.md").unlink()
        self.assertEqual({}, self.run_hook("before-agent.sh", '{"prompt":"hello"}'))
        self.assertEqual({}, self.run_hook("after-tool.sh"))


if __name__ == "__main__":
    unittest.main()
