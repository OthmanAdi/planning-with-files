"""Verify the same consent boundary in every shipped transcript reader."""

import itertools
import json
import os
from pathlib import Path

import pytest

from test_session_catchup_copies_exact_basename import REPO_ROOT, load_copy, shipped_copies


@pytest.fixture(
    scope="module", params=shipped_copies(), ids=lambda p: p.relative_to(REPO_ROOT).as_posix()
)
def reader(request):
    return load_copy(request.param)


def test_metadata_does_not_prompt_an_agent_to_start_replay(reader, capsys):
    reader.emit_metadata_report("claude", 2)
    output = capsys.readouterr().out
    assert "--replay" not in output
    assert "===BEGIN-PWF-DATA" not in output


def test_conflicting_modes_fail_before_discovery(reader, monkeypatch, tmp_path, capsys):
    def forbidden(*args, **kwargs):
        pytest.fail("conflicting flags reached project or history discovery")

    modes = ("--no-history", "--metadata", "--replay")
    for first, last in itertools.permutations(modes, 2):
        with monkeypatch.context() as patch:
            patch.setattr(reader.sys, "argv", ["session-catchup.py", first, str(tmp_path), last])
            patch.setattr(Path, "exists", forbidden)
            for name in ("get_session_candidates", "detect_ide", "get_project_dir"):
                if hasattr(reader, name):
                    patch.setattr(reader, name, forbidden)
            with pytest.raises(SystemExit) as exc:
                reader.main()
            assert exc.value.code
        assert not capsys.readouterr().out


def test_only_recorded_absolute_paths_can_identify_a_project(reader, monkeypatch, tmp_path):
    """Run where '.', '~' and a relative sibling path would all match the project."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    project = str(tmp_path.resolve())
    transcript = tmp_path / "session.jsonl"
    invalid = [".", "~", "../" + tmp_path.name, None, {}, "", project + "\0"]
    if os.name == "nt":
        invalid.extend((tmp_path.drive + ".", project[2:], project[2:].replace("\\", "/")))
    for cwd in invalid:
        # A later matching record must not repair an invalid first identity.
        transcript.write_text(
            json.dumps({"cwd": cwd}) + "\n" + json.dumps({"cwd": project}) + "\n",
            encoding="utf-8",
        )
        kept, _ = reader.filter_sessions_by_cwd([transcript], project)
        assert not kept, cwd

        if hasattr(reader, "is_codex_project_session"):
            transcript.write_text(
                json.dumps({"type": "session_meta", "payload": {"cwd": cwd}}) + "\n"
                + json.dumps({"padding": "x" * 6000}) + "\n",
                encoding="utf-8",
            )
            assert not reader.is_codex_project_session(transcript, project), cwd


def test_same_project_alias_and_metadata_preamble_are_supported(reader, tmp_path):
    subdir = tmp_path / "child"
    subdir.mkdir()
    alias = str(subdir / "..")
    transcript = tmp_path / "session.jsonl"
    transcript.write_text(
        json.dumps({"type": "file-history-snapshot"}) + "\n"
        + json.dumps({"type": "user", "cwd": str(tmp_path)}) + "\n",
        encoding="utf-8",
    )
    kept, _ = reader.filter_sessions_by_cwd([transcript], alias)
    assert kept == [transcript]

    if hasattr(reader, "is_codex_project_session"):
        transcript.write_text(
            json.dumps({"type": "session_meta", "payload": {"cwd": str(tmp_path)}}) + "\n"
            + json.dumps({"padding": "x" * 6000}) + "\n",
            encoding="utf-8",
        )
        assert reader.is_codex_project_session(transcript, reader.normalize_for_compare(alias))
