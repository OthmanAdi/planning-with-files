"""The host owns the executable, project selection and process environment."""
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / "skills/planning-with-files/scripts/verify-plan.py"
PROBE = """import json, os, sys
from pathlib import Path
Path('observed').write_text(json.dumps({
    'cwd':str(Path.cwd()), 'stdin':sys.stdin.read(),
    'allowed':os.getenv('PWF_FIXTURE_VALUE'),
    'extra':os.getenv('PWF_TEST_UNRELATED'),
    'npm':os.getenv('NPM_TOKEN'),
    'pythonpath':os.getenv('PYTHONPATH'),
    'agent':os.getenv('SSH_AUTH_SOCK'),
    'path':os.getenv('PATH'),
    'args':sys.argv[1:]}))
"""


@pytest.fixture
def runner(tmp_path):
    root = tmp_path.resolve() / "approved workspace"
    root.mkdir()
    (root / "task_plan.md").write_text("### Phase 1: Work\n**Status:** in_progress\n")
    (root / "source").write_bytes(b"input")
    env = dict(os.environ, NPM_TOKEN="fixture-private", PYTHONPATH="fixture-path",
               PWF_TEST_UNRELATED="fixture-private", SSH_AUTH_SOCK="fixture-agent",
               PWF_FIXTURE_VALUE="fixture-allowed")
    for key in ("PLANNING_DISABLED", "PLAN_ID", "PWF_PLAN_ROOT"):
        env.pop(key, None)
    env["PATH"] = os.pathsep.join([str(root), ".", env.get("PATH", "")])

    def invoke(*args, expected=0, pinned=True, redirected=False):
        opts = ["--expect-dir", str(root)] if pinned else []
        process = subprocess.run(
            [sys.executable, "-I", "-B", SCRIPT, *opts, *args], input=b"private parent input",
            env=dict(env, PWF_PLAN_ROOT=str(root)) if redirected else env,
            cwd=root.parent if redirected else root, capture_output=True, timeout=15)
        assert process.returncode == expected, (args, process.stdout, process.stderr)
        assert b"Traceback" not in process.stderr
        return process.stdout

    brief = json.loads(invoke("--json", "init", "tests", "--goal", "Check approved input"))

    def check(*options, **kwargs):
        return invoke("check", "tests", "--input", "source", "--scope", brief["scope"],
                      *options, "--", sys.executable, "-I", "-c", PROBE, "one argument", **kwargs)

    return root, check


def test_child_does_not_inherit_credentials_or_parent_input(runner):
    root, check = runner
    check()
    observed = json.loads((root / "observed").read_text())
    assert observed["stdin"] == ""
    assert Path(observed["cwd"]) == root
    assert observed["args"] == ["one argument"]
    assert all(observed[name] is None for name in ("extra", "npm", "pythonpath", "agent", "allowed"))
    assert not {".", "", str(root)}.intersection(observed["path"].split(os.pathsep))


def test_forward_one_named_variable_only_and_never_log_the_value(runner):
    root, check = runner
    check("--pass-env", "PWF_FIXTURE_VALUE")
    observed = json.loads((root / "observed").read_text())
    assert observed["allowed"] == "fixture-allowed"
    assert observed["extra"] is None and observed["npm"] is None
    assert b"fixture-allowed" not in (root / ".pwf-verification.json").read_bytes()


@pytest.mark.parametrize("name", ["*", "NAME=value", "NO SUCH KEY", ""])
def test_invalid_environment_request_cannot_launch(runner, name):
    root, check = runner
    check("--pass-env", name, expected=2)
    assert not (root / "observed").exists()


def test_explicit_environment_or_redirected_root_needs_a_task_pin(runner):
    root, check = runner
    check("--pass-env", "PWF_FIXTURE_VALUE", pinned=False, expected=2)
    check(redirected=True, pinned=False, expected=2)
    assert not (root / "observed").exists()
    check(redirected=True)
    assert Path(json.loads((root / "observed").read_text())["cwd"]) == root


def test_record_edits_and_recommendations_never_launch_children(runner, monkeypatch, capsys):
    root, _ = runner
    main = runpy.run_path(str(SCRIPT))["main"]
    monkeypatch.chdir(root)
    for key in ("PLAN_ID", "PWF_PLAN_ROOT", "PLANNING_DISABLED"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: pytest.fail("unexpected child"))

    def run(*args, expected=0):
        opts = ["--expect-dir", str(root), "--json", *args]
        with pytest.raises(ValueError, match="only check accepts"):
            main([*opts, "--", sys.executable, "-V"])
        assert main(opts) == expected
        return json.loads(capsys.readouterr().out)

    scope = run("brief")["scope"]
    scope = run("correct", "tests", "--scope", scope, "--text", "Use the reviewed fixture")["scope"]
    hold = run("block", "tests", "--state", "dependency", "--scope", scope,
               "--reason", "Await fixture", "--prerequisite", "Review")["blockers"]["tests"]
    run("resolve", "tests", "--scope", scope, "--blocker", hold["id"], "--confirmed")
    result = run("guard", "--scope", scope, "--require", "tests", "--steps-left", "1",
                 "--allow", "recheck", "--progress", "made", expected=1)
    assert result["action"] == "recheck" and not result["verified"]
    assert not (root / "observed").exists()
