"""Tests for the OpenCode SQLite session catchup path (v2.38.0).

Builds a minimal SQLite DB matching the sst/opencode dev schema
(session, part with JSON `data` column), points the script at it, and
verifies the catchup output picks up the most recent planning-file edit.

The schema reference is sst/opencode @ 2026-05-14:
  session (id, directory, time_created, ...)
  part    (id, session_id, message_id, time_created, data TEXT JSON)
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from io import StringIO
from pathlib import Path
from contextlib import redirect_stdout


REPO_ROOT = Path(__file__).resolve().parents[1]
# Prefer the canonical (skills/) copy — it is what users get via npx skills add.
SCRIPT_PATH = REPO_ROOT / "skills" / "planning-with-files" / "scripts" / "session-catchup.py"


def load_module():
    spec = importlib.util.spec_from_file_location("_pwf_session_catchup", SCRIPT_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class OpenCodeSchemaSeed:
    """Builds an opencode.db with two sessions for a given project directory."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.conn = sqlite3.connect(str(db_path))
        self._init_schema()

    def _init_schema(self) -> None:
        c = self.conn.cursor()
        c.executescript(
            """
            CREATE TABLE session (
                id TEXT PRIMARY KEY,
                project_id TEXT,
                directory TEXT NOT NULL,
                slug TEXT,
                title TEXT,
                version TEXT,
                workspace_id TEXT,
                agent TEXT,
                model TEXT,
                time_created INTEGER,
                time_updated INTEGER,
                time_compacting INTEGER,
                time_archived INTEGER
            );
            CREATE TABLE part (
                id TEXT PRIMARY KEY,
                message_id TEXT,
                session_id TEXT NOT NULL,
                time_created INTEGER,
                time_updated INTEGER,
                data TEXT NOT NULL
            );
            """
        )
        self.conn.commit()

    def add_session(self, sid: str, directory: str, time_created: int) -> None:
        self.conn.execute(
            "INSERT INTO session (id, directory, time_created) VALUES (?, ?, ?)",
            (sid, directory, time_created),
        )
        self.conn.commit()

    def add_part(self, part_id: str, sid: str, time_created: int, data: dict) -> None:
        self.conn.execute(
            "INSERT INTO part (id, session_id, time_created, data) VALUES (?, ?, ?, ?)",
            (part_id, sid, time_created, json.dumps(data)),
        )
        self.conn.commit()

    def add_raw_part(self, part_id: str, sid: str, time_created: int, data: str) -> None:
        self.conn.execute(
            "INSERT INTO part (id, session_id, time_created, data) VALUES (?, ?, ?, ?)",
            (part_id, sid, time_created, data),
        )
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()


class OpenCodeCatchupTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="pwf-opencode-"))
        self.data_root = self.tmp / "data" / "opencode"
        self.data_root.mkdir(parents=True)
        self.db_path = self.data_root / "opencode.db"
        self.project_dir = self.tmp / "myproject"
        self.project_dir.mkdir()

        # Point the script at our fake xdg path.
        os.environ["XDG_DATA_HOME"] = str(self.tmp / "data")

        self.module = load_module()

        self.seed = OpenCodeSchemaSeed(self.db_path)
        project_abs = str(self.project_dir.resolve())
        # Older "previous" session that wrote to task_plan.md, then made a follow-up edit.
        self.seed.add_session("ses_old", project_abs, 1_000_000)
        self.seed.add_part(
            "prt_0",
            "ses_old",
            1_000_010,
            {
                "type": "tool",
                "tool": "write",
                "callID": "c0",
                "state": {"input": {"filePath": f"{project_abs}/task_plan.md", "content": "x"}},
            },
        )
        self.seed.add_part(
            "prt_1",
            "ses_old",
            1_000_020,
            {
                "type": "tool",
                "tool": "edit",
                "callID": "c1",
                "state": {"input": {"filePath": f"{project_abs}/src/lib.py"}},
            },
        )
        # Current (newest) session — gets skipped by the script.
        self.seed.add_session("ses_current", project_abs, 1_000_100)

    def tearDown(self) -> None:
        self.seed.close()
        os.environ.pop("XDG_DATA_HOME", None)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_db_path_resolves(self) -> None:
        resolved = self.module.get_opencode_db_path()
        self.assertEqual(resolved, self.db_path)

    def test_catchup_reports_unsynced_edits(self) -> None:
        buf = StringIO()
        with redirect_stdout(buf):
            self.module.opencode_catchup(str(self.project_dir), mode="replay")
        output = buf.getvalue()
        self.assertIn("SESSION CATCHUP DETECTED (IDE: opencode)", output)
        self.assertIn(self.module.safe_session_label("ses_old"), output)
        self.assertNotIn("ses_old", output)
        self.assertIn("Tool edit", output, "follow-up edit after plan write should appear in catchup")
        self.assertRegex(output.rstrip(), r"===END-PWF-DATA kind=transcript nonce=[0-9a-f]{24}===$")

    def test_malformed_tool_shapes_are_skipped_without_hiding_healthy_parts(self) -> None:
        self.seed.add_part(
            "prt_bad_state",
            "ses_old",
            1_000_012,
            {"type": "tool", "tool": "edit", "state": "broken"},
        )
        self.seed.add_part(
            "prt_bad_input",
            "ses_old",
            1_000_015,
            {
                "type": "tool",
                "tool": "edit",
                "state": {"input": "broken"},
            },
        )
        self.seed.add_raw_part("prt_null", "ses_old", 1_000_016, "null")
        self.seed.add_raw_part("prt_array", "ses_old", 1_000_017, "[]")
        self.seed.add_part(
            "prt_nonstring_tool", "ses_old", 1_000_018, {"type": "tool", "tool": 5}
        )
        self.seed.add_part(
            "prt_object_text", "ses_old", 1_000_019, {"type": "text", "text": {"a": 1}}
        )

        buf = StringIO()
        with redirect_stdout(buf):
            self.module.opencode_catchup(str(self.project_dir), mode="replay")

        self.assertIn("SESSION CATCHUP DETECTED (IDE: opencode)", buf.getvalue())
        self.assertIn("Tool edit", buf.getvalue())

    def test_invalid_json_part_is_skipped_without_hiding_healthy_parts(self) -> None:
        self.seed.add_raw_part("prt_bad_json", "ses_old", 1_000_005, "not json")

        buf = StringIO()
        with redirect_stdout(buf):
            self.module.opencode_catchup(str(self.project_dir), mode="replay")

        self.assertIn("SESSION CATCHUP DETECTED (IDE: opencode)", buf.getvalue())
        self.assertIn("Tool edit", buf.getvalue())

    def test_metadata_mode_excludes_session_tool_and_path_bytes(self) -> None:
        buf = StringIO()
        with redirect_stdout(buf):
            self.module.opencode_catchup(str(self.project_dir), mode="metadata")
        output = buf.getvalue()

        self.assertIn("SESSION CATCHUP AVAILABLE", output)
        self.assertIn("Unsynced entries: 1", output)
        for leaked in ("ses_old", "Tool edit", "src/lib.py", str(self.project_dir)):
            self.assertNotIn(leaked, output)
        self.assertNotIn("BEGIN-PWF-DATA", output)

    def test_catchup_silent_when_no_plan_edit(self) -> None:
        # Replace DB with one that has no planning-file edits.
        self.seed.close()
        self.db_path.unlink()
        self.seed = OpenCodeSchemaSeed(self.db_path)
        project_abs = str(self.project_dir.resolve())
        self.seed.add_session("ses_a", project_abs, 1_000_000)
        self.seed.add_part(
            "prt_x",
            "ses_a",
            1_000_010,
            {"type": "tool", "tool": "edit", "state": {"input": {"filePath": "unrelated.py"}}},
        )
        self.seed.add_session("ses_b", project_abs, 1_000_100)

        buf = StringIO()
        with redirect_stdout(buf):
            self.module.opencode_catchup(str(self.project_dir), mode="metadata")
        self.assertEqual("", buf.getvalue().strip())

    def test_lookalike_planning_filename_does_not_anchor_catchup(self) -> None:
        self.seed.close()
        self.db_path.unlink()
        self.seed = OpenCodeSchemaSeed(self.db_path)
        project_abs = str(self.project_dir.resolve())
        self.seed.add_session("ses_a", project_abs, 1_000_000)
        self.seed.add_part(
            "prt_x",
            "ses_a",
            1_000_010,
            {
                "type": "tool",
                "tool": "write",
                "state": {
                    "input": {"filePath": f"{project_abs}/draft_task_plan.md"}
                },
            },
        )
        # A later part makes the case discriminating: suffix matching would
        # anchor on the lookalike and report this part as unsynced context.
        self.seed.add_part(
            "prt_y",
            "ses_a",
            1_000_020,
            {
                "type": "tool",
                "tool": "edit",
                "state": {"input": {"filePath": "src/after.py"}},
            },
        )
        self.seed.add_session("ses_b", project_abs, 1_000_100)

        buf = StringIO()
        with redirect_stdout(buf):
            self.module.opencode_catchup(str(self.project_dir), mode="metadata")
        self.assertEqual("", buf.getvalue().strip())

    def test_windows_separator_planning_path_anchors_catchup(self) -> None:
        self.seed.close()
        self.db_path.unlink()
        self.seed = OpenCodeSchemaSeed(self.db_path)
        project_abs = str(self.project_dir.resolve())
        windows_plan = project_abs.replace("/", chr(92)) + chr(92) + "progress.md"
        self.seed.add_session("ses_a", project_abs, 1_000_000)
        self.seed.add_part(
            "prt_x",
            "ses_a",
            1_000_010,
            {
                "type": "tool",
                "tool": "edit",
                "state": {"input": {"filePath": windows_plan}},
            },
        )
        self.seed.add_part(
            "prt_y",
            "ses_a",
            1_000_020,
            {
                "type": "tool",
                "tool": "edit",
                "state": {"input": {"filePath": "src/after.py"}},
            },
        )
        self.seed.add_session("ses_b", project_abs, 1_000_100)

        buf = StringIO()
        with redirect_stdout(buf):
            self.module.opencode_catchup(str(self.project_dir), mode="metadata")
        self.assertIn("SESSION CATCHUP AVAILABLE", buf.getvalue())
    def test_catchup_silent_when_db_missing(self) -> None:
        os.environ["XDG_DATA_HOME"] = str(self.tmp / "nonexistent")
        # Reload module to pick up the new env path.
        mod = load_module()
        buf = StringIO()
        with redirect_stdout(buf):
            mod.opencode_catchup(str(self.project_dir), mode="metadata")
        self.assertEqual("", buf.getvalue().strip())

    def test_no_history_mode_does_not_resolve_or_open_database(self) -> None:
        original = self.module.get_opencode_db_path

        def forbidden():
            raise AssertionError("OpenCode session database was inspected")

        self.module.get_opencode_db_path = forbidden
        try:
            buf = StringIO()
            with redirect_stdout(buf):
                self.module.opencode_catchup(
                    str(self.project_dir), mode="no-history"
                )
            self.assertEqual("", buf.getvalue())
        finally:
            self.module.get_opencode_db_path = original

    def test_malformed_parts_do_not_hide_the_next_replay_entry(self) -> None:
        from test_session_catchup_copies_exact_basename import load_copy, shipped_copies

        invalid = [
            None, [], {"type": "tool", "tool": 5}, {"type": "text", "text": {"a": 1}},
            {"type": "tool", "tool": "bash", "state": {"input": {"command": {"x": 1}}}},
        ]
        for index, value in enumerate(invalid):
            self.seed.add_raw_part(f"bad_{index}", "ses_old", 1_000_021 + index, json.dumps(value))
        self.seed.add_part("valid", "ses_old", 1_000_030, {"type": "text", "text": "Still here \u4e01"})
        for copy in shipped_copies():
            reader = load_copy(copy)
            if not hasattr(reader, "_format_opencode_part"):
                continue
            with self.subTest(copy=copy.relative_to(REPO_ROOT).as_posix()):
                buf = StringIO()
                with redirect_stdout(buf):
                    reader.opencode_catchup(str(self.project_dir), mode="replay")
                self.assertIn("Still here \u4e01", buf.getvalue())

    def test_opencode_copy_replays_utf8_on_cp1252_stdout(self) -> None:
        # Windows gives Python a cp1252 stdout under a pipe.
        text = "Preserve the project label \u4e01 in the output."
        self.seed.add_part("prt_2", "ses_old", 1_000_030, {"type": "text", "text": text})
        (self.project_dir / "task_plan.md").write_text("# Task Plan\n", encoding="utf-8")
        script = REPO_ROOT / ".opencode" / "skills" / "planning-with-files" / "scripts" / "session-catchup.py"
        env = dict(os.environ, PYTHONIOENCODING="cp1252:strict")
        result = subprocess.run(
            [sys.executable, str(script), "--replay", str(self.project_dir)],
            env=env, capture_output=True, timeout=20,
        )
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn(text, result.stdout.decode("utf-8"))

    def test_same_timestamp_parts_after_anchor_are_included(self) -> None:
        """Parts sharing the planning update's time_created with id > anchor_id must not drop."""
        from test_session_catchup_copies_exact_basename import load_copy, shipped_copies

        self.seed.close()
        self.db_path.unlink()
        self.seed = OpenCodeSchemaSeed(self.db_path)
        project_abs = str(self.project_dir.resolve())
        self.seed.add_session("ses_same_ts", project_abs, 1_000_000)
        self.seed.add_part(
            "prt_a",
            "ses_same_ts",
            1_000_010,
            {"type": "text", "text": "Earlier part before anchor"},
        )
        self.seed.add_part(
            "prt_b",
            "ses_same_ts",
            1_000_010,
            {
                "type": "tool",
                "tool": "write",
                "callID": "c_plan",
                "state": {"input": {"filePath": f"{project_abs}/task_plan.md", "content": "x"}},
            },
        )
        self.seed.add_part(
            "prt_c",
            "ses_same_ts",
            1_000_010,
            {"type": "text", "text": "Same-timestamp follow-up note"},
        )
        self.seed.add_session("ses_current", project_abs, 1_000_100)

        checked = 0
        for copy in shipped_copies():
            reader = load_copy(copy)
            if not hasattr(reader, "opencode_catchup"):
                continue
            checked += 1
            with self.subTest(copy=copy.relative_to(REPO_ROOT).as_posix()):
                meta_buf = StringIO()
                with redirect_stdout(meta_buf):
                    reader.opencode_catchup(str(self.project_dir), mode="metadata")
                meta_out = meta_buf.getvalue()
                self.assertTrue(
                    "Unsynced entries: 1" in meta_out or "未同步条目数：1" in meta_out,
                    f"unexpected metadata output: {meta_out!r}",
                )

                replay_buf = StringIO()
                with redirect_stdout(replay_buf):
                    reader.opencode_catchup(str(self.project_dir), mode="replay")
                replay_out = replay_buf.getvalue()
                self.assertIn("Same-timestamp follow-up note", replay_out)
                self.assertNotIn("Earlier part before anchor", replay_out)
        self.assertGreaterEqual(checked, 12)

    def test_failed_and_incomplete_planning_writes_do_not_anchor_catchup(self) -> None:
        """Error, pending, and running OpenCode planning writes must not replace an earlier anchor."""
        from test_session_catchup_copies_exact_basename import load_copy, shipped_copies

        self.seed.close()
        self.db_path.unlink()
        self.seed = OpenCodeSchemaSeed(self.db_path)
        project_abs = str(self.project_dir.resolve())
        self.seed.add_session("ses_prev", project_abs, 1_000_000)
        self.seed.add_part(
            "prt_0",
            "ses_prev",
            1_000_010,
            {
                "type": "tool",
                "tool": "write",
                "callID": "c0",
                "state": {
                    "status": "completed",
                    "input": {"filePath": f"{project_abs}/task_plan.md", "content": "x"},
                },
            },
        )
        self.seed.add_part(
            "prt_1",
            "ses_prev",
            1_000_020,
            {
                "type": "tool",
                "tool": "edit",
                "callID": "c1",
                "state": {
                    "status": "completed",
                    "input": {"filePath": f"{project_abs}/src/lib.py"},
                },
            },
        )
        self.seed.add_part(
            "prt_2",
            "ses_prev",
            1_000_030,
            {
                "type": "tool",
                "tool": "edit",
                "callID": "c2",
                "state": {
                    "status": "error",
                    "error": "oldString not found",
                    "input": {"filePath": f"{project_abs}/task_plan.md"},
                },
            },
        )
        self.seed.add_part(
            "prt_3",
            "ses_prev",
            1_000_035,
            {
                "type": "tool",
                "tool": "patch",
                "callID": "c3",
                "state": {
                    "status": "running",
                    "input": {"filePath": f"{project_abs}/progress.md"},
                },
            },
        )
        self.seed.add_part(
            "prt_4",
            "ses_prev",
            1_000_036,
            {
                "type": "tool",
                "tool": "write",
                "callID": "c4",
                "state": {
                    "status": "pending",
                    "input": {"filePath": f"{project_abs}/findings.md"},
                },
            },
        )
        self.seed.add_part(
            "prt_5",
            "ses_prev",
            1_000_040,
            {"type": "text", "text": "Still need to update plan"},
        )
        self.seed.add_session("ses_current", project_abs, 1_000_100)

        checked = 0
        for copy in shipped_copies():
            reader = load_copy(copy)
            if not hasattr(reader, "opencode_catchup"):
                continue
            checked += 1
            with self.subTest(copy=copy.relative_to(REPO_ROOT).as_posix()):
                meta_buf = StringIO()
                with redirect_stdout(meta_buf):
                    reader.opencode_catchup(str(self.project_dir), mode="metadata")
                meta_out = meta_buf.getvalue()
                self.assertTrue(
                    "Unsynced entries: 5" in meta_out or "未同步条目数：5" in meta_out,
                    f"unexpected metadata output: {meta_out!r}",
                )

                replay_buf = StringIO()
                with redirect_stdout(replay_buf):
                    reader.opencode_catchup(str(self.project_dir), mode="replay")
                replay_out = replay_buf.getvalue()
                self.assertIn("src/lib.py", replay_out)
                self.assertIn("Still need to update plan", replay_out)
                if hasattr(reader, "_opencode_state_annotation"):
                    self.assertIn("-> FAILED (oldString not found)", replay_out)
        self.assertGreaterEqual(checked, 12)

    def test_only_failed_planning_write_produces_no_catchup(self) -> None:
        """A session with only failed planning writes must not produce an anchor."""
        from test_session_catchup_copies_exact_basename import load_copy, shipped_copies

        self.seed.close()
        self.db_path.unlink()
        self.seed = OpenCodeSchemaSeed(self.db_path)
        project_abs = str(self.project_dir.resolve())
        self.seed.add_session("ses_failed_only", project_abs, 1_000_000)
        self.seed.add_part(
            "prt_0",
            "ses_failed_only",
            1_000_010,
            {
                "type": "tool",
                "tool": "write",
                "callID": "c0",
                "state": {
                    "status": "error",
                    "error": "permission denied",
                    "input": {"filePath": f"{project_abs}/task_plan.md"},
                },
            },
        )
        self.seed.add_part(
            "prt_1",
            "ses_failed_only",
            1_000_020,
            {"type": "text", "text": "Work after failed planning write"},
        )
        self.seed.add_session("ses_current", project_abs, 1_000_100)

        checked = 0
        for copy in shipped_copies():
            reader = load_copy(copy)
            if not hasattr(reader, "opencode_catchup"):
                continue
            checked += 1
            with self.subTest(copy=copy.relative_to(REPO_ROOT).as_posix()):
                for mode in ("metadata", "replay"):
                    buf = StringIO()
                    with redirect_stdout(buf):
                        reader.opencode_catchup(str(self.project_dir), mode=mode)
                    self.assertEqual("", buf.getvalue().strip())
        self.assertGreaterEqual(checked, 12)

    def test_failed_planning_write_falls_back_to_earlier_session_anchor(self) -> None:
        """If a newer session only has a failed planning write, anchor on the older completed write."""
        from test_session_catchup_copies_exact_basename import load_copy, shipped_copies

        self.seed.close()
        self.db_path.unlink()
        self.seed = OpenCodeSchemaSeed(self.db_path)
        project_abs = str(self.project_dir.resolve())
        self.seed.add_session("ses_older", project_abs, 1_000_000)
        self.seed.add_part(
            "prt_old_plan",
            "ses_older",
            1_000_010,
            {
                "type": "tool",
                "tool": "write",
                "state": {
                    "status": "completed",
                    "input": {"filePath": f"{project_abs}/task_plan.md"},
                },
            },
        )
        self.seed.add_part(
            "prt_old_work",
            "ses_older",
            1_000_020,
            {"type": "text", "text": "Unsynced work from older session"},
        )
        self.seed.add_session("ses_newer_failed", project_abs, 1_000_050)
        self.seed.add_part(
            "prt_new_failed_plan",
            "ses_newer_failed",
            1_000_060,
            {
                "type": "tool",
                "tool": "edit",
                "state": {
                    "status": "error",
                    "error": "conflict",
                    "input": {"filePath": f"{project_abs}/task_plan.md"},
                },
            },
        )
        self.seed.add_session("ses_current", project_abs, 1_000_100)

        checked = 0
        for copy in shipped_copies():
            reader = load_copy(copy)
            if not hasattr(reader, "opencode_catchup"):
                continue
            checked += 1
            with self.subTest(copy=copy.relative_to(REPO_ROOT).as_posix()):
                meta_buf = StringIO()
                with redirect_stdout(meta_buf):
                    reader.opencode_catchup(str(self.project_dir), mode="metadata")
                meta_out = meta_buf.getvalue()
                self.assertTrue(
                    "Unsynced entries: 2" in meta_out or "未同步条目数：2" in meta_out,
                    f"unexpected metadata output: {meta_out!r}",
                )

                replay_buf = StringIO()
                with redirect_stdout(replay_buf):
                    reader.opencode_catchup(str(self.project_dir), mode="replay")
                self.assertIn("Unsynced work from older session", replay_buf.getvalue())
        self.assertGreaterEqual(checked, 12)


if __name__ == "__main__":
    unittest.main()
