"""Exercise outcome handoffs across processes using a real, selected task."""
import hashlib
import json
from pathlib import Path
import runpy
import subprocess
import sys

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / "skills/planning-with-files/scripts/verify-plan.py"


@pytest.fixture
def project(tmp_path, monkeypatch):
    for key in ("PLANNING_DISABLED", "PWF_PLAN_ROOT"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("PLAN_ID", "release")
    task = tmp_path / ".planning" / "release"
    task.mkdir(parents=True)
    data = b"### Phase 1: Release\n- [ ] Verify\n**Status:** in_progress\n"
    (task / "task_plan.md").write_bytes(data)
    (task / ".mode").write_text("autonomous gate\n")
    (task / ".attestation").write_text(hashlib.sha256(data).hexdigest())
    (tmp_path / "source").write_bytes(b"ok")
    (tmp_path / "notes").write_bytes(b"draft")

    def cli(*args, rc=0, pinned=True):
        prefix = ["--expect-dir", str(task)] if pinned else []
        cmd = [sys.executable, "-I", str(SCRIPT), *prefix, *args]
        proc = subprocess.run(cmd, cwd=tmp_path, capture_output=True, timeout=15)
        assert proc.returncode == rc, (args, proc.stdout, proc.stderr)
        assert b"Traceback" not in proc.stderr
        if args[0] == "--json" and proc.stdout:
            return json.loads(proc.stdout)
        return proc.stdout

    scope = cli("--json", "init", "ship", "docs", "--goal", "Prepare release")["scope"]
    yield cli, task, scope
    assert not (tmp_path / ".pwf-verification.json").exists()


def guard(cli, scope, *args, rc=1):
    return cli("--json", "guard", "--require", "ship", "docs", "--scope", scope, *args, rc=rc)


def check(cli, scope, name, *extra, rc=0):
    file = "source" if name == "ship" else "notes"
    code = "from pathlib import Path; Path('ran').touch(); assert Path(%r).read_bytes()" % file
    return cli("check", name, "--scope", scope, "--input", file, *extra, "--",
               sys.executable, "-I", "-c", code, rc=rc)


RETRY = ("--allow", "recheck", "--steps-left", "1", "--progress", "made")


@pytest.mark.parametrize("kind", ["pending", "denied", "expired", "dependency"])
def test_blocked_outcome_never_runs_or_authorizes_another_task(project, kind):
    cli, task, scope = project
    block = ("block", "ship", "--scope", scope, "--state", kind, "--reason", "Waiting on review",
             "--prerequisite", "Release owner confirms")
    cli(*block, pinned=False, rc=2)
    blocker = cli("--json", *block)["blockers"]["ship"]["id"]
    receipt = task / ".pwf-verification.json"
    before = receipt.read_bytes()
    cli(*block)
    (task / "progress.md").write_text("Still waiting\n" * 20)
    (task / "ledger-a.jsonl").write_text('{"message":"waiting"}\n')
    assert guard(cli, scope, *RETRY)["action"] == "handoff"
    assert guard(cli, scope, *RETRY, "--ready", "ship")["action"] == "handoff"
    for extra in (("--stop",), ("--unresolved",), ("--progress", "stalled"), ("--steps-left", "0")):
        assert guard(cli, scope, *RETRY, "--ready", "docs", *extra)["action"] == "handoff"
    decision = guard(cli, scope, *RETRY, "--ready", "docs")
    assert decision["action"] == "recheck" and decision["next_outcome"] == "docs"
    assert decision["blockers"]["ship"] == {"id": blocker, "state": kind, "reason": "Waiting on review",
                                            "prerequisite": "Release owner confirms"}
    check(cli, scope, "ship", rc=2)
    assert not (task.parents[1] / "ran").exists()
    assert receipt.read_bytes() == before
    check(cli, scope, "docs")
    assert guard(cli, scope, *RETRY, "--ready", "docs")["action"] == "handoff"
    cli("resolve", "ship", "--scope", scope, "--blocker", blocker, rc=2)
    cli("resolve", "ship", "--scope", "0" * 64, "--blocker", blocker, "--confirmed", rc=2)
    assert guard(cli, scope)["pending"] == ["ship"]
    cli("resolve", "ship", "--scope", scope, "--blocker", blocker, "--confirmed")
    assert guard(cli, scope, *RETRY)["action"] == "recheck"
    check(cli, scope, "ship")
    assert guard(cli, scope, rc=0)["verified"]


def test_stale_worker_cannot_replace_or_clear_a_newer_hold(project):
    cli, task, scope = project
    block = ("--json", "block", "ship", "--scope", scope, "--reason", "Awaiting review",
             "--prerequisite", "Signoff")
    old = cli(*block, "--state", "dependency")["blockers"]["ship"]["id"]
    cli(*block, "--state", "denied", rc=2)
    current = cli(*block, "--state", "denied", "--blocker", old)["blockers"]["ship"]["id"]
    assert old != current
    cli(*block, "--state", "pending", "--blocker", old, rc=2)
    cli("resolve", "ship", "--scope", scope, "--blocker", old, "--confirmed", rc=2)
    check(cli, scope, "ship", rc=2)
    assert guard(cli, scope)["blockers"]["ship"]["id"] == current
    cli("resolve", "ship", "--scope", scope, "--blocker", current, "--confirmed")
    again = cli(*block, "--state", "denied")["blockers"]["ship"]["id"]
    assert again not in (old, current)


def test_blocking_a_pass_does_not_restore_it_on_resolution(project):
    cli, task, scope = project
    check(cli, scope, "ship")
    check(cli, scope, "docs")
    cli("block", "ship", "--scope", scope, "--state", "expired", "--reason", "Expired",
        "--prerequisite", "New approval")
    assert guard(cli, scope)["pending"] == ["ship"]
    hold = cli("--json", "status", rc=1)["blockers"]["ship"]
    assert hold["state"] == "expired"
    cli("resolve", "ship", "--scope", scope, "--blocker", hold["id"], "--confirmed")
    assert guard(cli, scope)["pending"] == ["ship"]
    assert guard(cli, scope, "--independent", "ship")["independent"]["reason"] == "blocker_resolved"
    (task / "task_plan.md").write_text("Changed after approval")
    cli("block", "ship", "--scope", scope, "--state", "pending", "--reason", "Pending",
        "--prerequisite", "Other review", rc=2)


@pytest.mark.parametrize(("exit_code", "warning"), [(-1, "interrupted"), (5, "failed")])
def test_recovery_keeps_attempt_warnings_after_a_hold(project, monkeypatch, exit_code, warning):
    cli, task, scope = project
    check(cli, scope, "ship")
    api = runpy.run_path(str(SCRIPT))
    path = task / ".pwf-verification.json"
    state = json.loads(path.read_bytes())["record"]
    state["attempts"]["ship"]["exit"] = exit_code
    api["store"](path, state)
    monkeypatch.chdir(task.parents[1])
    cli("block", "ship", "--scope", scope, "--state", "dependency", "--reason", "Missing data",
        "--prerequisite", "Import finished")
    for resolved in (False, True):
        if resolved:
            blocker = guard(cli, scope)["blockers"]["ship"]["id"]
            cli("resolve", "ship", "--scope", scope, "--blocker", blocker, "--confirmed")
        _, brief = api["goal_brief"](str(task), include_warnings=True)
        assert set(brief["warnings"]) == {"pending", warning}


def test_environment_pin_follows_only_the_affected_outcome(project):
    cli, task, scope = project
    check(cli, scope, "ship", "--environment", "staging-2026")
    check(cli, scope, "docs")
    env = ("--environment", "ship=staging-2026")
    assert guard(cli, scope, *env, rc=0)["verified"]
    assert guard(cli, scope, "--independent", "ship")["independent"]["reason"] == "environment_changed"
    assert b"staging-2026" not in (task / ".pwf-verification.json").read_bytes()
    for pins in ((), ("--environment", "ship=production")):
        result = guard(cli, scope, *pins)
        assert result["pending"] == ["ship"] and result["outcomes"]["ship"]["status"] == "stale"
    assert guard(cli, scope, *env, "--environment", "docs=local")["pending"] == ["docs"]
    guard(cli, scope, *env, *env, rc=2)
    guard(cli, scope, "--environment", "unknown=local", rc=2)
    check(cli, scope, "ship", rc=2)
    assert cli("--json", "status", *env)["status"] == "passed"
    (task.parents[1] / "source").write_bytes(b"changed")
    assert guard(cli, scope, *env)["pending"] == ["ship"]


def test_usage_is_supplied_by_host_and_does_not_grant_permission(project):
    cli, task, scope = project
    phase = ("--phase", "build", "--token-budget", "100")
    report = guard(cli, scope, *phase)
    assert report["usage"] == {"phase": "build", "source": "unavailable", "tokens": None,
                               "budget": 100, "warning": None}
    for flag, amount, warning in [("--measured-tokens", 89, None),
                                  ("--measured-tokens", 90, "near_budget"),
                                  ("--estimated-tokens", 105, "budget_reached")]:
        result = guard(cli, scope, *phase, flag, str(amount))
        assert result["usage"]["warning"] == warning
        assert result["usage"]["source"] == flag.split("-")[2]
        assert result["usage"]["tokens"] == amount
        assert result["action"] == "handoff"
    for bad in (("--measured-tokens", "0"), ("--phase", "a", "--token-budget", "0"),
                ("--phase", "b", "--estimated-tokens", "-1")):
        guard(cli, scope, *bad, rc=2)
