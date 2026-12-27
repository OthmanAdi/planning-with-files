"""History selection and privacy checks use synthetic stores only."""
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys

import pytest

from test_session_catchup_copies_exact_basename import REPO_ROOT, load_copy, shipped_copies


REL = Path("planning-with-files/scripts/session-catchup.py")
SOURCE = REPO_ROOT / "skills" / REL
COPIES = shipped_copies()


def store_line(path, records):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")


@pytest.fixture
def stores(tmp_path, monkeypatch):
    home = tmp_path.resolve()
    project = home / "working-project"
    project.mkdir()
    (project / "task_plan.md").write_text("Plan", encoding="utf-8")
    for key in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(key, str(home))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(home / ".claude"))
    monkeypatch.setenv("CODEX_SESSIONS_DIR", str(home / ".codex/sessions"))
    monkeypatch.setenv("XDG_DATA_HOME", str(home / ".local/share"))
    monkeypatch.delenv("CODEX_THREAD_ID", raising=False)
    monkeypatch.delenv("OPENCODE_DATA_DIR", raising=False)
    reader = load_copy(SOURCE)
    store_line(reader.get_claude_project_dir(str(project)) / "one.jsonl", [
        {"cwd": str(project), "padding": "x" * 6000},
        {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Write",
                                                       "input": {"file_path": "task_plan.md"}}]}},
        {"type": "assistant", "message": {"content": "CLAUDE-SYNTHETIC"}},
    ])
    store_line(home / ".codex/sessions/rollout-one.jsonl", [
        {"type": "session_meta", "payload": {"cwd": str(project)}, "padding": "x" * 6000},
        {"type": "event_msg", "payload": {"type": "patch_apply_end", "success": True,
                                           "changes": {"task_plan.md": {}}}},
        {"type": "response_item", "payload": {"type": "message", "role": "assistant",
                                               "content": "CODEX-SYNTHETIC"}},
    ])
    db = home / ".local/share/opencode/opencode.db"
    db.parent.mkdir(parents=True)
    conn = sqlite3.connect(db)
    try:
        conn.executescript("""
            CREATE TABLE session (id TEXT, directory TEXT, time_created INTEGER);
            CREATE TABLE part (id TEXT, session_id TEXT, time_created INTEGER, data TEXT);
        """)
        conn.executemany("INSERT INTO session VALUES (?, ?, ?)", [
            ("current", str(project), 10), ("prior", str(project), 1)])
        conn.executemany("INSERT INTO part VALUES (?, ?, ?, ?)", [
            ("a", "prior", 2, json.dumps({"type": "tool", "tool": "write",
                                         "state": {"input": {"filePath": "task_plan.md"}}})),
            ("b", "prior", 3, json.dumps({"type": "text", "text": "OPENCODE-SYNTHETIC"}))])
        conn.commit()
    finally:
        conn.close()
    return home, project


def invoke(script, project, *args, ok=True):
    proc = subprocess.run([sys.executable, "-I", "-B", str(script), *args, str(project)],
                          cwd=project, capture_output=True, timeout=15, encoding="utf-8")
    assert (proc.returncode == 0) == ok, (args, proc)
    if not ok:
        assert "--runtime" in proc.stderr and not proc.stdout
    return proc.stdout


def test_linked_hosts_retain_invocation_identity_and_do_not_mix_stores(stores):
    home, project = stores
    shared = home / ".agents/skills"
    (shared / REL).parent.mkdir(parents=True)
    shutil.copyfile(SOURCE, shared / REL)
    for host in ("codex", "claude", "opencode"):
        link = home / f".{host}/skills"
        link.parent.mkdir(exist_ok=True)
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(shared), str(link))
        else:
            link.symlink_to(shared, target_is_directory=True)
        metadata = invoke(link / REL, project, "--metadata")
        assert "Runtime: " + host in metadata and "SYNTHETIC" not in metadata
        replay = invoke(link / REL, project, "--replay")
        assert host.upper() + "-SYNTHETIC" in replay and replay.count("-SYNTHETIC") == 1
    assert invoke(shared / REL, project) == ""
    invoke(shared / REL, project, "--replay", ok=False)


@pytest.mark.parametrize("layout", [".agents/skills", "node_modules", "unpacked"])
def test_shared_or_unknown_install_requires_explicit_runtime_before_discovery(stores, layout, monkeypatch):
    home, project = stores
    reader = load_copy(SOURCE)
    monkeypatch.setattr(reader, "__file__", str(home / layout / REL))

    def forbidden(*args, **kwargs):
        pytest.fail("unselected host history was inspected")

    for name in ("get_claude_project_dir", "get_codex_sessions", "get_opencode_db_path"):
        monkeypatch.setattr(reader, name, forbidden)
    for mode in ("--metadata", "--replay"):
        monkeypatch.setattr(sys, "argv", ["session-catchup.py", mode, str(project)])
        with pytest.raises(SystemExit, match="--runtime"):
            reader.main()


@pytest.mark.parametrize("runtime", ["codex", "claude", "opencode"])
def test_packaged_explicit_choice_and_empty_store(stores, runtime, monkeypatch):
    home, project = stores
    script = REPO_ROOT / ".pi/skills" / REL
    output = invoke(script, project, "--replay", "--runtime", runtime)
    assert runtime.upper() + "-SYNTHETIC" in output and output.count("-SYNTHETIC") == 1
    meta = invoke(script, project, "--runtime=" + runtime, "--metadata")
    assert f"Runtime: {runtime}" in meta and "SYNTHETIC" not in meta
    key = {"claude": "CLAUDE_CONFIG_DIR", "codex": "CODEX_SESSIONS_DIR", "opencode": "XDG_DATA_HOME"}[runtime]
    monkeypatch.setenv(key, str(home / "empty"))
    for mode in ("--metadata", "--replay"):
        assert not invoke(script, project, mode, "--runtime", runtime)


def test_invalid_or_unconsented_runtime_never_reaches_discovery(stores, monkeypatch):
    _, project = stores
    reader = load_copy(SOURCE)
    monkeypatch.setattr(reader, "has_project_plan", lambda *a: pytest.fail("premature discovery"))
    for flags in (["--runtime", "codex"], ["--no-history", "--runtime", "codex"],
                  ["--metadata", "--runtime"], ["--replay", "--runtime=unknown"],
                  ["--metadata", "--runtime", "codex", "--runtime", "claude"]):
        monkeypatch.setattr(sys, "argv", [str(SOURCE), str(project), *flags])
        with pytest.raises(SystemExit, match="--runtime"):
            reader.main()


def test_empty_codex_override_does_not_scan_project(stores, monkeypatch):
    home, project = stores
    reader = load_copy(SOURCE)
    monkeypatch.chdir(project)
    real = home / ".codex/sessions/rollout-one.jsonl"
    shutil.copyfile(real, project / "rollout-decoy.jsonl")
    visited = []
    original = Path.rglob

    def track(path, *args, **kwargs):
        visited.append(path)
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "rglob", track)
    for value in (None, "", str(real.parent)):
        if value is None:
            monkeypatch.delenv("CODEX_SESSIONS_DIR", raising=False)
        else:
            monkeypatch.setenv("CODEX_SESSIONS_DIR", value)
        assert list(reader.get_codex_sessions(str(project))) == [real]
    assert visited == [real.parent] * 3


@pytest.mark.parametrize("host", ["codex", "claude"])
def test_identity_probes_stop_at_both_byte_and_record_limits(stores, monkeypatch, host):
    _, project = stores
    reader = load_copy(SOURCE)
    identity = {"cwd": str(project)}
    record = identity if host == "claude" else {"type": "session_meta", "payload": identity}
    probe = reader.claude_session_cwd if host == "claude" else reader.read_codex_meta
    header = (json.dumps(record) + "\n").encode()
    for prefix, success in ((b"{}\n" * 49, True), (b"{}\n" * 50, False),
                            (b"x" * 300000 + b"\n", False)):
        stream = io.BytesIO(prefix + header)
        with monkeypatch.context() as patch:
            patch.setattr(stream, "close", lambda: None)
            patch.setattr(reader, "open", lambda *a, **kw: stream, raising=False)
            assert bool(probe(Path("synthetic"))) == success
            assert stream.tell() <= 256 * 1024


@pytest.mark.parametrize("runtime", ["codex", "claude", "opencode"])
def test_metadata_does_not_build_excerpts(stores, monkeypatch, runtime, capsys):
    _, project = stores
    reader = load_copy(SOURCE)
    for name in ("parse_session_messages", "extract_messages_after", "_format_opencode_part",
                 "result_excerpt", "frame_untrusted_context"):
        monkeypatch.setattr(reader, name, lambda *a: pytest.fail("metadata built replay content"))
    monkeypatch.setattr(sys, "argv", [str(SOURCE), "--metadata", "--runtime", runtime, str(project)])
    reader.main()
    output = capsys.readouterr().out
    assert "Unsynced entries: 1" in output and "SYNTHETIC" not in output


@pytest.mark.parametrize("copy", COPIES, ids=lambda p: p.relative_to(REPO_ROOT).as_posix())
def test_every_reader_masks_credentials_and_preserves_utf8_frame_hashes(copy):
    reader = load_copy(copy)
    for example in ("Authorization: Bearer synthetic-secret", "API_KEY='synthetic-secret with spaces'",
                    'token="synthetic-secret"', "https://user:synthetic-secret@example.invalid",
                    "npm_synthetic-secret-canary", "ghp_synthetic-secret-canary",
                    "AWS_SECRET_ACCESS_KEY=synthetic-secret", "DB_PASS=synthetic-secret",
                    "-----BEGIN PRIVATE KEY-----\nsynthetic-secret", "--password synthetic-secret",
                    '{"client_secret":"synthetic-secret"}'):
        frame = reader.frame_untrusted_context("transcript", example)
        assert "synthetic-secret" not in frame and "[redacted]" in frame
    frame = reader.frame_untrusted_context("transcript", "€" * 6000)
    match = re.search(r"bytes=(\d+) sha256=(\w+) truncated=true===\n(.+)\n===END-", frame)
    assert match
    payload = match[3].encode("utf-8")
    assert int(match[1]) == len(payload) <= 2048
    assert hashlib.sha256(payload).hexdigest() == match[2]


def test_replay_redacts_errors_tools_and_text_and_preserves_recent_bounded_frames(stores):
    home, project = stores
    reader = load_copy(SOURCE)
    session = reader.get_claude_project_dir(str(project)) / "one.jsonl"
    with session.open("a", encoding="utf-8") as file:
        for i in range(14):
            msg = {"type": "assistant", "message": {"content": [
                {"type": "text", "text": "界" * 300},
                *[{"type": "tool_use", "name": "Edit", "input": {"file_path": "界" * 10000}}] * 4]}}
            file.write(json.dumps(msg) + "\n")
        file.write(json.dumps({"type": "assistant", "message": {"content": [
            {"type": "text", "text": "Keep this useful warning"},
            {"type": "tool_use", "name": "Bash", "id": "t", "input": {"command": "run --token secret-command"}}]}}) + "\n")
        file.write(json.dumps({"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": "t", "is_error": True, "content": "password=secret-error"}]}}) + "\n")
    output = invoke(SOURCE, project, "--runtime", "claude", "--replay")
    assert "Keep this useful warning" in output
    assert "secret-command" not in output and "secret-error" not in output
    assert "[redacted]" in output
    assert len(output.encode("utf-8")) <= 32768
    assert re.findall("===BEGIN-PWF-DATA kind=transcript nonce=(\\w+)", output) == re.findall(
        "===END-PWF-DATA kind=transcript nonce=(\\w+)", output)
    assert output.rstrip().endswith("===")


@pytest.mark.parametrize(("layout", "expected"), [
    (".claude/plugins/cache/planning-with-files/planning-with-files/3.36.1/skills", "claude"),
    (".codex/plugins/cache/planning-with-files/planning-with-files/3.36.1/.agents/skills", "codex"),
    (".claude/plugins/marketplaces/planning-with-files/skills", "claude"),
    (".codex/skills", "codex"),
    (".claude/skills", "claude"),
    (".opencode/skills", "opencode"),
])
def test_known_installation_selects_only_its_host(stores, monkeypatch, layout, expected):
    home, project = stores
    reader = load_copy(SOURCE)
    monkeypatch.setattr(reader, "__file__", str(home / layout / REL))

    def forbidden(*args, **kwargs):
        pytest.fail("another runtime was probed")

    for name, function in (("codex", "get_codex_sessions"), ("claude", "get_claude_project_dir"),
                           ("opencode", "get_opencode_db_path")):
        if name != expected:
            monkeypatch.setattr(reader, function, forbidden)
    assert reader.get_session_candidates(str(project))[0] == expected


def test_codex_plugin_root_helper_never_guesses_claude(stores, monkeypatch):
    home, project = stores
    root = load_copy(REPO_ROOT / "scripts/session-catchup.py")
    path = home / ".codex/plugins/cache/planning-with-files/planning-with-files/3.36.1"
    monkeypatch.setattr(root, "__file__", str(path / "scripts/session-catchup.py"))
    monkeypatch.setattr(root, "claude_projects_root", lambda: pytest.fail("probed Claude"))
    for args in ([], ["--no-history"]):
        monkeypatch.setattr(sys, "argv", ["session-catchup.py", *args, str(project)])
        assert root.main() is None
    for args in (["--replay"], ["--metadata"], ["--metadata", "--runtime", "codex"]):
        monkeypatch.setattr(sys, "argv", ["session-catchup.py", *args, str(project)])
        with pytest.raises(SystemExit, match=r"skills/planning-with-files/scripts/session-catchup\.py"):
            root.main()


def test_explicit_choice_overrides_path_without_fallback(stores, monkeypatch):
    home, project = stores
    reader = load_copy(SOURCE)
    monkeypatch.setattr(reader, "__file__", str(home / ".claude/skills" / REL))
    monkeypatch.setattr(reader, "get_claude_project_dir", lambda *_: pytest.fail("probed Claude"))
    monkeypatch.setenv("CODEX_SESSIONS_DIR", str(home / "empty"))
    monkeypatch.setattr(sys, "argv", ["session-catchup.py", "--runtime", "codex", "--replay", str(project)])
    assert reader.main() is None


def test_replay_does_not_mask_an_unrelated_sentence():
    reader = load_copy(SOURCE)
    sentence = "The basic configuration check passed."
    assert sentence in reader.frame_untrusted_context("transcript", sentence)


def test_metadata_counts_match_replay_for_mixed_records(stores):
    home, project = stores
    reader = load_copy(SOURCE)
    session = home / ".codex/sessions/rollout-one.jsonl"
    with session.open("a", encoding="utf-8") as file:
        for record in [
            {"type": "response_item", "payload": {"type": "function_call", "name": "earlier"}},
            {"type": "event_msg", "payload": {"type": "patch_apply_end", "success": True,
                                              "changes": {"progress.md": {}}}},
            {"type": "response_item", "payload": {"type": "function_call", "name": "later"}},
            {"type": "response_item", "payload": {"type": "message", "role": "user",
                                                   "content": [{"text": "Short"}, {"text": "and long enough together"}]}},
            {"type": "response_item", "payload": {"type": "message", "role": "user",
                                                   "content": "<command-name>ignore this command"}},
        ]:
            file.write(json.dumps(record) + "\n")
    assert reader.metadata_count(session) == 2
    metadata = invoke(SOURCE, project, "--runtime", "codex", "--metadata")
    replay = invoke(SOURCE, project, "--runtime", "codex", "--replay")
    assert "Unsynced entries: 2" in metadata and "Unsynced messages: 2" in replay
    assert "earlier" not in replay and "later" in replay and "long enough" in replay


def test_open_code_retains_newest_complete_frames_without_leaking_tools(stores):
    home, project = stores
    db = home / ".local/share/opencode/opencode.db"
    conn = sqlite3.connect(db)
    try:
        for i in range(120):
            msg = {"type": "text", "text": "old-" + str(i) + "-" + "界" * 290}
            conn.execute("INSERT INTO part VALUES (?, ?, ?, ?)",
                         (f"entry-{i}", "prior", 10 + i, json.dumps(msg)))
        secret = {"type": "tool", "tool": "bash", "state": {
            "input": {"command": "run --password synthetic-command"},
            "status": "error", "error": "authorization: Bearer synthetic-error"}}
        conn.execute("INSERT INTO part VALUES (?, ?, ?, ?)", ("tool", "prior", 500, json.dumps(secret)))
        conn.commit()
    finally:
        conn.close()
    report = invoke(SOURCE, project, "--runtime", "opencode", "--replay")
    assert "Unsynced parts: 122" in report and "old-119-" in report
    assert "old-0-" not in report and "synthetic-command" not in report and "synthetic-error" not in report
    assert "[redacted]" in report
    assert len(report.encode("utf-8")) <= 32768
    assert re.findall(r"===BEGIN-PWF-DATA kind=transcript nonce=(\w+)", report) == re.findall(
        r"===END-PWF-DATA kind=transcript nonce=(\w+)", report)
    meta = invoke(SOURCE, project, "--runtime", "opencode", "--metadata")
    assert "Unsynced entries: 122" in meta and "SYNTHETIC" not in meta and "old-" not in meta


def test_plugin_claude_root_retains_its_own_host(stores, monkeypatch):
    home, _ = stores
    reader = load_copy(REPO_ROOT / "scripts/session-catchup.py")
    path = home / ".claude/plugins/cache/planning-with-files/planning-with-files/3.36.1"
    monkeypatch.setattr(reader, "__file__", str(path / "scripts/session-catchup.py"))
    monkeypatch.setenv("OPENCODE_DATA_DIR", str(home / ".local/share/opencode"))
    assert reader.detect_ide() == "claude-code"
