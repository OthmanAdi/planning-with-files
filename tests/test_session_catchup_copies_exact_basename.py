"""Every shipped session-catchup.py copy must anchor only on exact planning filenames.

PR #248 replaced suffix matching with an exact-basename rule in the copies the
sync tool maintains. Three more copies live outside that tool: the root
scripts/session-catchup.py (the Claude Code plugin install path) and the five
translated skills/i18n copies. This test loads every copy so the boundary
cannot drift again in one of them.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]

# .kiro ships a different program that reads .kiro/plan/*.md and never scans
# transcripts, so it has no planning-path boundary to check. The rest only
# matters on the git-less fallback walk: staging, dependencies, caches and
# whatever a maintainer keeps under the gitignored .planning/ are not shipped.
EXCLUDED_PARTS = {".kiro", "clawhub-upload", "node_modules", "__pycache__", ".planning", ".git"}

LOOKALIKES = (
    "draft_task_plan.md",
    "archive-progress.md",
    "findings.md.bak",
    "task_plan.md/child",
    "nested/my_task_plan.md",
)
EXACT = (
    ("task_plan.md", "task_plan.md"),
    ("nested/findings.md", "findings.md"),
    ("C:" + chr(92) + "proj" + chr(92) + "progress.md", "progress.md"),
)


def shipped_copies() -> list[Path]:
    """Every tracked copy, via git; a filtered walk only for a checkout without git.

    Shipped means tracked. A walk of the whole checkout also loads untracked
    copies, and a stale clone kept under the gitignored .planning/ made the
    two tests here fail on a maintainer machine while CI stayed green (#274).
    """
    copies = []
    try:
        proc = subprocess.run(
            ["git", "-c", "core.quotepath=off", "ls-files", "--", "*session-catchup.py"],
            cwd=str(REPO_ROOT), text=True, encoding="utf-8", capture_output=True, check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            candidates = [REPO_ROOT / line for line in proc.stdout.splitlines() if line]
        else:
            candidates = sorted(REPO_ROOT.rglob("session-catchup.py"))
    except OSError:
        candidates = sorted(REPO_ROOT.rglob("session-catchup.py"))
    for path in candidates:
        relative = path.relative_to(REPO_ROOT)
        # the git pathspec is a suffix match; keep the exact basename the walk had
        if path.name != "session-catchup.py" or not path.is_file():
            continue
        if EXCLUDED_PARTS.intersection(relative.parts):
            continue
        copies.append(path)
    return sorted(copies)


def load_copy(path: Path):
    name = f"_pwf_catchup_copy_{abs(hash(str(path)))}_{path.stat().st_mtime_ns}"
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None, path
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class SessionCatchupCopiesExactBasenameTests(unittest.TestCase):
    def test_inventory_covers_root_and_translations(self) -> None:
        relatives = {copy.relative_to(REPO_ROOT).as_posix() for copy in shipped_copies()}
        self.assertIn("scripts/session-catchup.py", relatives)
        self.assertIn("skills/planning-with-files/scripts/session-catchup.py", relatives)
        for lang in ("ar", "de", "es", "zh", "zht"):
            self.assertIn(f"skills/i18n/planning-with-files-{lang}/scripts/session-catchup.py", relatives)
        self.assertGreaterEqual(len(relatives), 18)

    def test_no_copy_keeps_suffix_matching(self) -> None:
        for copy in shipped_copies():
            text = copy.read_text(encoding="utf-8")
            with self.subTest(copy=copy.relative_to(REPO_ROOT).as_posix()):
                self.assertNotIn(".endswith(pf)", text)
                self.assertNotIn("'%task_plan.md'", text)
                self.assertNotIn("'%findings.md'", text)
                self.assertNotIn("'%progress.md'", text)

    def test_every_copy_matches_exact_basenames_only(self) -> None:
        for copy in shipped_copies():
            module = load_copy(copy)
            helper = getattr(module, "planning_file_from_path")
            with self.subTest(copy=copy.relative_to(REPO_ROOT).as_posix()):
                for lookalike in LOOKALIKES:
                    self.assertIsNone(helper(lookalike), lookalike)
                for path_value, expected in EXACT:
                    self.assertEqual(expected, helper(path_value), path_value)
                self.assertIsNone(helper(None))
                self.assertIsNone(helper(""))

    def test_failed_writes_keep_earlier_messages_in_metadata_and_replay(self) -> None:
        def assistant(*items):
            return {"type": "assistant", "message": {"content": items}}

        def write(use_id, name):
            return {"type": "tool_use", "name": "Write", "id": use_id, "input": {"file_path": name}}

        def failure(use_id):
            result = {"type": "tool_result", "tool_use_id": use_id, "is_error": True}
            return {"type": "user", "message": {"content": [result]}}

        rows = [
            assistant("stray", write("ok", "task_plan.md"), write("bad", "progress.md")),
            assistant({"type": "text", "text": "first"}, {"type": "text", "text": "second"}),
            assistant(write("middle", "findings.md")),
            assistant(write("last", "progress.md")),
            failure("middle"), failure("bad"), failure("last"),
            assistant("stray", {"type": "text", "text": "after"}),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            session = Path(tmp) / "session.jsonl"
            session.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
            for copy in shipped_copies():
                with self.subTest(copy=copy.relative_to(REPO_ROOT).as_posix()):
                    module = load_copy(copy)
                    if hasattr(module, "scan_for_planning_update"):
                        anchor = module.scan_for_planning_update(session)
                        replay = module.extract_messages_from_session(session, anchor[0])
                        count = len(module.extract_messages_from_session(session, anchor[0], counts_only=True))
                    else:
                        messages = module.parse_session_messages(session)
                        anchor = module.find_last_planning_update(messages)
                        replay = module.extract_messages_after(messages, anchor[0])
                        if hasattr(module, "metadata_count"):
                            count = module.metadata_count(session)
                        else:
                            count = len(module.extract_messages_after(messages, anchor[0], counts_only=True))
                    self.assertEqual((0, "task_plan.md"), anchor)
                    self.assertEqual(4, count)
                    self.assertEqual(count, len(replay))
                    self.assertEqual("first\nsecond", replay[0]["content"])
                    self.assertEqual("after", replay[-1]["content"])

    def test_root_plugin_scanner_ignores_later_lookalike_write(self) -> None:
        module = load_copy(REPO_ROOT / "scripts" / "session-catchup.py")

        def tool_use(file_path: str) -> str:
            return json.dumps(
                {
                    "type": "assistant",
                    "message": {
                        "content": [
                            {
                                "type": "tool_use",
                                "name": "Write",
                                "input": {"file_path": file_path},
                            }
                        ]
                    },
                }
            )

        lines = [
            json.dumps({"type": "user", "message": {"content": "start"}}),
            tool_use("/proj/task_plan.md"),
            json.dumps({"type": "assistant", "message": {"content": "later"}}),
            tool_use("/proj/draft_task_plan.md"),
            tool_use("/proj/notes/progress.md.bak"),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            session = Path(tmp) / "session.jsonl"
            session.write_text("\n".join(lines) + "\n", encoding="utf-8")
            self.assertEqual((1, "task_plan.md"), module.scan_for_planning_update(session))


if __name__ == "__main__":
    unittest.main()
