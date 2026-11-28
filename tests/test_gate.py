"""Gate decision-table tests for scripts/check-complete.sh --gate (v3 C2).

The completion gate is the v3 termination oracle. It blocks a Stop ONLY when
ALL of these hold (architecture "Gate decision table"):

  1. mode is gated (<plan-dir>/.mode contains "gate")
  2. an in_progress phase exists (not merely complete<total)
  3. stop_hook_active is false on the Stop hook stdin
  4. the block count is below the cap (default 20, PWF_GATE_CAP override),
     counted within the current phase: a completed phase starts a fresh budget
  5. the plan advanced since the previous block (a stall allows the stop)

The progress signal includes phase status counts, progress.md lines, and worker
ledger lines. Solo runs can advance without a worker ledger (#376).

Any single failure falls back to advisory output and exits 0. The block decision
is a single line of JSON on stdout: {"decision":"block","reason":"..."}. These
tests parse that JSON to confirm it is well formed, and assert that every
non-block branch emits NO decision JSON.

The v3 scripts live only under skills/planning-with-files/scripts/; check-complete
resolves its siblings (resolve-plan-dir.sh) via its own dir, so we invoke it from
there.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "skills" / "planning-with-files" / "scripts"
CHECK_COMPLETE = SCRIPTS_DIR / "check-complete.sh"
CHECK_COMPLETE_PS1 = SCRIPTS_DIR / "check-complete.ps1"


def have_sh() -> bool:
    return shutil.which("sh") is not None


class _GateDecisionTableCases:
    """Decision-table cases shared by the shell and PowerShell routes.

    Deliberately not a TestCase: each route subclasses this with its own skip
    condition. Inheriting from a skipped TestCase would carry
    __unittest_skip__ into the subclass and skip the PowerShell half on hosts
    that have PowerShell but no sh (#376 review).
    """

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="pwf-gate-"))
        self.plan_dir = self.tmp / ".planning" / "p"
        self.plan_dir.mkdir(parents=True)
        (self.tmp / ".planning" / ".active_plan").write_text("p\n", encoding="utf-8")
        self.env = os.environ.copy()
        for name in ("PLAN_ID", "PWF_PLAN_ROOT", "PWF_GATE_CAP", "PLANNING_DISABLED"):
            self.env.pop(name, None)

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    # -- helpers ----------------------------------------------------------
    def write_plan(self, phase1_status: str = "in_progress", phase2_status: str = "pending") -> None:
        (self.plan_dir / "task_plan.md").write_text(
            "# Task Plan\n"
            "### Phase 1: Build\n"
            f"- **Status:** {phase1_status}\n"
            "### Phase 2: Test\n"
            f"- **Status:** {phase2_status}\n",
            encoding="utf-8",
        )

    def set_mode(self, mode: str | None) -> None:
        if mode is None:
            return
        (self.plan_dir / ".mode").write_text(mode + "\n", encoding="utf-8")

    def set_blocks(self, n: int) -> None:
        (self.plan_dir / ".stop_blocks").write_text(f"{n}\n", encoding="utf-8")

    def add_progress_line(self, text: str = "did a thing") -> None:
        with (self.plan_dir / "progress.md").open("a", encoding="utf-8") as fh:
            fh.write(f"- {text}\n")

    def run_gate(self, gate: bool, stop_hook_active: bool = False, cap: int | None = None):
        args = [str(CHECK_COMPLETE)]
        if gate:
            args.append("--gate")
        env = dict(self.env)
        if cap is not None:
            env["PWF_GATE_CAP"] = str(cap)
        return subprocess.run(
            ["sh", *args],
            cwd=str(self.tmp),
            text=True,
            encoding="utf-8",
            capture_output=True,
            input=json.dumps({"stop_hook_active": stop_hook_active}),
            env=env,
            check=False,
        )

    def run_gated_init(self):
        return subprocess.run(
            ["sh", str(SCRIPTS_DIR / "init-session.sh"), "--gated"],
            cwd=self.plan_dir, env=self.env, capture_output=True,
        )

    def parse_block(self, stdout: str) -> dict:
        """Find and parse the single decision-JSON line; fail if absent/invalid."""
        line = None
        for candidate in stdout.splitlines():
            if candidate.strip().startswith('{"decision"'):
                line = candidate.strip()
                break
        self.assertIsNotNone(line, f"no decision JSON line in output:\n{stdout}")
        obj = json.loads(line)  # raises if malformed → test fails
        return obj

    def assert_no_block(self, result) -> None:
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertNotIn('"decision":"block"', result.stdout)

    # -- decision table ---------------------------------------------------
    def test_advisory_without_gate_flag(self) -> None:
        # No --gate: always advisory, even with a gated mode + in_progress phase.
        self.write_plan(phase1_status="in_progress")
        self.set_mode("autonomous gate")
        self.set_blocks(0)
        result = self.run_gate(gate=False)
        self.assert_no_block(result)
        self.assertIn("Task in progress", result.stdout)

    def test_gate_without_mode_is_advisory(self) -> None:
        # --gate but no .mode file: legacy plans never gate.
        self.write_plan(phase1_status="in_progress")
        self.set_mode(None)
        self.set_blocks(0)
        result = self.run_gate(gate=True)
        self.assert_no_block(result)

    def test_gated_in_progress_blocks_with_valid_json(self) -> None:
        self.write_plan(phase1_status="in_progress")
        self.set_mode("autonomous gate")
        self.set_blocks(0)
        result = self.run_gate(gate=True, stop_hook_active=False)
        self.assertEqual(0, result.returncode, result.stderr)
        obj = self.parse_block(result.stdout)
        self.assertEqual("block", obj["decision"])
        self.assertIn("reason", obj)
        # Reason carries the phase NAME only, never raw plan body.
        self.assertIn("Phase 1: Build", obj["reason"])

    def test_gated_only_pending_does_not_block(self) -> None:
        # complete<total with no in_progress phase is a normal state (issue #178).
        self.write_plan(phase1_status="pending", phase2_status="pending")
        self.set_mode("autonomous gate")
        self.set_blocks(0)
        result = self.run_gate(gate=True)
        self.assert_no_block(result)

    def test_stop_hook_active_does_not_block(self) -> None:
        # Already inside a forced continuation: allow the stop, no recursion.
        self.write_plan(phase1_status="in_progress")
        self.set_mode("autonomous gate")
        result = self.run_gate(gate=True, stop_hook_active=True)
        self.assert_no_block(result)
        for name in (".stop_blocks", ".gate_last_complete", ".gate_last_progress"):
            self.assertFalse((self.plan_dir / name).exists())

    def test_cap_reached_stops_blocking(self) -> None:
        self.write_plan(phase1_status="in_progress")
        self.set_mode("autonomous gate")
        self.set_blocks(2)
        # A legacy counter still applies before a completion baseline exists.
        result = self.run_gate(gate=True, cap=2)
        self.assert_no_block(result)
        self.assertIn("gate cap reached", result.stdout)

    def test_zero_cap_leaves_gate_state_untouched(self) -> None:
        self.write_plan()
        self.set_mode("autonomous gate")

        self.assert_no_block(self.run_gate(gate=True, cap=0))
        for name in (".stop_blocks", ".gate_last_complete", ".gate_last_progress"):
            self.assertFalse((self.plan_dir / name).exists())

    def test_gated_init_clears_previous_gate_state(self) -> None:
        self.write_plan()
        self.set_blocks(6)
        names = (".gate_last_complete", ".gate_last_progress", ".gate_last_ledger")
        for name in names:
            (self.plan_dir / name).write_text("stale", encoding="ascii")

        result = self.run_gated_init()
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(b"0\n", (self.plan_dir / ".stop_blocks").read_bytes())
        for name in names:
            self.assertFalse((self.plan_dir / name).exists())

    def test_stall_stops_blocking(self) -> None:
        # The first block records the plan fingerprint. A second stop with the
        # same fingerprint means nothing progressed, so the gate allows the stop.
        self.write_plan(phase1_status="in_progress")
        self.set_mode("autonomous gate")
        self.set_blocks(0)

        first = self.run_gate(gate=True)
        self.parse_block(first.stdout)  # asserts it blocked the first time

        # No phase, status or progress.md change between the two stops.
        second = self.run_gate(gate=True)
        self.assert_no_block(second)
        self.assertIn("no progress since last gate block", second.stdout)

    def test_progress_since_block_keeps_blocking(self) -> None:
        # Counterpart to the stall test: when progress.md DID grow between two
        # stops, the gate must keep blocking (not misfire the stall guard).
        self.write_plan(phase1_status="in_progress")
        self.set_mode("autonomous gate")
        self.set_blocks(0)

        first = self.run_gate(gate=True)
        self.parse_block(first.stdout)

        self.add_progress_line()  # real progress
        second = self.run_gate(gate=True)
        obj = self.parse_block(second.stdout)
        self.assertEqual("block", obj["decision"])

    def test_stop_blocks_increments_on_block(self) -> None:
        self.write_plan(phase1_status="in_progress")
        self.set_mode("autonomous gate")
        self.set_blocks(0)

        self.run_gate(gate=True)
        after_first = int((self.plan_dir / ".stop_blocks").read_text().strip())
        self.assertEqual(1, after_first)

        self.add_progress_line()  # keep blocking (advance the plan)
        self.run_gate(gate=True)
        after_second = int((self.plan_dir / ".stop_blocks").read_text().strip())
        self.assertEqual(2, after_second)

    def test_completed_phase_restarts_the_block_counter(self) -> None:
        # Issue #376: the cap used to be a lifetime total because nothing reset
        # .stop_blocks between phases. A phase that completed since the last
        # block starts a fresh budget, so the cap no longer ends the run.
        self.write_plan()
        self.set_mode("autonomous gate")
        first = self.run_gate(gate=True, cap=1)
        self.parse_block(first.stdout)

        self.write_plan(phase1_status="complete", phase2_status="in_progress")
        result = self.run_gate(gate=True, cap=1)
        obj = self.parse_block(result.stdout)
        self.assertIn("gate block 1/1", obj["reason"])
        after = int((self.plan_dir / ".stop_blocks").read_text().strip())
        self.assertEqual(1, after)

    def test_reopening_at_cap_only_refreshes_the_completion_baseline(self) -> None:
        self.write_plan(phase1_status="complete", phase2_status="in_progress")
        self.set_mode("autonomous gate")

        self.parse_block(self.run_gate(gate=True, cap=1).stdout)
        self.write_plan(phase1_status="pending", phase2_status="in_progress")
        reopened = self.run_gate(gate=True, cap=1)
        self.assert_no_block(reopened)
        self.assertIn("gate cap reached", reopened.stdout)
        self.assertEqual("0", (self.plan_dir / ".gate_last_complete").read_text().strip())
        self.assertEqual("1|1|0|0", (self.plan_dir / ".gate_last_progress").read_text().strip())

        self.write_plan(phase1_status="complete", phase2_status="in_progress")
        resumed = self.parse_block(self.run_gate(gate=True, cap=1).stdout)
        self.assertIn("gate block 1/1", resumed["reason"])

    def test_worker_ledger_progress_holds_until_the_cap(self) -> None:
        self.write_plan()
        self.set_mode("autonomous gate")
        self.parse_block(self.run_gate(gate=True, cap=2).stdout)
        (self.plan_dir / "ledger-a.jsonl").write_text('{"tick":1}\n', encoding="utf-8")
        (self.plan_dir / "ledger-b.jsonl").write_text('{"tick":2}', encoding="utf-8")
        (self.plan_dir / "ledger-empty.jsonl").touch()
        second = self.parse_block(self.run_gate(gate=True, cap=2).stdout)
        self.assertIn("gate block 2/2", second["reason"])
        self.assertEqual("0|1|0|2", (self.plan_dir / ".gate_last_progress").read_text().strip())
        (self.plan_dir / "ledger-c.jsonl").write_text('{"tick":3}\n', encoding="utf-8")
        self.assert_no_block(self.run_gate(gate=True, cap=2))

    def test_legacy_stall_baseline_allows_later_solo_progress(self) -> None:
        self.write_plan()
        self.set_mode("autonomous gate")
        self.set_blocks(1)
        (self.plan_dir / ".gate_last_ledger").write_text("1\n", encoding="ascii")
        (self.plan_dir / "ledger-main.jsonl").write_text('{"tick":1}\n', encoding="utf-8")
        self.add_progress_line("already recorded")
        self.assert_no_block(self.run_gate(gate=True, cap=3))

        self.add_progress_line("new work")
        resumed = self.parse_block(self.run_gate(gate=True, cap=3).stdout)
        self.assertIn("gate block 2/3", resumed["reason"])

    def test_legacy_ledger_movement_preserves_the_existing_counter(self) -> None:
        self.write_plan()
        self.set_mode("autonomous gate")
        self.set_blocks(1)
        (self.plan_dir / ".gate_last_ledger").write_text("1\n", encoding="ascii")
        (self.plan_dir / "ledger-main.jsonl").write_text('{"tick":1}\n{"tick":2}\n', encoding="utf-8")

        result = self.parse_block(self.run_gate(gate=True, cap=3).stdout)
        self.assertIn("gate block 2/3", result["reason"])

    def test_gate_state_write_failures_allow_stop(self) -> None:
        self.write_plan()
        self.set_mode("autonomous gate")
        names = (".stop_blocks", ".gate_last_complete", ".gate_last_progress")
        for name in names:
            with self.subTest(state_file=name):
                for previous in names:
                    (self.plan_dir / previous).unlink(missing_ok=True)
                obstructed = self.plan_dir / name
                obstructed.mkdir()
                try:
                    result = self.run_gate(gate=True)
                    self.assert_no_block(result)
                    self.assertEqual("", result.stderr)
                finally:
                    obstructed.rmdir()

    def test_gate_sidecars_do_not_follow_symlinks(self) -> None:
        self.write_plan()
        self.set_mode("autonomous gate")
        target = self.tmp / "outside-marker"
        target.write_text("unrelated\n", encoding="ascii")
        for name in (".gate_last_complete", ".gate_last_progress"):
            with self.subTest(state_file=name):
                link = self.plan_dir / name
                try:
                    link.symlink_to(target)
                except OSError as error:
                    self.skipTest(f"symlink unavailable: {error}")
                try:
                    self.assert_no_block(self.run_gate(gate=True))
                    self.assertEqual("unrelated\n", target.read_text(encoding="ascii"))
                finally:
                    link.unlink()

    def test_gate_does_not_count_symlinked_progress_log(self) -> None:
        self.write_plan()
        self.set_mode("autonomous gate")
        target = self.tmp / "outside-log"
        target.touch()
        try:
            (self.plan_dir / "progress.md").symlink_to(target)
        except OSError as error:
            self.skipTest(f"symlink unavailable: {error}")
        self.parse_block(self.run_gate(gate=True).stdout)
        target.write_text("unrelated\n", encoding="ascii")

        self.assert_no_block(self.run_gate(gate=True))

    def test_multi_turn_sequence_holds_then_releases(self) -> None:
        # Issue #376 acceptance: one Stop sequence across several turns, each
        # turn asserted on its own. Block, advance the log, start the next
        # phase with a new budget, then release the unchanged turn.
        self.write_plan(phase1_status="in_progress")
        self.set_mode("autonomous gate")
        self.set_blocks(0)

        self.assertEqual("block", self.parse_block(self.run_gate(gate=True).stdout)["decision"])

        self.add_progress_line()
        second = self.parse_block(self.run_gate(gate=True).stdout)
        self.assertEqual("block", second["decision"])
        self.assertIn("gate block 2/20", second["reason"])

        # The turn that finishes phase 1: the phase changed, so the run keeps
        # going with a fresh budget instead of stalling.
        self.write_plan(phase1_status="complete", phase2_status="in_progress")
        third = self.parse_block(self.run_gate(gate=True).stdout)
        self.assertEqual("block", third["decision"])
        self.assertIn("Phase 2: Test", third["reason"])
        self.assertIn("gate block 1/20", third["reason"])

        # A turn with no plan change at all: allow the stop.
        self.assert_no_block(self.run_gate(gate=True))

    # -- .mode token parse (platform-critical, counterpart to inject-plan.sh) --
    def test_autonomous_gate_token_activates_gate(self) -> None:
        # The gated marker is two space-separated tokens, 'autonomous gate'.
        # check-complete guard 1 must detect the 'gate' token inside it and arm
        # the gate. (inject-plan.sh parses the same marker; that side is pinned in
        # test_hook_body_v240.py ModeTokenParseTests. Both must agree on the token
        # grammar so a gated plan behaves consistently across the two scripts.)
        self.write_plan(phase1_status="in_progress")
        self.set_mode("autonomous gate")
        self.set_blocks(0)
        result = self.run_gate(gate=True, stop_hook_active=False)
        obj = self.parse_block(result.stdout)
        self.assertEqual("block", obj["decision"])

    def test_autonomous_only_token_does_not_gate(self) -> None:
        # 'autonomous' without 'gate' is not gated mode: guard 1 must keep it
        # advisory. This pins that the parse keys off the 'gate' token specifically.
        self.write_plan(phase1_status="in_progress")
        self.set_mode("autonomous")
        self.set_blocks(0)
        result = self.run_gate(gate=True, stop_hook_active=False)
        self.assert_no_block(result)


def have_powershell() -> bool:
    return shutil.which("pwsh") is not None or shutil.which("powershell") is not None


@unittest.skipUnless(have_powershell(), "PowerShell not available on this platform")
class PowerShellGateDecisionTableTests(_GateDecisionTableCases, unittest.TestCase):
    """The same decision table through check-complete.ps1 -Gate.

    Issue #376 acceptance requires both routes: the two scripts write the same
    sidecars, so a fix that only lands in one leaves the other stalling.
    """

    def run_gate(self, gate: bool, stop_hook_active: bool = False, cap: int | None = None):
        executable = shutil.which("pwsh") or shutil.which("powershell")
        args = [executable, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                "-File", str(CHECK_COMPLETE_PS1)]
        if gate:
            args.append("-Gate")
        env = dict(self.env)
        if cap is not None:
            env["PWF_GATE_CAP"] = str(cap)
        return subprocess.run(
            args,
            cwd=str(self.tmp),
            text=True,
            encoding="utf-8",
            capture_output=True,
            input=json.dumps({"stop_hook_active": stop_hook_active}),
            env=env,
            check=False,
        )

    def run_gated_init(self):
        executable = shutil.which("pwsh") or shutil.which("powershell")
        return subprocess.run(
            [executable, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
             "-File", str(SCRIPTS_DIR / "init-session.ps1"), "-Gated"],
            cwd=self.plan_dir, env=self.env, capture_output=True,
        )


@unittest.skipUnless(have_sh(), "sh not available on this platform")
class GateDecisionTableTests(_GateDecisionTableCases, unittest.TestCase):
    """The same decision table through check-complete.sh --gate."""


if __name__ == "__main__":
    unittest.main()
