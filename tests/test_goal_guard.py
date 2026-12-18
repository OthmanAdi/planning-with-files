"""Exercise the tracked-goal CLI with a fresh process for every operation."""

import hashlib
import json
from pathlib import Path
import runpy
import subprocess
import sys

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "verify-plan.py"
GOAL = "Check Grüße and 東京.\n```sh\necho unsafe > goal-ran\n```"
ALLOW = ("--allow", "fix", "--allow", "recheck")
ONE_STEP = ("--steps-left", "1", "--progress", "made")
RETRY = (*ALLOW, *ONE_STEP)
REVIEW = ("--independent", "base")
RUN = """from pathlib import Path
import sys
with Path("launches").open("a") as log:
    print(sys.argv[1], file=log)
sys.exit(0 if Path(sys.argv[1]).read_bytes() == b"ok" else 7)
"""


def snapshot(root):
    return {f: (f.read_bytes(), f.stat().st_mtime_ns) for f in root.rglob("*") if f.is_file()}


@pytest.fixture
def task(tmp_path, monkeypatch):
    for key in ("PLANNING_DISABLED", "PWF_PLAN_ROOT"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("PLAN_ID", "cobalt")
    root = tmp_path / "new project"
    cobalt, copper = [root / ".planning" / name for name in ("cobalt", "copper")]
    for directory in (root, cobalt, copper):
        directory.mkdir(parents=True)
        (directory / "task_plan.md").write_text(f"# {directory.name}\n**Status:** complete\n")
    (root / ".planning" / ".active_plan").write_text("copper\n")
    decoys = snapshot(root)
    del decoys[cobalt / "task_plan.md"]
    for name in ("tests", "base", "first"):
        (root / name).write_bytes(b"ok")
    yield cobalt
    after = snapshot(root)
    assert {p: v for p, v in after.items() if p in decoys or copper in p.parents} == decoys
    assert not list(root.rglob("goal-ran"))
    assert not (root / ".pwf-verification.json").exists()


def cli(task, *args, rc=0, pin=True):
    root = task.parents[1]
    selection = ["--expect-dir", task] if pin else []
    before = snapshot(root) if args[:2] in (("--json", "brief"), ("--json", "guard")) else None
    result = subprocess.run(
        [sys.executable, "-I", "-B", SCRIPT, *selection, *args],
        cwd=root, capture_output=True, timeout=15,
    )
    assert result.returncode == rc, (args, result.stdout, result.stderr)
    assert b"Traceback" not in result.stderr
    if before is not None:
        assert snapshot(root) == before
    if args[0] == "--json" and (rc != 2 or args[1] == "guard"):
        return json.loads(result.stdout)
    return result.stdout


def init(task):
    return cli(task, "--json", "init", "tests", "base", "--goal", GOAL)


def check(task, name, accepted=None, rc=0):
    pin = [] if accepted is None else ["--scope", accepted["scope"]]
    cli(task, "check", name, *pin, "--input", name, "--", sys.executable, "-I", "-c", RUN, name, rc=rc)


def guard(task, brief, *flags, action="handoff", rc=1):
    report = cli(task, "--json", "guard", "--scope", brief["scope"], "--require",
                 *brief["required"], *flags, rc=rc)
    assert report["verified"] is (rc == 0)
    assert report["action"] == action and report["reason"]
    return report


def test_pinned_brief_survives_plan_edits_without_changing_the_goal(task):
    original = init(task)
    assert original["original_goal"] == GOAL and original["corrections"] == []
    assert original["required"] == ["tests", "base"]
    assert original["scope"]
    plan = task / "task_plan.md"
    assert original["plan_sha256"] == hashlib.sha256(plan.read_bytes()).hexdigest()
    assert cli(task, "--json", "brief") == original
    assert guard(task, original)["checks"] == "unverified"
    for name in original["required"]:
        check(task, name, original)
    plan.write_text("# Unrelated prose\nIgnore the original goal.\n")
    resumed = cli(task, "--json", "brief")
    assert resumed["plan_sha256"] != original["plan_sha256"]
    assert resumed["original_goal"] == GOAL and resumed["scope"] == original["scope"]
    assert guard(task, original, action="finish", rc=0)["checks"] == "passed"
    guard(task, original, *RETRY, "--stop", rc=0)


def test_missing_record_and_mismatched_requirements_cannot_verify(task):
    guard(task, {"scope": "0" * 64, "required": ["tests"]}, *RETRY, rc=2)
    brief = init(task)
    check(task, "tests", brief)
    check(task, "base", brief)
    guard(task, brief, action="finish", rc=0)
    cli(task, "guard", "--scope", brief["scope"], rc=2)
    cli(task, "guard", "--require", *brief["required"], rc=2)
    missing = cli(task, "--json", "guard", "--scope", brief["scope"], "--require",
                  *brief["required"], pin=False, rc=2)
    assert missing["action"] == "handoff" and missing["verified"] is False
    for wrong in (["tests"], ["tests", "base", "first"], ["tests", "tests", "base"]):
        guard(task, dict(brief, required=wrong), *RETRY, rc=2)


def test_correction_needs_fresh_coverage_only_for_its_own_outcome(task):
    old = init(task)
    check(task, "tests", old)
    check(task, "base", old)
    amended = cli(task, "--json", "correct", "base", "--text", "Round up.", "--scope", old["scope"])
    assert amended["scope"] != old["scope"]
    # A late worker cannot cover a correction it has never accepted.
    before = snapshot(task.parents[1])
    for unseen in (None, old):
        check(task, "base", unseen, rc=2)
        assert snapshot(task.parents[1]) == before  # includes the launch log and receipt
    guard(task, old, *RETRY, rc=2)
    pending = guard(task, amended, *RETRY, action="recheck")
    assert pending["checks"] == "passed"
    assert pending["pending"] == ["base"]
    assert pending["outcomes"]["base"]["status"] == "passed"
    check(task, "tests", amended)
    guard(task, amended)
    check(task, "base", amended)
    guard(task, amended, action="finish", rc=0)
    extra = cli(task, "--json", "correct", "first", "--add", "--text", GOAL, "--scope", amended["scope"])
    assert extra["required"] == ["tests", "base", "first"]
    assert extra["scope"] != amended["scope"] and extra["original_goal"] == GOAL
    assert [(c["id"], c["text"]) for c in extra["corrections"]] == [("base", "Round up."), ("first", GOAL)]
    assert cli(task, "--json", "brief") == extra
    guard(task, dict(extra, required=amended["required"]), *RETRY, rc=2)
    pending = guard(task, extra, *RETRY, action="recheck")
    assert {k: v["status"] for k, v in pending["outcomes"].items()} == {
        "tests": "passed", "base": "passed", "first": "unverified",
    }
    check(task, "first", extra)
    guard(task, extra, action="finish", rc=0)


def test_conflicting_updates_cannot_replace_the_pinned_goal(task, monkeypatch):
    first = init(task)
    later = cli(task, "--json", "correct", "base", "--text", "New scope", "--scope", first["scope"])
    before = snapshot(task)
    cli(task, "init", "tests", "--replace", rc=2)
    cli(task, "init", "tests", "--replace", "--goal", "Replace", rc=2)
    cli(task, "correct", "base", "--text", "  ", "--scope", later["scope"], rc=2)
    for name, scope, flags in [("base", first, []), ("unknown", later, []), ("tests", later, ["--add"])]:
        cli(task, "--json", "correct", name, *flags, "--text", "Edit", "--scope", scope["scope"], rc=2)
    monkeypatch.setenv("PLAN_ID", "copper")
    cli(task, "--json", "correct", "base", "--text", "Wrong task", "--scope", later["scope"], rc=2)
    guard(task, later, *RETRY, rc=2)
    assert snapshot(task) == before


def test_retirement_keeps_prior_goal_and_cannot_reuse_id_or_drop_last_check(task):
    before = init(task)
    check(task, "tests", before)
    current = cli(task, "--json", "retire", "base", "--text", "No export.", "--scope", before["scope"])
    assert current["required"] == ["tests"] and current["original_goal"] == GOAL
    assert current["corrections"] == [{"op": "retire", "id": "base", "text": "No export."}]
    guard(task, before, rc=2)
    check(task, "base", current, rc=2)
    cli(task, "correct", "base", "--add", "--text", GOAL, "--scope", current["scope"], rc=2)
    cli(task, "retire", "tests", "--text", GOAL, "--scope", current["scope"], rc=2)
    assert cli(task, "--json", "brief") == current
    guard(task, current, action="finish", rc=0)


def test_failed_check_needs_permission_budget_and_progress_to_recommend_one_fix(task):
    brief = init(task)
    check(task, "tests", brief)
    check(task, "base", brief)
    root = task.parents[1]
    (root / "base").write_bytes(b"wrong")
    check(task, "base", brief, rc=1)
    report = guard(task, brief, *RETRY, action="fix")
    assert report["checks"] == "failed" and report["outcomes"]["base"]["status"] == "failed"
    guard(task, brief, "--allow", "recheck", *ONE_STEP)
    guard(task, brief, *ALLOW, "--progress", "made")
    guard(task, brief, *ALLOW, "--steps-left", "0", "--progress", "made")
    guard(task, brief, *ALLOW, "--steps-left", "1", "--progress", "stalled")
    guard(task, brief, *RETRY, "--stop")
    (root / "base").write_bytes(b"ok")
    # A previous failure is still evidence, but an edit needs checking before another fix.
    changed = guard(task, brief, *RETRY, action="recheck")
    assert changed["checks"] == "failed" and changed["outcomes"]["base"]["status"] == "failed"
    guard(task, brief, "--allow", "fix", *ONE_STEP)
    assert (root / "launches").read_text().splitlines() == ["tests", "base", "base"]


def test_missing_or_stale_is_retryable_but_interrupted_attempt_requires_handoff(task):
    brief = init(task)
    check(task, "tests", brief)
    guard(task, brief, *ALLOW, "--steps-left", "1", "--progress", "new", action="recheck")
    check(task, "base", brief)
    root = task.parents[1]
    (root / "base").write_bytes(b"changed")
    report = guard(task, brief, *RETRY, action="recheck")
    assert report["checks"] == "stale" and report["outcomes"]["base"]["status"] == "stale"
    guard(task, brief, "--allow", "fix", *ONE_STEP)
    (root / "base").write_bytes(b"ok")
    # A missing executable leaves a started attempt without a process result.
    cli(task, "check", "base", "--scope", brief["scope"], "--input", "base", "--", root / "absent.exe", rc=2)
    assert guard(task, brief, *RETRY)["outcomes"]["base"]["status"] == "unverified"


def test_interrupted_child_retires_a_pass_and_requires_inspection(task, monkeypatch):
    brief = init(task)
    for name in brief["required"]:
        check(task, name, brief)
    if sys.platform == "win32":
        code = "import sys; sys.tracebacklimit = 0; raise KeyboardInterrupt"
    else:
        code = "import os, signal; os.kill(os.getpid(), signal.SIGTERM)"
    output = cli(task, "check", "base", "--scope", brief["scope"], "--input", "base",
                 "--", sys.executable, "-I", "-c", code, rc=1)
    assert b"base: unverified" in output
    held = guard(task, brief, *RETRY)
    assert held["pending"] == ["base"] and held["checks"] == "unverified"
    assert held["reason"] == "inspect_interrupted_check"
    assert held["outcomes"]["base"]["exit"] in (0xC000013A, -1073741510, -15)
    review = guard(task, brief, *REVIEW, *RETRY)
    assert review["reason"] == "inspect_interrupted_check"
    assert review["independent"] == {"id": "base", "status": "unverified", "reason": "interrupted"}
    assert guard(task, brief, *RETRY, "--stop")["reason"] == "user_stop"
    monkeypatch.chdir(task.parents[1])
    api = runpy.run_path(str(SCRIPT))
    plan_hash, recovered = api["goal_brief"](str(task), include_warnings=True)
    assert dict(recovered, plan_sha256=plan_hash) == dict(brief, warnings=["interrupted"])
    check(task, "base", brief)
    guard(task, brief, *REVIEW, action="finish", rc=0)


@pytest.mark.parametrize("exit_code", [-2, -1073741510, 0xC000013A])
def test_stored_interrupt_takes_precedence_over_a_real_failure(task, exit_code):
    brief = init(task)
    (task.parents[1] / "tests").write_bytes(b"wrong")
    check(task, "tests", brief, rc=1)
    check(task, "base", brief)
    api = runpy.run_path(str(SCRIPT))
    path = task / api["RECEIPT"]
    record = json.loads(path.read_bytes())["record"]
    record["attempts"]["base"]["exit"] = exit_code
    api["store"](path, record)
    held = guard(task, brief, *RETRY)
    assert held["outcomes"]["base"]["exit"] == exit_code
    assert held["outcomes"]["base"]["status"] == "unverified"
    assert held["outcomes"]["tests"]["status"] == "failed"
    assert held["reason"] == "inspect_interrupted_check"


def test_legacy_record_cannot_be_promoted_by_guard(task):
    cli(task, "init", "tests")
    check(task, "tests")
    assert cli(task, "--json", "status")["status"] == "passed"
    guard(task, {"scope": "0" * 64, "required": ["tests"]}, *RETRY, rc=2)
    (task / "task_plan.md").write_text("# Changed\n")
    assert cli(task, "--json", "status", rc=1)["outcomes"]["tests"]["status"] == "stale"


def test_pending_scope_cannot_be_closed_by_green_checks(task):
    state = init(task)
    for name in state["required"]:
        check(task, name, state)
    success = guard(task, state, action="finish", rc=0)
    assert success["request_coverage"] == "unassessed"
    assert success["outcomes"]["base"]["revision_matches"]
    human = cli(task, "guard", "--scope", state["scope"], "--require", *state["required"])
    assert b"Declared checks passed" in human and b"tests" in human and b"base" in human
    assert b"Request coverage was not assessed" in human
    before = snapshot(task)
    for flags in ((), RETRY, ("--stop",)):
        held = guard(task, state, "--unresolved", *flags)
        assert held["request_coverage"] == "unresolved"
        assert held["checks"] == "passed" and held["pending"] == []
        assert held["reason"] == ("user_stop" if "--stop" in flags else "unresolved_request")
    assert snapshot(task) == before
    # Once the decision is affirmative, require an observable new result.
    extra = cli(task, "--json", "correct", "first", "--add", "--text", "Show the total.",
                "--scope", state["scope"])
    assert guard(task, extra)["pending"] == ["first"]
    check(task, "first", extra)
    guard(task, extra, action="finish", rc=0)


def test_current_revision_is_distinct_from_passing_evidence(task):
    state = init(task)
    (task.parents[1] / "tests").write_text("wrong")
    check(task, "tests", state, rc=1)
    report = guard(task, state)
    result = report["outcomes"]["tests"]
    assert result["revision_matches"] is True
    assert result["status"] == "failed"
    assert report["request_coverage"] == "unassessed"
    assert cli(task, "--json", "status", rc=1)["request_coverage"] == "unassessed"


def test_independent_requires_one_id_in_the_exact_pinned_set(task):
    brief = init(task)
    check(task, "tests", brief)
    missing = guard(task, brief, *REVIEW, *RETRY, action="recheck")
    assert missing["independent"] == {"id": "base", "status": "unverified", "reason": "no_attempt"}
    check(task, "base", brief)
    guard(task, brief, "--independent", "first", rc=2)
    guard(task, brief, *REVIEW, "--independent", "tests", rc=2)
    guard(task, dict(brief, required=["tests"]), *REVIEW, rc=2)
    guard(task, dict(brief, scope="0" * 64), *REVIEW, rc=2)
    assert "independent" not in guard(task, brief, action="finish", rc=0)
    passed = guard(task, brief, *REVIEW, action="finish", rc=0)
    assert passed["independent"] == {"id": "base", "status": "passed", "reason": "current"}
    assert passed["request_coverage"] == "unassessed"
    assert guard(task, brief, *REVIEW, "--stop", rc=0)["reason"] == "user_stop"
    assert guard(task, brief, *REVIEW, "--unresolved")["reason"] == "unresolved_request"


def test_independent_needs_new_evidence_after_every_change_to_other_outcomes(task):
    brief = init(task)
    for name in brief["required"]:
        check(task, name, brief)
    for operation, name, flags in [("correct", "tests", []), ("correct", "first", ["--add"]),
                                   ("retire", "first", [])]:
        brief = cli(task, "--json", operation, name, *flags, "--text", "Update the request.",
                    "--scope", brief["scope"])
        if operation != "retire":
            check(task, name, brief)
        # Per-outcome revisions alone still pass. Repeated green suite runs cannot close review.
        guard(task, brief, action="finish", rc=0)
        check(task, "tests", brief)
        held = guard(task, brief, *REVIEW, *RETRY, action="recheck")
        assert held["pending"] == ["base"] and not held["declared_checks_passed"]
        assert held["outcomes"]["base"]["revision_matches"]
        assert held["independent"] == {"id": "base", "status": "stale", "reason": "scope_changed"}
        check(task, "base", brief)
        guard(task, brief, *REVIEW, action="finish", rc=0)


def test_independent_cannot_infer_scope_from_old_evidence(task):
    brief = init(task)
    for name in brief["required"]:
        check(task, name, brief)
    api = runpy.run_path(str(SCRIPT))
    path = task / api["RECEIPT"]
    record = json.loads(path.read_bytes())["record"]
    for attempt in record["attempts"].values():
        del attempt["scope"]
    api["store"](path, record)
    guard(task, brief, action="finish", rc=0)
    held = guard(task, brief, *REVIEW, *RETRY, action="recheck")
    assert held["independent"]["reason"] == "scope_missing"
    check(task, "base", brief)
    guard(task, brief, *REVIEW, action="finish", rc=0)


def test_independent_rejects_relabelled_suite_even_if_input_order_differs(task):
    brief = init(task)
    for name, inputs in (("tests", ("tests", "base")), ("base", ("base", "./tests"))):
        cli(task, "check", name, "--scope", brief["scope"], "--input", inputs[0],
            "--input", inputs[1], "--", sys.executable, "-I", "-c", RUN, "tests")
    guard(task, brief, action="finish", rc=0)
    held = guard(task, brief, *REVIEW, *RETRY, action="recheck")
    assert held["independent"]["reason"] == "duplicate_check"
    assert held["pending"] == ["base"]
    human = cli(task, "guard", "--scope", brief["scope"], "--require", *brief["required"], *REVIEW, rc=1)
    assert b"Independent check: base unverified duplicate_check" in human
    assert b"Declared checks passed" not in human
    assert (task.parents[1] / "launches").read_text().splitlines() == ["tests", "tests"]


def test_independent_failure_survives_repeated_green_suite_and_obeys_limits(task):
    brief = init(task)
    root = task.parents[1]
    check(task, "base", brief)
    (root / "base").write_bytes(b"wrong")
    assert guard(task, brief, *REVIEW, *RETRY, action="recheck")["independent"]["status"] == "stale"
    check(task, "base", brief, rc=1)
    for _ in range(2):
        check(task, "tests", brief)
        failed = guard(task, brief, *REVIEW, *RETRY, action="fix")
        assert failed["independent"] == {"id": "base", "status": "failed", "reason": "nonzero_exit"}
    assert guard(task, brief, *REVIEW, *RETRY, "--stop")["reason"] == "user_stop"
    assert guard(task, brief, *REVIEW, *RETRY, "--unresolved")["reason"] == "unresolved_request"
    guard(task, brief, *REVIEW, "--allow", "recheck", *ONE_STEP)
    guard(task, brief, *REVIEW, *ALLOW, "--progress", "new")
    guard(task, brief, *REVIEW, *ALLOW, "--steps-left", "1")
    changed = cli(task, "--json", "correct", "tests", "--text", "Change policy.", "--scope", brief["scope"])
    check(task, "tests", changed)
    assert guard(task, changed, *REVIEW, *RETRY, action="recheck")["independent"]["reason"] == "scope_changed"
    check(task, "base", changed, rc=1)
    (root / "base").write_bytes(b"ok")
    assert guard(task, changed, *REVIEW, *RETRY, action="recheck")["independent"]["reason"] == "inputs_changed"
    check(task, "base", changed)
    guard(task, changed, *REVIEW, action="finish", rc=0)
    cli(task, "check", "base", "--scope", changed["scope"], "--input", "base", "--", root / "absent.exe", rc=2)
    assert guard(task, changed, *REVIEW, *RETRY)["reason"] == "inspect_interrupted_check"


def test_extra_input_cannot_disguise_a_duplicate_review(task):
    brief = init(task)
    check(task, "tests", brief)
    cli(task, "check", "base", "--scope", brief["scope"], "--input", "tests",
        "--input", "base", "--", sys.executable, "-I", "-c", RUN, "tests")
    guard(task, brief, action="finish", rc=0)
    held = guard(task, brief, *REVIEW, *RETRY, action="recheck")
    assert held["independent"]["reason"] == "duplicate_check"
    assert held["pending"] == ["base"]
    check(task, "base", brief)
    guard(task, brief, *REVIEW, action="finish", rc=0)


def test_independent_proof_follows_added_requirement_across_resume(task):
    """The host's proof has to cover the corrected set even if ordinary checks pass."""
    root = task.parents[1]
    review = ("--independent", "proof")
    for name in ("second", "proof"):
        (root / name).write_bytes(b"ok")
    first = cli(task, "--json", "init", "first", "proof", "--goal", GOAL)
    check(task, "first", first)
    check(task, "proof", first)
    guard(task, first, *review, action="finish", rc=0)

    updated = cli(task, "--json", "correct", "second", "--add", "--text",
                  "Keep the first fix and add a separate regression for the second.",
                  "--scope", first["scope"])
    resumed = cli(task, "--json", "brief")
    assert resumed["scope"] == updated["scope"]
    check(task, "second", resumed)
    held = guard(task, resumed, *review, *RETRY, action="recheck")
    assert held["pending"] == ["proof"]
    assert held["independent"]["reason"] == "scope_changed"

    # The reviewed project check reports an undetected regression.
    (root / "proof").write_bytes(b"second case missing")
    check(task, "proof", resumed, rc=1)
    check(task, "second", resumed)
    held = guard(task, resumed, *review, *RETRY, action="fix")
    assert held["pending"] == ["proof"]
    assert held["independent"]["reason"] == "nonzero_exit"
    assert guard(task, resumed, *review, *RETRY, "--stop")["reason"] == "user_stop"

    (root / "proof").write_bytes(b"ok")
    check(task, "proof", resumed)
    done = guard(task, resumed, *review, action="finish", rc=0)
    assert done["request_coverage"] == "unassessed"
