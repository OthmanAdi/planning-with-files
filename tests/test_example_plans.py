"""Examples are valid, countable plans and stay in sync across host copies."""
from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
COPIES = (
    ".agents/skills/planning-with-files/examples.md",
    ".codebuddy/skills/planning-with-files/references/examples.md",
    ".codex/skills/planning-with-files/references/examples.md",
    ".continue/skills/planning-with-files/examples.md",
    ".cursor/skills/planning-with-files/examples.md",
    ".factory/skills/planning-with-files/examples.md",
    ".gemini/skills/planning-with-files/references/examples.md",
    ".mastracode/skills/planning-with-files/references/examples.md",
    ".opencode/skills/planning-with-files/examples.md",
    ".pi/skills/planning-with-files/examples.md",
    "skills/planning-with-files/examples.md",
)


class ExamplePlansTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = (ROOT / COPIES[-1]).read_text(encoding="utf-8")

    def test_all_host_copies_match(self):
        expected = (ROOT / COPIES[-1]).read_bytes()
        for path in COPIES:
            with self.subTest(path=path):
                self.assertEqual(expected, (ROOT / path).read_bytes())

    def test_example_plans_validate_and_report_expected_completion(self):
        sh = shutil.which("sh")
        pwsh = shutil.which("pwsh") or shutil.which("powershell")
        runtimes = []
        if sh:
            runtimes.append(([sh, str(ROOT / "scripts/check-complete.sh")], "--validate", []))
        if pwsh:
            runtimes.append(([pwsh, "-NoProfile", "-File", str(ROOT / "scripts/check-complete.ps1")], "-Validate", ["-PlanFile"]))
        if not runtimes:
            self.skipTest("Neither sh nor PowerShell is available")
        env = {k: v for k, v in os.environ.items() if k not in {"PLAN_ID", "PWF_PLAN_ROOT", "PLANNING_DISABLED"}}
        for number, expected_count in ((1, "1/4"), (2, "2/5"), (3, "2/5")):
            section = re.search(rf"(?ms)^## Example {number}:.*?(?=^## Example {number + 1}:)", self.source).group()
            plan = re.search(r"```markdown\n(.*?)\n```", section, re.S).group(1) + "\n"
            self.assertIn("## Next Step", plan)
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "task_plan.md"
                path.write_text(plan, encoding="utf-8")
                for command, flag, path_flag in runtimes:
                    with self.subTest(example=number, runtime=command[0]):
                        valid = subprocess.run([*command, flag, *path_flag, str(path)], cwd=tmp, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
                        self.assertEqual(0, valid.returncode, valid.stdout + valid.stderr)
                        self.assertIn("valid", valid.stdout.lower())
                        result = subprocess.run([*command, *path_flag, str(path)], cwd=tmp, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
                        self.assertEqual(0, result.returncode, result.stderr)
                        self.assertIn(expected_count, result.stdout)

    def test_release_handoff_records_stale_check_and_interruption(self):
        section = self.source.split("## Example 4: Release Handoff", 1)[1].split("## Example 5:", 1)[0]
        markers = ("**progress.md:**", "10:00:", "--check` passed", "10:10:", "Updated `README.md`", "10:15:", "session was interrupted", "is stale", "has no result", "--check` again")
        positions = [section.index(marker) for marker in markers]
        self.assertEqual(sorted(positions), positions)


if __name__ == "__main__":
    unittest.main()
