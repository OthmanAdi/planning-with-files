#!/usr/bin/env python3
"""One-process fast path for the Claude Code plugin's untracked Stop event.

Same answer and same gate counters as `sh scripts/gate-stop.sh` wrapped by
claude-hook.sh, without the fork per tool that makes that chain slow under Git
Bash. scripts/check-complete.sh --gate stays the reference, and
tests/test_stop_fast_path.py compares both routes, output and sidecar files.

Tracked stops (any PWF_GUARD_* variable) never come here. claude-hook.sh sends
them to gate-stop.sh, which answers read-only.

Exit status 0 means stdout is the complete answer, possibly empty. Any other
status means nothing was printed and no gate state was touched, so the launcher
can run the shell chain with the same payload. Once the counters are in play
this file always answers: a fallback after a write would count one block twice.

Plan selection and the Markdown grammar come from scripts/inject-plan.py. Like
that file: Python 3.6 or newer, standard library only, run with `python -I -B`.
"""

import os
import re
import runpy
import sys
import tempfile

SCRIPTS = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "scripts")
TAG = "[planning-with-files] "
INT_MAX = 2 ** 63 - 1  # `[ N -ge 0 ]` in the shell fails above this.

_PHASE_RE = re.compile(br"^ {0,3}###[ \t]+Phase(?:[ \t]|$)")
_MALFORMED_RE = re.compile(br"^ {0,3}###[ \t]+Phase(?:[0-9:]|-[0-9])")
_HEADING_RE = re.compile(br"^ {0,3}#{1,3}(?:[ \t]|$)")
_STATUS_RE = re.compile(
    br"\*\*Status:\*\*[ \t]+(pending|in_progress|complete)(?![A-Za-z0-9_])"
    br"|\[(pending|in_progress|complete)\]")
_CHECKED_RE = re.compile(
    br"[ \t]*(?:(?:[-+*]|[0-9]{1,9}[.)])[ \t]+)+\[[xX]\](?:[ \t]|$)")
_GATE_RE = re.compile(br"(?:^|\s)gate(?:\s|$)")
_ACTIVE_RE = re.compile(br'"stop_hook_active"\s*:\s*true')


class Counts(object):
    def __init__(self):
        self.total = self.complete = self.in_progress = self.pending = 0
        self.checked_items = 0
        self.unknown = False            # unreadable plan or ambiguous structure
        self.unchecked_phase = False    # marked complete, still has open items
        self.active_heading = b""
        self.active_has_open_item = False


def count_phases(data, lists):
    """The awk program of check-complete.sh."""
    counts = Counts()
    phase = None

    def finish():
        if phase is None:
            return
        statuses = phase["statuses"]
        reopened = statuses == [b"complete"] and phase["open"]
        if reopened:
            counts.unchecked_phase = True
        elif statuses == [b"complete"]:
            counts.complete += 1
        elif statuses == [b"pending"]:
            counts.pending += 1
        if reopened or b"in_progress" in statuses:
            counts.in_progress += 1
            if not counts.active_heading:
                counts.active_heading = phase["heading"]
                counts.active_has_open_item = reopened

    if data.startswith(b"\xef\xbb\xbf"):
        data = data[3:]
    records = data.split(b"\n")
    terminated = records[-1] == b""
    if terminated:
        records.pop()
    for index, line in enumerate(records):
        # Git for Windows' gawk drops one carriage return before the program does.
        if os.name == "nt" and (index < len(records) - 1 or terminated) and line.endswith(b"\r"):
            line = line[:-1]
        if line.endswith(b"\r"):
            line = line[:-1]
        in_comment = lists.comment
        unchecked = lists.task_state(line)
        if unchecked is None:
            continue
        visible = lists.visible
        if _MALFORMED_RE.match(visible):
            finish()
            phase = None
            counts.unknown = True
            continue
        if _PHASE_RE.match(visible):
            finish()
            counts.total += 1
            phase = {"heading": visible, "statuses": [], "open": False}
        elif _HEADING_RE.match(visible):
            finish()
            phase = None
        if phase is not None:
            phase["statuses"] += [a or b for a, b in _STATUS_RE.findall(visible)]
            if unchecked:
                phase["open"] = True
            if _CHECKED_RE.match(visible if in_comment else line):
                counts.checked_items += 1
    finish()
    if lists.fence:
        counts.unknown = True
    return counts


def advisory(counts):
    if counts.unknown:
        return [TAG + "Plan format or read error: phase completion unavailable."]
    if counts.complete == counts.total:
        return []
    lines = [TAG + "Task in progress (%d/%d phases complete). Update progress.md before stopping."
             % (counts.complete, counts.total)]
    if counts.unchecked_phase:
        lines.append(TAG + "A phase marked complete still has unchecked checklist items. "
                     "Verify the remaining work or update the phase status.")
    if counts.in_progress:
        lines.append(TAG + "%d phase(s) still in progress." % counts.in_progress)
    if counts.pending:
        lines.append(TAG + "%d phase(s) pending." % counts.pending)
    return lines


def number(data, default):
    if not data.isdigit():
        return default
    # Avoid Python's decimal conversion limit, including on zero-padded
    # counters. Callers handle overflow differently for caps and state.
    digits = data.lstrip(b"0") or b"0"
    return int(digits) if len(digits) <= len(str(INT_MAX)) else INT_MAX + 1


class Stop(object):
    def __init__(self, twin, env):
        self.twin = twin
        self.env = env
        self.plan_dir = ""

    def select(self):
        """Set plan_dir. Return a refusal notice, or None when selection is done."""
        twin, env = self.twin, self.env
        pin, plan_id = env.get("PWF_PLAN_ROOT", ""), env.get("PLAN_ID", "")
        selected = twin["resolve_plan_dir"](env)[1]
        if not selected and not plan_id:
            root = pin or "."
            if not pin or (twin["pin_is_absolute"](pin) and twin["is_dir"](pin)):
                if twin["plan_is_ambiguous"](root + "/.planning", root):
                    return ""
                if pin and not self.has_named_plan(pin + "/.planning"):
                    selected = pin  # resolve-plan-dir.sh --include-pinned-root
        if selected and twin["is_file"](selected + "/task_plan.md"):
            self.plan_dir = selected
        elif plan_id or pin:
            return (TAG + "An explicit PLAN_ID or PWF_PLAN_ROOT did not resolve to a plan; "
                    "no completion state was read and no other plan was substituted.")
        elif twin["is_file"]("task_plan.md"):
            self.plan_dir = "."
        else:
            return ""
        return None

    def has_named_plan(self, plan_root):
        """A named plan or any pointer forbids falling back to a pinned root plan."""
        twin = self.twin
        if os.path.lexists(plan_root + "/.active_plan"):
            return True
        try:
            names = os.listdir(plan_root)
        except OSError:
            return False
        return any(twin["slug_is_valid"](name) and not twin["is_link"](plan_root + "/" + name)
                   and twin["is_file"](plan_root + "/" + name + "/task_plan.md") for name in names)

    def gated(self):
        for folder in (self.plan_dir, self.env.get("PWF_PLAN_ROOT") or "."):
            path = folder + "/.mode"
            if not self.twin["is_file"](path):
                continue
            try:
                data = self.twin["read_bytes"](path)
            except OSError:
                continue
            if _GATE_RE.search(data[3:] if data.startswith(b"\xef\xbb\xbf") else data):
                return True
        return False

    # -- Gate sidecars. OSError means "state unavailable" and allows the stop. --

    def check_state(self, path):
        if self.twin["is_link"](path) or (os.path.exists(path) and not os.path.isfile(path)):
            raise OSError("unsafe gate state")

    def read_state(self, name):
        path = self.plan_dir + "/" + name
        self.check_state(path)
        if not os.path.isfile(path):
            return b""
        value = self.twin["read_bytes"](path).replace(b"\0", b"").rstrip(b"\n")
        return value[:-1] if value.endswith(b"\r") else value

    def write_state(self, name, value):
        path = self.plan_dir + "/" + name
        self.check_state(path)
        fd, temp = tempfile.mkstemp(prefix=name + ".", dir=self.plan_dir)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(value + b"\n")
            umask = os.umask(0)
            os.umask(umask)
            try:
                os.chmod(temp, 0o666 & ~umask)
            except OSError:
                pass
            self.check_state(path)
            os.replace(temp, path)
        except BaseException:
            os.unlink(temp)
            raise

    def lines(self, name):
        path = self.plan_dir + "/" + name
        if self.twin["is_link"](path) or not os.path.isfile(path):
            return 0
        try:
            return self.twin["line_count"](self.twin["read_bytes"](path))
        except OSError:
            return 0

    def ledger_lines(self):
        try:
            names = os.listdir(self.plan_dir)
        except OSError:
            return 0
        return sum(self.lines(name) for name in names
                   if name.startswith("ledger-") and name.endswith(".jsonl"))

    def advanced(self, counts, blocks, previous):
        """Return (marker for this stop, whether work moved since the last block)."""
        if self.env.get("PWF_GATE_PROGRESS") == "outcomes":
            now = b"outcomes|%d|%d" % (counts.complete, counts.checked_items)
            old = re.match(br"outcomes\|([0-9]+)\|([0-9]+)\Z", previous)
            if old:
                return now, (counts.complete > number(old.group(1), INT_MAX)
                             or counts.checked_items > number(old.group(2), INT_MAX))
            if blocks:
                # Switching from line counts sets a baseline without spending a turn.
                self.write_state(".gate_last_progress", now)
            return now, not blocks
        fields = b"%d|%d|%d|" % (counts.complete, counts.in_progress, self.lines("progress.md"))
        now = fields + b"%d" % self.ledger_lines()
        if blocks and not re.match(br"[0-9]+(?:\|[0-9]+){3}\Z", previous):
            # Older versions recorded only worker ledger lines.
            try:
                ledger = self.read_state(".gate_last_ledger")
            except OSError:
                ledger = b""
            previous = fields + (ledger if ledger.isdigit() else b"0")
            self.write_state(".gate_last_progress", previous)
        return now, now != previous

    def gate(self, counts):
        """Return (block JSON, advisory lines to append)."""
        cap = os.fsencode(self.env.get("PWF_GATE_CAP") or "20")
        limit = number(cap, INT_MAX + 1)
        if limit > INT_MAX:
            cap, limit = b"20", 20
        if limit == 0:
            return b"", []
        blocks = number(self.read_state(".stop_blocks"), 0)
        if blocks > INT_MAX:
            raise OSError("gate counter out of range")
        previous = self.read_state(".gate_last_progress")
        complete_was = self.read_state(".gate_last_complete")
        # A newly completed phase earns a new budget. Record a lower count too,
        # so completing a reopened phase again is seen as progress.
        if complete_was != b"%d" % counts.complete:
            if counts.complete > number(complete_was, INT_MAX):
                self.write_state(".stop_blocks", b"0")
                blocks = 0
            self.write_state(".gate_last_complete", b"%d" % counts.complete)
        marker, advanced = self.advanced(counts, blocks, previous)
        if blocks >= limit:
            return b"", [TAG + "gate cap reached (%d/%s) \u2014 allowing stop." % (blocks, cap.decode("ascii"))]
        if blocks and not advanced:
            return b"", [TAG + "no progress since last gate block \u2014 allowing stop."]
        self.write_state(".gate_last_progress", marker)
        self.write_state(".stop_blocks", b"%d" % (blocks + 1))
        phase = re.sub(br"^ *###[ \t]+", b"", counts.active_heading)
        state = b"has unchecked checklist items" if counts.active_has_open_item else b"is in_progress"
        return (b'{"decision":"block","reason":"[planning-with-files] Gated plan incomplete: phase \''
                + self.twin["json_string"](phase) + b"' " + state
                + b" (%d/%d complete, gate block %d/%s). " % (counts.complete, counts.total, blocks + 1, cap)
                + b'Finish or update the plan, then stop."}\n'), []

    def run(self, payload):
        notice = self.select()
        if notice is not None:
            return self.message([notice] if notice else [])
        try:
            plan = self.twin["read_bytes"](self.plan_dir + "/task_plan.md")
        except OSError:
            counts = Counts()
            counts.unknown = True
        else:
            counts = count_phases(plan, self.twin["_MarkdownLists"]())
        if not counts.total and not counts.unknown:
            return b""
        lines = advisory(counts)
        if not self.gated():
            return self.message(lines)
        if (self.env.get("PWF_GATE_PROGRESS") == "outcomes"
                and os.path.lexists(self.plan_dir + "/.pwf-verification.json")):
            return b""  # A tracked outcome needs the explicit guard.
        if _ACTIVE_RE.search(payload.replace(b"\0", b"")) or not counts.in_progress:
            return self.message(lines)
        try:
            block, extra = self.gate(counts)
        except Exception:
            # Counters may already have moved, so never hand over to the shell.
            block, extra = b"", [TAG + "gate state unavailable -- allowing stop."]
        return block or self.message(lines + extra)

    def message(self, lines):
        if not lines:
            return b""
        text = "\n".join(lines).encode("utf-8")
        return b'{"systemMessage":"' + self.twin["json_string"](text) + b'"}\n'


def main():
    try:
        # Without these siblings gate-stop.sh has its own, older fallbacks.
        for name in ("gate-stop.sh", "check-complete.sh", "resolve-plan-dir.sh"):
            if not os.path.isfile(os.path.join(SCRIPTS, name)):
                return 3
        twin = runpy.run_path(os.path.join(SCRIPTS, "inject-plan.py"))
        output = Stop(twin, os.environ).run(sys.stdin.buffer.read())
    except BaseException:  # Includes SystemExit from a helper that cannot load.
        return 3
    try:
        sys.stdout.buffer.write(output)
        sys.stdout.buffer.flush()
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
