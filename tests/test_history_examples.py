"""Check the documented history flags without executing instructions from Markdown."""
import json
import os
import re
import sys

import pytest

from test_history_privacy import SOURCE, stores
from test_session_catchup_copies_exact_basename import REPO_ROOT, load_copy


MULTI = {"codebuddy", "continue", "cursor", "factory", "gemini", "adal"}
DEDICATED = {"codex": "codex", "opencode": "opencode", "hermes": "claude", "mastracode": "claude"}


def examples(path):
    body = path.read_text(encoding="utf-8")
    commands = [
        line for block in re.findall(r"^```(?:bash|powershell)\n(.*?)^```", body, re.M | re.S)
        for line in block.splitlines() if "session-catchup.py" in line and "--metadata" in line
    ]
    assert commands, path
    return commands


@pytest.mark.parametrize("host", sorted(MULTI | set(DEDICATED)))
def test_host_examples_select_only_requested_history(stores, host, monkeypatch, capsys):
    home, project = stores
    folder = REPO_ROOT / f".{host}/skills/planning-with-files"
    doc = REPO_ROOT / "docs/adal.md" if host == "adal" else folder / "SKILL.md"
    script = SOURCE if host == "adal" else folder / "scripts/session-catchup.py"
    commands = examples(doc)
    for line in commands:
        assert line.count("--runtime") == line.count("--metadata") == 1, line
        assert "--replay" not in line
        if host in MULTI:
            assert '--runtime "$history_source"' in line, line
        else:
            assert f'--runtime {DEDICATED[host]} ' in line, line
    if host == "opencode":
        block = doc.read_text(encoding="utf-8").split("### Optional history")[1].split("## OpenCode Notes")[0]
        assert ".claude" not in block
        assert ".agents/skills/planning-with-files" in block
        script = REPO_ROOT / ".agents/skills/planning-with-files/scripts/session-catchup.py"

    # The Hermes adapter skips the current Claude session before examining older ones.
    reader = load_copy(script)
    if host == "hermes":
        current = reader.get_project_dir_claude(str(project)) / "current.jsonl"
        current.write_text('{"cwd":' + json.dumps(str(project)) + '}\n', encoding="utf-8")
        os.utime(current, (2_000_000_000, 2_000_000_000))
    # Feed only known arguments to the shipped reader. The test never executes shell examples.
    choices = ("codex", "opencode", "claude") if host in MULTI else (DEDICATED[host],)
    if host in MULTI:
        monkeypatch.setattr(sys, "argv", [str(script), "--metadata", "--runtime", "", str(project)])
        with pytest.raises(SystemExit, match="--runtime"):
            reader.main()
        assert not capsys.readouterr().out
    for choice in choices:
        monkeypatch.setattr(sys, "argv", [str(script), "--metadata", "--runtime", choice, str(project)])
        reader.main()
        report = capsys.readouterr().out
        assert f"Runtime: {choice}" in report and "Unsynced entries: 1" in report
        assert "SYNTHETIC" not in report


@pytest.mark.parametrize("language", ["ar", "de", "es", "zh", "zht"])
def test_translated_metadata_examples_do_not_also_run_replay(stores, language, monkeypatch, capsys):
    _, project = stores
    folder = REPO_ROOT / "skills/i18n" / f"planning-with-files-{language}"
    for line in examples(folder / "SKILL.md"):
        assert "--runtime claude " in line
    blocks = (folder / "SKILL.md").read_text(encoding="utf-8").split("```")[1::2]
    for block in blocks:
        if "--metadata" in block:
            assert not any("--replay" in line for line in block.splitlines() if not line.lstrip().startswith("#"))
    script = folder / "scripts/session-catchup.py"
    reader = load_copy(script)
    for runtime in ("claude", "codex"):
        monkeypatch.setattr(sys, "argv", [str(script), "--metadata", "--runtime", runtime, str(project)])
        reader.main()
        report = capsys.readouterr().out
        assert runtime in report and "SYNTHETIC" not in report
        monkeypatch.setattr(sys, "argv", [str(script), "--replay", "--runtime", runtime, str(project)])
        reader.main()
        report = capsys.readouterr().out
        assert runtime.upper() + "-SYNTHETIC" in report and report.count("-SYNTHETIC") == 1
