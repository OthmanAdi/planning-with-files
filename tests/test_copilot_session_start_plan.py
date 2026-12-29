"""Copilot's sessionStart hooks recover the plan the other hosts would select.

The hooks run from a project set up as docs/copilot.md describes: hooks under
.github/hooks and the skill under .github/skills/planning-with-files.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from test_copilot_hook_schema import BASH, POWERSHELL, shell_python_is_usable


REPO = Path(__file__).resolve().parents[1]
PLAN = """# Task Plan: {marker}

## Goal

Ship {marker}

## Next Step

NEXT-{marker} Grüße 项目

### Phase 1: Work
**Status:** in_progress
"""


class CopilotSessionStartPlanMixin:
    """Shared cases; subclasses provide `command` for one shell."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="pwf-copilot-start-")
        self.cwd = Path(self._tmp.name).resolve() / "my projekt ğ"
        self.skill = self.cwd / ".github" / "skills" / "planning-with-files"
        shutil.copytree(REPO / ".github" / "hooks", self.cwd / ".github" / "hooks")
        shutil.copytree(REPO / "skills" / "planning-with-files", self.skill)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def command(self) -> list[str]:
        raise NotImplementedError

    def write_plan(self, folder: Path, marker: str) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "task_plan.md").write_text(PLAN.format(marker=marker), encoding="utf-8")
        (folder / "progress.md").write_text(f"PROGRESS-{marker}\n", encoding="utf-8")

    def write_named_plan(self, slug: str) -> None:
        self.write_plan(self.cwd / ".planning" / slug, slug)

    def start(self, **extra: str) -> str:
        env = {
            name: value
            for name, value in os.environ.items()
            if not name.startswith(("PLAN", "PWF_"))
        }
        env["XDG_CACHE_HOME"] = str(Path(self._tmp.name).resolve() / "cache")
        env.update(extra)
        result = subprocess.run(
            self.command(),
            cwd=str(self.cwd),
            env=env,
            input='{"source":"startup"}',
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )
        self.assertEqual(0, result.returncode, result.stderr)
        payload = json.loads(result.stdout.lstrip("\ufeff"))
        self.assertEqual({"additionalContext"}, set(payload))
        self.assertIsInstance(payload["additionalContext"], str)
        return payload["additionalContext"]

    def test_root_plan_includes_next_step_and_progress(self) -> None:
        self.write_plan(self.cwd, "root")
        context = self.start()
        self.assertIn("NEXT-root Grüße 项目", context)
        self.assertIn("PROGRESS-root", context)

    def test_frame_bytes_survive_json_transport(self) -> None:
        # A text-mode pipe or a PowerShell line join can silently turn CRLF into LF.
        self.write_plan(self.cwd, "root")
        plan = PLAN.format(marker="alpha").replace("\n", "\r\n").encode()
        progress = "Grüße\r\n项目\nآخر نتيجة\r\n".encode()
        (self.cwd / "task_plan.md").write_bytes(plan)
        (self.cwd / "progress.md").write_bytes(progress)
        context = self.start().encode()
        for kind, body in ((b"plan", plan), (b"progress", progress)):
            with self.subTest(kind=kind):
                header = re.search(
                    b"===BEGIN-PWF-DATA kind=" + kind
                    + rb" nonce=([a-f0-9]+) bytes=(\d+) sha256=([a-f0-9]+) truncated=false===\n",
                    context,
                )
                self.assertIsNotNone(header)
                self.assertEqual(len(body), int(header[2]))
                self.assertEqual(hashlib.sha256(body).hexdigest().encode(), header[3])
                self.assertTrue(context[header.end():].startswith(
                    body + b"\n===END-PWF-DATA kind=" + kind + b" nonce=" + header[1] + b"==="
                ))

    def test_single_named_plan_is_used_before_an_old_root_plan(self) -> None:
        self.write_named_plan("alpha")
        self.assertIn("NEXT-alpha Grüße 项目", self.start())

        self.write_plan(self.cwd, "root")
        context = self.start()
        self.assertIn("NEXT-alpha", context)
        self.assertIn("PROGRESS-alpha", context)
        self.assertNotIn("Ship root", context)

    def test_plan_id_selects_one_of_several_named_plans(self) -> None:
        self.write_plan(self.cwd, "root")
        self.write_named_plan("alpha")
        self.write_named_plan("beta")
        context = self.start(PLAN_ID="alpha")
        self.assertIn("NEXT-alpha", context)
        self.assertNotIn("Ship beta", context)
        self.assertNotIn("Ship root", context)

    def test_unresolved_selection_never_shows_another_plan(self) -> None:
        self.write_plan(self.cwd, "root")
        self.write_named_plan("alpha")
        context = self.start(PLAN_ID="missing")
        self.assertIn("PLAN_ID does not name a plan directory", context)
        self.assertNotIn("Ship", context)

        self.write_named_plan("beta")
        context = self.start()
        self.assertIn("Multiple plans are available", context)
        self.assertNotIn("Ship", context)

    def test_silent_refusal_asks_for_the_plan_instead_of_guessing(self) -> None:
        (self.cwd / ".planning" / ".active_plan").mkdir(parents=True)
        for folder in (self.cwd / ".planning" / "alpha", self.cwd):
            with self.subTest(folder=folder.name):
                self.write_plan(folder, "refused")
                context = self.start()
                self.assertIn("Resolve the selected task", context)
                self.assertNotIn("Ship refused", context)
                (folder / "task_plan.md").unlink()

    def test_skill_guide_is_injected_only_without_a_plan(self) -> None:
        self.assertIn("name: planning-with-files", self.start())
        self.write_named_plan("alpha")
        self.assertNotIn("name: planning-with-files", self.start())

    def test_pinned_root_restores_its_plan_or_reports_a_refusal(self) -> None:
        external = self.cwd.parent / "other project"
        self.write_plan(external / ".planning" / "alpha", "external")
        self.assertIn("NEXT-external", self.start(PWF_PLAN_ROOT=str(external)))
        (external / ".planning" / ".active_plan").mkdir()
        context = self.start(PWF_PLAN_ROOT=str(external))
        self.assertIn("Resolve the selected task", context)
        self.assertNotIn("name: planning-with-files", context)
        self.assertNotIn("Ship external", context)

    def test_unavailable_injector_cannot_substitute_the_root_for_a_pin(self) -> None:
        self.write_plan(self.cwd, "unrelated")
        injector = self.skill / "scripts" / "inject-plan.py"
        injector.unlink()
        context = self.start(PLAN_ID="alpha")
        self.assertIn("Resolve the selected task", context)
        self.assertNotIn("unrelated", context)

        injector.write_text("raise SystemExit(3)\n", encoding="utf-8")
        external = self.cwd.parent / "other project"
        self.write_plan(external, "external")
        context = self.start(PWF_PLAN_ROOT=str(external))
        self.assertIn("Resolve the selected task", context)
        self.assertNotIn("unrelated", context)

    def test_older_skill_copy_still_reads_the_root_header(self) -> None:
        self.write_plan(self.cwd, "root")
        (self.skill / "scripts" / "inject-plan.py").unlink()
        self.assertIn("# Task Plan: root", self.start())

        self.write_named_plan("alpha")
        context = self.start()
        self.assertIn("Resolve the selected task", context)
        self.assertNotIn("Ship root", context)

    def test_isolated_session_without_reader_never_reads_root_header(self) -> None:
        self.write_plan(self.cwd, "private")
        (self.skill / "scripts" / "inject-plan.py").unlink()
        (self.cwd / ".planning" / "sessions").mkdir(parents=True)
        context = self.start()
        self.assertIn("Resolve the selected task", context)
        self.assertNotIn("private", context)


@unittest.skipUnless(shell_python_is_usable(), "bash with a usable Python is not available")
class CopilotShellSessionStartPlanTests(CopilotSessionStartPlanMixin, unittest.TestCase):
    def command(self) -> list[str]:
        return [str(BASH), ".github/hooks/scripts/session-start.sh"]


@unittest.skipUnless(POWERSHELL, "PowerShell is not available")
class CopilotPowerShellSessionStartPlanTests(CopilotSessionStartPlanMixin, unittest.TestCase):
    def command(self) -> list[str]:
        return [
            str(POWERSHELL),
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            ".github/hooks/scripts/session-start.ps1",
        ]


if __name__ == "__main__":
    unittest.main()
