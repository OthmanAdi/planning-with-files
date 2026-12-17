"""Localized commands must keep plan dialects paired with their helpers."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
LANGUAGES = {
    "de": ("### Phase", "**Status:**"),
    "es": ("### Phase", "**Estado:**"),
    "ar": ("### المرحلة", "**الحالة:**"),
    "zh": ("### 阶段", "**状态：**"),
    "zht": ("### 階段", "**狀態：**"),
}


class LocalizedRoutingTests(unittest.TestCase):
    def test_commands_pair_selected_dialect_and_preserve_selector(self):
        for lang, (heading, status) in LANGUAGES.items():
            with self.subTest(lang=lang):
                command = (ROOT / "commands" / f"plan-{lang}.md").read_text(encoding="utf-8")
                template = (ROOT / "skills" / "i18n" / f"planning-with-files-{lang}" / "templates" / "task_plan.md").read_text(encoding="utf-8")
                self.assertIn(heading, template)
                self.assertIn(status, template)
                for token in (
                    f"skills/planning-with-files-{lang}/SKILL.md",
                    f"skills/i18n/planning-with-files-{lang}/SKILL.md",
                    'sh "${CLAUDE_PLUGIN_ROOT}/scripts/resolve-plan-dir.sh"',
                    'sh "${CLAUDE_PLUGIN_ROOT}/scripts/init-session.sh"',
                    'sh "${CLAUDE_PLUGIN_ROOT}/scripts/check-complete.sh" --validate "path/to/task_plan.md"',
                    'check-complete.ps1 -Validate -PlanFile "path/to/task_plan.md"',
                    "scripts/check-complete.sh --validate",
                    "scripts/check-complete.ps1 -Validate -PlanFile",
                    "### Phase N:", "**Status:** complete", heading, status,
                    "pending", "in_progress", "complete",
                ):
                    self.assertIn(token, command)
                self.assertLess(command.index("resolve-plan-dir.sh"), command.index("init-session.sh"))
                self.assertNotIn("grep -F", command)

    def test_language_guide_covers_both_routes_and_existing_plans(self):
        guide = (ROOT / "docs" / "languages.md").read_text(encoding="utf-8")
        for text in ("standalone installation", "plugin route", "matching language checker",
                     "unknown or mixed", "do not implement named-plan selection"):
            self.assertIn(text, guide)


if __name__ == "__main__":
    unittest.main()
