"""The plugin's Stop must answer the same through hooks/claude-stop.py and the
shell chain: same JSON and same gate counters after every stop (issue #378)."""

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[1]
SH = shutil.which("sh")
CASES = json.loads((ROOT / "tests/fixtures/phase-counts/cases.json").read_text(encoding="utf-8"))
ROUTES = {"python": None, "shell": "0"}
PLAN = """# Plan
### Phase 1: Build "it" \\ now
- **Status:** in_progress
- [ ] compile
### Phase 2: Test
- **Status:** pending
"""

pytestmark = pytest.mark.skipif(not SH, reason="Claude plugin uses POSIX sh")


class Hook:
    def __init__(self, base):
        self.base = base
        self.plugin = base / "plugin cache"
        shutil.copytree(ROOT / "hooks", self.plugin / "hooks", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(ROOT / "scripts", self.plugin / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
        self.env = {key: value for key, value in os.environ.items()
                    if not key.startswith("PWF_") and key not in ("PLAN_ID", "PLANNING_DISABLED", "PYTHON_BIN")}
        self.env.update(CLAUDE_PLUGIN_ROOT=str(self.plugin), HOME=str(base / "home"), PYTHON_BIN=sys.executable)

    def project(self, name, files):
        root = self.base / name
        root.mkdir()
        for path, text in files.items():
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_bytes(text.encode("utf-8"))
        return root

    def stop(self, project, route="python", active=False, **extra):
        env = dict(self.env, **extra)
        if ROUTES[route] is not None:
            env["PWF_FAST_PATH"] = ROUTES[route]
        result = subprocess.run(
            [SH, str(self.plugin / "hooks/claude-hook.sh"), "stop"], cwd=project, env=env,
            input=json.dumps({"stop_hook_active": active}).encode(), capture_output=True, timeout=60)
        assert result.returncode == 0 and not result.stderr, result
        # BSD sed adds a newline that the shell gate turns into a space here.
        return result.stdout.replace(b" ' ", b"' ")

    def both(self, files, actives, name="project", **extra):
        """Run the same stops on two equal projects, comparing after each one."""
        projects = {route: self.project(name + " " + route, files) for route in ROUTES}
        history = []
        for active in actives:
            seen = {route: (self.stop(project, route, active, **extra), snapshot(project))
                    for route, project in projects.items()}
            assert seen["python"] == seen["shell"]
            output, state = seen["python"]
            history.append((json.loads(output) if output else None, state))
        return history

    def break_shell(self):
        (self.plugin / "scripts/gate-stop.sh").write_bytes(b"#!/bin/sh\necho SHELL_RAN\n")


@pytest.fixture
def hook(tmp_path):
    return Hook(tmp_path)


def snapshot(project):
    return {path.relative_to(project).as_posix(): path.read_bytes()
            for path in project.rglob("*") if path.is_file()}


def blocked(answer):
    return bool(answer) and answer.get("decision") == "block"


def test_second_stop_with_active_hook_leaves_the_counter_at_zero(hook):
    history = hook.both({"task_plan.md": PLAN, ".mode": "gate\n", ".stop_blocks": "0\n"}, [True, True])
    for answer, state in history:
        assert not blocked(answer)
        assert state[".stop_blocks"] == b"0\n"
        assert set(state) == {"task_plan.md", ".mode", ".stop_blocks"}


def test_second_stop_without_progress_is_allowed(hook):
    (first, after_first), (second, after_second) = hook.both(
        {"task_plan.md": PLAN, ".mode": "gate\n"}, [False, False])
    assert blocked(first) and "gate block 1/20" in first["reason"]
    assert 'Build "it" \\ now' in first["reason"]
    assert after_first[".stop_blocks"] == b"1\n"
    assert "no progress since last gate block" in second["systemMessage"]
    assert after_second == after_first


@pytest.mark.parametrize("files, extra, expected", [
    ({".stop_blocks": "1", ".gate_last_progress": "0|1|0|0"}, {}, False),
    ({".stop_blocks": "1", ".gate_last_progress": "0|1|0|0", "progress.md": "a\nb"}, {}, True),
    ({".stop_blocks": "1", ".gate_last_progress": "0|1|0|0", "ledger-w.jsonl": "{}\n"}, {}, True),
    ({".stop_blocks": "1", ".gate_last_ledger": "0\r\n"}, {}, False),
    ({".stop_blocks": "007\r\n", ".gate_last_progress": "0|0|0|0"}, {}, True),
    ({".stop_blocks": "2"}, {"PWF_GATE_CAP": "2"}, False),
    ({}, {"PWF_GATE_CAP": "0"}, False),
    ({}, {"PWF_GATE_CAP": "many"}, True),
    ({}, {"PWF_GATE_CAP": "9" * 4500}, True),
    ({".stop_blocks": "0" * 4400 + "1", ".gate_last_progress": "0|1|0|2"}, {}, True),
    ({".gate_last_progress": "outcomes|" + "9" * 4500 + "|0"}, {"PWF_GATE_PROGRESS": "outcomes"}, True),
    ({".stop_blocks": "20", ".gate_last_complete": "1"}, {}, False),
    ({".stop_blocks": "99999999999999999999"}, {}, False),
    ({".stop_blocks/keep": ""}, {}, False),
    ({}, {"PWF_GATE_PROGRESS": "outcomes"}, True),
    ({".stop_blocks": "1", ".gate_last_progress": "0|1|0|0"}, {"PWF_GATE_PROGRESS": "outcomes"}, False),
    ({".pwf-verification.json": "{}"}, {"PWF_GATE_PROGRESS": "outcomes"}, False),
])
def test_gate_state_matches(hook, files, extra, expected):
    history = hook.both(dict({"task_plan.md": PLAN, ".mode": "gate"}, **files), [False, False], **extra)
    assert blocked(history[0][0]) == expected


def test_finished_phase_earns_a_new_budget_on_both_routes(hook):
    done = PLAN.replace("in_progress", "complete").replace("[ ]", "[x]").replace("pending", "in_progress")
    (answer, state), = hook.both(
        {"task_plan.md": done, ".mode": "gate", ".stop_blocks": "20", ".gate_last_complete": "0"}, [False])
    assert "gate block 1/20" in answer["reason"]
    assert state[".stop_blocks"] == b"1\n" and state[".gate_last_complete"] == b"1\n"


def test_phase_fixtures_match(hook):
    with ThreadPoolExecutor(4) as pool:
        runs = [pool.submit(hook.both, {"task_plan.md": case["plan"], ".mode": "gate"}, [False], name=case["name"])
                for case in CASES]
    for run in runs:
        run.result()


@pytest.mark.parametrize("files, extra", [
    ({".planning/a/task_plan.md": PLAN, ".mode": "gate"}, {}),
    ({".planning/a/task_plan.md": PLAN, ".planning/a/.mode": "gate", "task_plan.md": PLAN}, {"PLAN_ID": "a"}),
    ({".planning/a/task_plan.md": PLAN, ".planning/b/task_plan.md": PLAN, ".mode": "gate"}, {}),
    ({".planning/sessions/x": "", "task_plan.md": PLAN, ".mode": "gate"}, {}),
    ({"task_plan.md": PLAN, ".mode": "gate"}, {"PLAN_ID": "typo"}),
    ({"task_plan.md": PLAN, ".mode": "gate"}, {"PWF_PLAN_ROOT": "relative"}),
    ({"notes.md": ""}, {}),
])
def test_plan_selection_matches(hook, files, extra):
    hook.both(files, [False], **extra)


def test_pinned_root_plan_matches(hook):
    elsewhere = hook.project("elsewhere", {})
    for route in ROUTES:
        pinned = hook.project("pinned " + route, {"task_plan.md": PLAN, ".mode": "gate"})
        assert blocked(json.loads(hook.stop(elsewhere, route, PWF_PLAN_ROOT=str(pinned))))
        assert (pinned / ".stop_blocks").read_bytes() == b"1\n"
    assert not snapshot(elsewhere)


def test_python_answers_without_the_shell_chain(hook):
    hook.break_shell()
    project = hook.project("fast", {"task_plan.md": PLAN, ".mode": "gate"})
    assert blocked(json.loads(hook.stop(project)))
    assert b"SHELL_RAN" in hook.stop(project, "shell")


def test_directory_without_a_plan_starts_no_interpreter(hook):
    hook.break_shell()
    (hook.plugin / "hooks/claude-stop.py").write_text("open('TWIN_RAN', 'w').close()\n")
    project = hook.project("empty", {})
    assert hook.stop(project) == b"" and not snapshot(project)


@pytest.mark.parametrize("damage", ["twin exits", "twin is missing", "injector fails"])
def test_fallback_replays_the_payload_and_counts_once(hook, damage):
    if damage == "twin exits":
        (hook.plugin / "hooks/claude-stop.py").write_text("import sys\nsys.stdin.read()\nsys.exit(3)\n")
    elif damage == "twin is missing":
        (hook.plugin / "hooks/claude-stop.py").unlink()
    else:
        (hook.plugin / "scripts/inject-plan.py").write_text("raise SystemExit(0)\n")
    project = hook.project("fallback", {"task_plan.md": PLAN, ".mode": "gate"})
    assert not blocked(json.loads(hook.stop(project, active=True)))
    assert not (project / ".stop_blocks").exists()
    assert blocked(json.loads(hook.stop(project)))
    assert (project / ".stop_blocks").read_bytes() == b"1\n"


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("setting", ["PWF_GUARD_SCOPE", "PWF_GUARD_DIR", "PWF_GUARD_REQUIRE", "PWF_GUARD_INDEPENDENT"])
def test_tracked_stop_stays_read_only(hook, route, setting):
    (hook.plugin / "hooks/claude-stop.py").write_text("open('TWIN_RAN', 'w').close()\n")
    project = hook.project("tracked", {"task_plan.md": PLAN, ".mode": "gate", ".stop_blocks": "0\n"})
    before = snapshot(project)
    for _ in range(2):
        answer = json.loads(hook.stop(project, route, **{setting: ""}))
        assert "Tracked goal unverified" in answer["systemMessage"]
        assert snapshot(project) == before
