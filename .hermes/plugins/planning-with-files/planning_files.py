from contextlib import contextmanager
from dataclasses import dataclass, field
import datetime as _dt
import hashlib
import os
import re
import secrets
import shutil
import stat
import tempfile
import unicodedata
from pathlib import Path
from typing import Any

from .constants import PLANNING_FILES, PLAN_PREVIEW_LINES, PROGRESS_TAIL_LINES
from .paths import (
    MULTIPLE_PLANS_MESSAGE,
    _slug_plan_dir,
    attestation_path_for,
    multiple_plans_require_selector,
    plan_id_for,
    resolve_plan_dir,
    resolve_skill_dir,
)


_CONTROL_CHARS = re.compile(r"[\x01-\x1f]")


def tail_lines(path: Path, limit: int) -> str:
    if not path.exists():
        return ""
    lines = path.read_text(encoding="utf-8").splitlines()
    return "\n".join(lines[-limit:])


def head_lines(path: Path, limit: int) -> str:
    if not path.exists():
        return ""
    lines = path.read_text(encoding="utf-8").splitlines()
    return "\n".join(lines[:limit])


def _fold_accents(name: str) -> str:
    unaccented = re.sub(r"[\u0300-\u036f]", "", unicodedata.normalize("NFD", name))
    return unicodedata.normalize("NFC", unaccented)


def slugify(name: str) -> str:
    """Same transform as init-session.sh: accents off, lowercase, non-alphanumerics to dashes, 40 chars."""
    lowered = _fold_accents(name).lower()
    dashed = re.sub(r"[^a-z0-9]", "-", lowered)
    dashed = re.sub(r"-{2,}", "-", dashed).strip("-")
    return dashed[:40]


def _copy_templates(plan_dir: Path, templates_dir: Path, template: str) -> list[str]:
    created: list[str] = []
    for name in PLANNING_FILES:
        dest = plan_dir / name
        if dest.exists():
            continue
        if template != "default":
            prefixed = templates_dir / f"{template}_{name}"
            source = prefixed if prefixed.exists() else templates_dir / name
        else:
            source = templates_dir / name
        if source.exists():
            shutil.copy2(source, dest)
        else:
            dest.write_text("", encoding="utf-8")
        created.append(name)
    return created


def ensure_planning_files(project_dir: Path, template: str = "default") -> dict[str, Any]:
    """Legacy root-mode initialization: the three files in the project root."""
    skill_root = resolve_skill_dir(project_dir)
    created = _copy_templates(project_dir, skill_root / "templates", template)
    return {
        "project_dir": str(project_dir),
        "created": created,
        "existing": [name for name in PLANNING_FILES if (project_dir / name).exists()],
        "skill_root": str(skill_root),
    }


@contextmanager
def _attestation_writer(project_dir: Path, plan_dir: Path):
    target = attestation_path_for(project_dir, plan_dir)
    lock = target.with_name(target.name + ".writer-lock")
    claim = os.open(lock, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        yield target
    finally:
        try:
            held = os.fstat(claim)
        finally:
            os.close(claim)
        try:
            if os.path.samestat(held, lock.lstat()):
                lock.unlink()
        except FileNotFoundError:
            pass


def _write_locked_attestation(plan_dir: Path, target: Path) -> str:
    plan_file = plan_dir / "task_plan.md"
    digest = hashlib.sha256(plan_file.read_bytes()).hexdigest()
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_text(digest + "\n", encoding="ascii")
    os.replace(tmp, target)
    return digest


def write_attestation(project_dir: Path, plan_dir: Path) -> str:
    with _attestation_writer(project_dir, plan_dir) as target:
        return _write_locked_attestation(plan_dir, target)


def apply_v3_mode(project_dir: Path, plan_dir: Path, mode: str) -> dict[str, Any]:
    """Write the v3 markers init-session.sh writes: counter reset, nonce, .mode, attestation."""
    if mode not in {"autonomous", "gated"}:
        raise ValueError(f"unknown mode: {mode!r} (expected autonomous or gated)")
    with _attestation_writer(project_dir, plan_dir) as target:
        _write_gate_state(plan_dir / ".stop_blocks", "0")
        for name in (".gate_last_progress", ".gate_last_complete", ".gate_last_ledger"):
            try:
                (plan_dir / name).unlink()
            except FileNotFoundError:
                pass
        (plan_dir / ".nonce").write_text(secrets.token_hex(8) + "\n", encoding="ascii")
        marker = "autonomous gate\n" if mode == "gated" else "autonomous\n"
        (plan_dir / ".mode").write_text(marker, encoding="ascii")
        digest = _write_locked_attestation(plan_dir, target)
        return {"marker": marker.strip(), "attestation": digest}




def _active_plan_pointer_error(planning_root: Path) -> str | None:
    pointer = planning_root / ".active_plan"
    if not pointer.exists() and not pointer.is_symlink():
        return None
    try:
        stat = pointer.lstat()
        resolved = pointer.resolve(strict=True)
        resolved.relative_to(planning_root.resolve(strict=True))
    except (OSError, ValueError):
        return f"refusing to replace unsafe active plan pointer: {pointer}"
    if pointer.is_symlink() or not pointer.is_file() or stat.st_nlink > 1:
        return f"refusing to replace unsafe active plan pointer: {pointer}"
    return None


def _write_active_plan(planning_root: Path, plan_id: str) -> str | None:
    pointer = planning_root / ".active_plan"
    unsafe = _active_plan_pointer_error(planning_root)
    if unsafe:
        return unsafe
    temp = planning_root / f".active_plan.{os.getpid()}.{secrets.token_hex(4)}.tmp"
    fd: int | None = None
    try:
        fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            fd = None
            handle.write(plan_id + "\n")
        os.replace(temp, pointer)
        return None
    except OSError as exc:
        return f"could not safely update active plan pointer: {exc}"
    finally:
        if fd is not None:
            os.close(fd)
        try:
            temp.unlink()
        except FileNotFoundError:
            pass

def init_plan(
    project_dir: Path,
    *,
    name: str = "",
    template: str = "default",
    mode: str = "",
) -> dict[str, Any]:
    """Create planning files in root mode or, with a name, in an isolated slug directory.

    Mirrors init-session.sh: a name creates ``.planning/YYYY-MM-DD-<slug>/``
    and records it in ``.planning/.active_plan``; ``mode`` (``autonomous`` or
    ``gated``) writes the v3 markers and attests the fresh plan. Existing
    files are never overwritten.
    """
    skill_root = resolve_skill_dir(project_dir)
    templates_dir = skill_root / "templates"
    if template not in {"default", "analytics"}:
        template = "default"
    normalized_mode = (mode or "").strip().lower()
    if normalized_mode in {"", "legacy", "none"}:
        normalized_mode = ""
    elif normalized_mode == "gate":
        normalized_mode = "gated"
    if normalized_mode not in {"", "autonomous", "gated"}:
        return {"ok": False, "error": f"unknown mode: {mode}", "project_dir": str(project_dir)}

    name = (name or "").strip()
    if name:
        planning_root = project_dir / ".planning"
        planning_root.mkdir(parents=True, exist_ok=True)
        pointer_error = _active_plan_pointer_error(planning_root)
        if pointer_error:
            return {"ok": False, "error": pointer_error, "project_dir": str(project_dir)}
        today = _dt.date.today().isoformat()
        slug = slugify(name)
        if slug:
            # A folded name can match a different task in either creation order.
            # Only ordinary names can resume an existing, unmarked daily ID.
            base = f"{today}-{slug}"
            folded = _fold_accents(name) != name
            counter = 1
            while True:
                plan_dir = planning_root / (base if counter == 1 else f"{base}-{counter}")
                try:
                    plan_dir.mkdir()
                except FileExistsError:
                    if (
                        counter == 1 and not folded
                        and _slug_plan_dir(planning_root, base) is not None
                        and not os.path.lexists(plan_dir / ".generated-id")
                    ):
                        break
                    counter += 1
                    continue
                if folded or counter > 1:
                    (plan_dir / ".generated-id").touch(exist_ok=False)
                break
        else:
            # A generated ID always starts a new plan, even if a name already uses that ID.
            for _ in range(8):
                plan_dir = planning_root / f"{today}-untitled-{secrets.token_hex(4)}"
                try:
                    plan_dir.mkdir()
                    break
                except FileExistsError:
                    continue
            else:
                return {"ok": False, "error": "could not allocate a new plan ID", "project_dir": str(project_dir)}
        plan_id = plan_dir.name
        write_error = _write_active_plan(planning_root, plan_id)
        if write_error:
            return {"ok": False, "error": write_error, "project_dir": str(project_dir)}
    else:
        plan_dir = project_dir
        plan_id = "root"

    created = _copy_templates(plan_dir, templates_dir, template)
    result: dict[str, Any] = {
        "ok": True,
        "project_dir": str(project_dir),
        "plan_dir": str(plan_dir),
        "plan_id": plan_id,
        "created": created,
        "existing": [n for n in PLANNING_FILES if (plan_dir / n).exists()],
        "skill_root": str(skill_root),
        "mode": normalized_mode or "legacy",
    }
    if normalized_mode:
        result.update(apply_v3_mode(project_dir, plan_dir, normalized_mode))
    return result


def phase_counts(task_plan: str) -> dict[str, int]:
    lines, tasks, invalid_structure = _unfenced_lines(task_plan)
    phases = _plan_phases(lines, tasks, ignore_case=True)
    counts = _phase_totals(phases, invalid_structure)
    counts["failed"] = sum(phase.states in (["failed"], ["blocked"]) for phase in phases)
    if counts["total"] == 0 and not invalid_structure:
        for line in lines:
            stripped = line.strip()
            if not (stripped.startswith("|") and stripped.endswith("|")):
                continue
            cells = [cell.strip().lower() for cell in stripped.strip("|").split("|")]
            if len(cells) < 2 or cells[0] in {"phase", "error"} or set(cells[0]) == {"-"}:
                continue
            status = cells[1]
            if status in ("complete", "in_progress", "pending", "failed"):
                counts[status] += 1
                counts["total"] += 1
        if counts["total"] == 0:
            for state in ("complete", "in_progress", "pending"):
                counts[state] = sum(line.count(f"[{state}]") for line in lines)
                counts["total"] += counts[state]
    return counts


def count_error_rows(task_plan: str) -> int:
    in_errors_section = False
    rows = 0
    for line in task_plan.splitlines():
        stripped = line.strip()
        lowered = stripped.lower()
        if lowered.startswith("## errors encountered"):
            in_errors_section = True
            continue
        if in_errors_section and stripped.startswith("## "):
            break
        if not in_errors_section:
            continue
        if not (stripped.startswith("|") and stripped.endswith("|")):
            continue
        cells = [cell.strip().lower() for cell in stripped.strip("|").split("|")]
        if not cells or cells[0] == "error" or set(cells[0]) == {"-"}:
            continue
        rows += 1
    return rows


def extract_current_phase(task_plan: str) -> str:
    markdown = _MarkdownLists()
    in_section = False
    for line in task_plan.lstrip("\ufeff").splitlines():
        if markdown.comment:
            # Remove the closing marker before checking indentation. Masking
            # "--> " with four spaces would turn the label into a code block.
            _, close, line = line.partition("-->")
            if not close:
                continue
            markdown.comment = False
        if markdown.task_state(line) is None:
            continue
        candidate = markdown.visible.strip()
        if not in_section:
            in_section = candidate.lower() == "## current phase"
            continue
        if not candidate or candidate == "Name the phase currently being worked on.":
            continue
        if re.match(r"^#{1,6}(?:[ \t]|$)", candidate):
            break
        if candidate.endswith("-->") or candidate.startswith(("WHAT:", "WHY:", "EXAMPLE:")):
            continue
        return candidate
    visible, tasks, _ = _unfenced_lines(task_plan)
    phases = _plan_phases(visible, tasks, ignore_case=True)
    if phases:
        active = next((phase for phase in phases if phase.in_progress), phases[0])
        return "### " + active.heading
    for line in visible:
        stripped = line.strip()
        if not (stripped.startswith("|") and stripped.endswith("|")):
            continue
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        if len(cells) < 2 or cells[0].lower() == "phase" or set(cells[0]) == {"-"}:
            continue
        if cells[1].lower() == "in_progress":
            return cells[0]
    return "No phase found"


class _MarkdownLists:
    """Track list indentation so examples and nested tasks stay distinct."""
    _list_marker = re.compile(r"(?:[-+*]|[0-9]{1,9}[.)])([ \t]+|$)")
    _inline_token = re.compile(r"\\.|`+|<!--")

    def __init__(self):
        self.columns = []
        self.fence = ""
        self.fence_length = 0
        self.fence_base = 0
        self.comment = False

    def _visible_text(self, line):
        """Mask HTML comments outside escaped literals and inline code spans."""
        visible = []
        start = pos = 0
        while pos < len(line):
            if self.comment:
                end = line.find("-->", pos)
                pos = len(line) if end < 0 else end + 3
                visible.append(" " * (pos - start))
                self.comment = end < 0
                start = pos
                continue
            token = self._inline_token.search(line, pos)
            if token is None:
                break
            pos = token.end()
            if token[0].startswith("\\"):
                continue
            if token[0].startswith("`"):
                # An unmatched run of backticks is ordinary text.
                closer = re.search(r"(?<!`)" + token[0] + r"(?!`)", line[pos:])
                if closer:
                    pos += closer.end()
                continue
            visible.append(line[start:token.start()])
            start = token.start()
            self.comment = True
        if self.comment and start < len(line):
            visible.append(" " * (len(line) - start))
        else:
            visible.append(line[start:])
        return "".join(visible)

    def task_state(self, line):
        if self.comment:
            self.visible = self._visible_text(line)
            return self._markdown_state(self.visible)
        self.visible = line
        state = self._markdown_state(line)
        if state is None or "<!--" not in line:
            return state
        self.visible = self._visible_text(line)
        return state if self.visible.strip(" \t") else None

    def _markdown_state(self, line):
        """Return the task marker, an empty string for other text, or None for examples."""
        content = line.lstrip(" \t")
        indent_length = len(line) - len(content)
        indent = len(line[:indent_length].expandtabs(4))
        if self.fence:
            if content and indent < self.fence_base:
                self.fence = ""  # The containing list ended before its fence closed.
            else:
                marker = content.rstrip(" \t")
                if (indent <= self.fence_base + 3 and len(marker) >= self.fence_length
                        and marker == self.fence * len(marker)):
                    self.fence = ""
                return None
        if not content:
            return None
        while self.columns and self.columns[-1] > indent:
            self.columns.pop()
        base = self.columns[-1] if self.columns else 0
        if indent > base + 3:
            return None  # Indented code can't create a list or a task.
        if content.startswith(">"):
            return None
        pos = indent_length
        column = indent
        saw_item = False
        while True:
            item = self._list_marker.match(line, pos)
            if item is None:
                break
            saw_item = True
            marker_end = column + item.start(1) - pos
            tab_offset = marker_end % 4
            padding = len((" " * tab_offset + item[1]).expandtabs(4)) - tab_offset
            column = marker_end + padding
            pos = item.end()
            base = column if pos < len(line) and 1 <= padding <= 4 else marker_end + 1
            self.columns.append(base)
            if column > base + 3:
                return None
        content = line[pos:]
        if content.startswith(">"):
            return None
        marker = re.match(r"(`{3,}|~{3,})", content)
        if marker and (marker[1][:1] != "`" or "`" not in content[marker.end():]):
            self.fence = marker[1][:1]
            self.fence_length = len(marker[1])
            self.fence_base = base
            return None
        task = re.match(r"\[([ xX])\](?:[ \t]|$)", content) if saw_item else None
        return task[1] if task else ""


def _unfenced_lines(task_plan: str) -> tuple[list[str], dict[int, str], bool]:
    lines: list[str] = []
    tasks: dict[int, str] = {}
    markdown = _MarkdownLists()
    malformed_heading = False
    if task_plan.startswith("\ufeff"):
        task_plan = task_plan[1:]
    for line in task_plan.splitlines():
        task = markdown.task_state(line)
        if task is None:
            continue
        line = markdown.visible
        if re.match(r"^ {0,3}###[ \t]+Phase(?:[0-9:]|-[0-9])", line, re.IGNORECASE):
            malformed_heading = True
        if task:
            tasks[len(lines)] = task
        lines.append(line)
    return lines, tasks, bool(markdown.fence) or malformed_heading


@dataclass
class _Phase:
    heading: str
    states: list[str] = field(default_factory=list)
    unchecked: bool = False
    checked: int = 0

    @property
    def in_progress(self) -> bool:
        return "in_progress" in self.states or (self.states == ["complete"] and self.unchecked)


def _plan_phases(lines: list[str], tasks: dict[int, str], *, ignore_case: bool = False) -> list[_Phase]:
    flags = re.IGNORECASE if ignore_case else 0
    phases: list[_Phase] = []
    phase = None
    for index, line in enumerate(lines):
        heading = re.match(r"^ {0,3}###[ \t]+(Phase(?:[ \t].*)?)$", line, flags)
        if heading:
            phase = _Phase(heading[1])
            phases.append(phase)
        elif re.match(r"^ {0,3}#{1,3}(?:[ \t]|$)", line):
            phase = None
        if phase is not None:
            if tasks.get(index) == " ":
                phase.unchecked = True
            elif index in tasks:
                phase.checked += 1
            for match in re.finditer(r"\*\*Status:\*\*[ \t]+(pending|in_progress|complete|failed|blocked)(?![A-Za-z0-9_])|\[(pending|in_progress|complete|failed|blocked)\]", line, flags):
                phase.states.append((match[1] or match[2]).lower())
    return phases


def first_in_progress_phase(task_plan: str) -> str:
    _, active, _ = _gate_state(task_plan)
    return active.heading if active else ""


def _phase_totals(phases: list[_Phase], invalid_structure: bool) -> dict[str, int]:
    counts = {"total": len(phases), "complete": 0, "in_progress": 0, "pending": 0}
    for phase in phases:
        if phase.in_progress:
            counts["in_progress"] += 1
        elif phase.states == ["complete"]:
            counts["complete"] += 1
        elif phase.states == ["pending"]:
            counts["pending"] += 1
    if invalid_structure:
        counts["invalid_structure"] = True
    return counts


def _gate_state(task_plan: str) -> tuple[dict[str, int], _Phase | None, int]:
    lines, tasks, invalid_structure = _unfenced_lines(task_plan)
    phases = _plan_phases(lines, tasks)
    active = next((phase for phase in phases if phase.in_progress), None)
    return _phase_totals(phases, invalid_structure), active, sum(phase.checked for phase in phases)


def gate_counts(task_plan: str) -> dict[str, int]:
    """Count native statuses in real phases, retaining explicit active evidence."""
    counts, _, _ = _gate_state(task_plan)
    return counts


# The strictness-LOWERING mode tokens. Everything else raises strictness, and
# the root .mode floor (issue #238) treats the two halves in opposite
# directions, so a new token must be classified here deliberately.
_LOWERING_MODE_TOKENS = frozenset({"plan-guard-off"})


def _read_mode_file(directory: Path) -> list[str]:
    """Tokens of one directory's .mode; empty when absent or unreadable."""
    try:
        raw = (directory / ".mode").read_text(encoding="ascii", errors="strict")
    except (OSError, UnicodeError):
        return []
    return raw.split()


def mode_tokens(project_dir: Path, plan_dir: Path) -> list[str]:
    """Effective mode: the slug's .mode raised by the project root .mode FLOOR.

    A project makes attestation mandatory by committing a root .mode, which is
    a reviewed project setting. Reading only <plan-dir>/.mode let a slug plan
    silently exempt itself (issue #238): init_plan writes no .mode unless the
    operator asked for a mode, so creating a plan turned the project policy off
    in one agent-invocable call.

    Strictness-RAISING tokens (autonomous, gate, inject-smart) count when
    EITHER file carries them: a slug may go stricter than the project asked, it
    can never go looser. The strictness-LOWERING token (plan-guard-off) survives
    only when the slug carries it AND, where a root .mode exists, that file
    carries it too, so a slug cannot switch off a protection the project kept
    on.

    With no root .mode the result is exactly the slug's tokens, in the slug's
    own order, which is the invariant existing projects depend on. Root scope
    has no second source at all: <root>/.mode already IS the plan's .mode
    there.
    """
    slug = _read_mode_file(plan_dir)
    if plan_dir == project_dir:
        return slug
    # Presence of the file is what makes the root a policy statement, not the
    # tokens in it. A committed but empty root .mode still says "this project
    # reviewed its mode and asked for no relaxations", so a slug's
    # plan-guard-off does not survive it. Testing `not floor` instead would
    # treat an empty file like a missing one and diverge from inject-plan.sh,
    # which checks `[ -f "$ROOT_MODE_FILE" ]`.
    if not (project_dir / ".mode").is_file():
        return slug
    floor = _read_mode_file(project_dir)
    effective = [t for t in slug if t not in _LOWERING_MODE_TOKENS or t in floor]
    effective.extend(t for t in floor if t not in _LOWERING_MODE_TOKENS and t not in effective)
    return effective


def _read_gate_state(path: Path) -> str | None:
    """Read a small regular sidecar; reject special files and oversized state."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode):
        raise OSError("unsafe gate state file")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    fd = os.open(path, flags)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError("unsafe gate state file")
        raw = os.read(fd, 129)
        if len(raw) > 128:
            raise OSError("oversized gate state file")
    finally:
        os.close(fd)
    try:
        return raw.decode("ascii").strip()
    except UnicodeError:
        return ""


def _read_counter(path: Path, fallback: int = 0) -> int:
    raw = _read_gate_state(path)
    return int(raw) if raw and raw.isascii() and raw.isdigit() else fallback


def _regular_file_line_count(path: Path) -> int:
    """Count lines without following links or reading special files."""
    try:
        if not stat.S_ISREG(path.lstat().st_mode):
            return 0
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
        fd = os.open(path, flags)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                return 0
            lines = 0
            last = b""
            while True:
                chunk = os.read(fd, 65536)
                if not chunk:
                    return lines + int(bool(last) and last != b"\n")
                lines += chunk.count(b"\n")
                last = chunk[-1:]
        finally:
            os.close(fd)
    except OSError:
        return 0


def ledger_line_count(plan_dir: Path) -> int:
    """Total lines across regular worker ledgers."""
    try:
        return sum(_regular_file_line_count(p) for p in plan_dir.glob("ledger-*.jsonl"))
    except OSError:
        return 0


def _progress_line_count(plan_dir: Path) -> int:
    return _regular_file_line_count(plan_dir / "progress.md")


def progress_fingerprint(plan_dir: Path, counts: dict[str, int]) -> str:
    """Completed phases, in-progress phases, progress and worker ledger lines."""
    return (f"{counts['complete']}|{counts['in_progress']}|"
            f"{_progress_line_count(plan_dir)}|{ledger_line_count(plan_dir)}")


def _write_gate_state(path: Path, value: str) -> None:
    """Atomically replace gate state without writing through a symlink."""
    try:
        if not stat.S_ISREG(path.lstat().st_mode):
            raise OSError("unsafe gate state file")
    except FileNotFoundError:
        pass
    fd, temp_name = tempfile.mkstemp(prefix=".gate-state-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="ascii", newline="\n") as handle:
            handle.write(value + "\n")
        try:
            if not stat.S_ISREG(path.lstat().st_mode):
                raise OSError("unsafe gate state file")
        except FileNotFoundError:
            pass
        os.replace(temp_name, path)
    finally:
        try:
            os.unlink(temp_name)
        except FileNotFoundError:
            pass


def evaluate_gate(project_dir: Path, plan_dir: Path) -> str | None:
    """The v3 completion gate decision table, in Python, for the Hermes pre_verify hook.

    Returns the continuation message when the stop must be held, otherwise
    None. Byte-for-byte the same guards as check-complete.sh --gate:

    1. The effective mode contains the ``gate`` token (explicit opt-in):
       <plan-dir>/.mode, or the project root .mode floor the slug cannot
       opt out of (issue #238), which is why the project root is a parameter.
    2. An in_progress phase exists; complete < total alone never blocks.
    3. (Hermes has no stop_hook_active field; the host bounds re-entry itself
       through agent.max_verify_nudges.)
    4. The block counter <plan-dir>/.stop_blocks is below the cap
       (PWF_GATE_CAP, default 20); a completed phase restarts the counter.
    5. The plan advanced since the previous block; a stall allows the stop.

    A block increments the counter and records the progress fingerprint,
    exactly as the shell gate does, so both routes share one state. In
    outcome mode only completed phases and checked tasks count as progress.
    """
    if os.environ.get("PLANNING_DISABLED", "") == "1":
        return None
    if "gate" not in mode_tokens(project_dir, plan_dir):
        return None
    outcomes = os.environ.get("PWF_GATE_PROGRESS") == "outcomes"
    if outcomes:
        # A tracked task needs an explicit verification guard. Never open
        # the receipt or infer permission from its contents.
        try:
            (plan_dir / ".pwf-verification.json").lstat()
        except FileNotFoundError:
            pass
        except OSError:
            return None
        else:
            return None
    try:
        task_plan = (plan_dir / "task_plan.md").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    counts, active, checked = _gate_state(task_plan)
    if active is None:
        return None
    cap_raw = os.environ.get("PWF_GATE_CAP", "").strip()
    cap = int(cap_raw) if (cap_raw.isascii() and cap_raw.isdigit()) else 20
    if cap == 0:
        return None
    counter_path = plan_dir / ".stop_blocks"
    complete_path = plan_dir / ".gate_last_complete"
    progress_path = plan_dir / ".gate_last_progress"
    try:
        blocks = _read_counter(counter_path)
        complete_prev = _read_counter(complete_path, -1)
        marker = _read_gate_state(progress_path) or ""
        # Reject unusable legacy state before making any changes.
        if not outcomes:
            legacy_ledger = _read_counter(plan_dir / ".gate_last_ledger")
    except OSError:
        return None
    complete_now = counts["complete"]
    try:
        if complete_prev >= 0 and complete_now > complete_prev:
            blocks = 0
            _write_gate_state(counter_path, "0")
        if complete_prev != complete_now:
            _write_gate_state(complete_path, str(complete_now))
    except OSError:
        return None

    if outcomes:
        progress_now = f"outcomes|{complete_now}|{checked}"
        previous = re.fullmatch(r"outcomes\|([0-9]+)\|([0-9]+)", marker)
        if blocks > 0 and not previous:
            # Switching modes establishes a baseline without buying a turn.
            try:
                _write_gate_state(progress_path, progress_now)
            except OSError:
                pass
            return None
        if blocks > 0 and complete_now <= int(previous[1]) and checked <= int(previous[2]):
            return None
    else:
        progress_now = progress_fingerprint(plan_dir, counts)
        parts = marker.split("|")
        if blocks > 0 and (len(parts) != 4 or not all(p.isascii() and p.isdigit() for p in parts)):
            # Legacy installs recorded only the ledger count at the last block.
            marker = "|".join(progress_now.split("|")[:3] + [str(legacy_ledger)])
            try:
                _write_gate_state(progress_path, marker)
            except OSError:
                return None
    if blocks >= cap or (blocks > 0 and progress_now == marker):
        return None
    phase_name = _CONTROL_CHARS.sub(" ", active.heading)
    phase_state = "has unchecked checklist items" if active.states == ["complete"] else "is in_progress"
    new_blocks = blocks + 1
    try:
        _write_gate_state(progress_path, progress_now)
        _write_gate_state(counter_path, str(new_blocks))
    except OSError:
        return None
    return (
        "[planning-with-files] Gated plan incomplete: phase '"
        f"{phase_name}' {phase_state} ({counts['complete']}/{counts['total']} complete, "
        f"gate block {new_blocks}/{cap}). Finish or update the plan, then stop."
    )


def summarize_status(project_dir: Path) -> dict[str, Any]:
    plan_dir = resolve_plan_dir(project_dir)
    if plan_dir is None:
        message = (
            MULTIPLE_PLANS_MESSAGE
            if multiple_plans_require_selector(project_dir)
            else "No planning files found. Run planning_with_files_init first."
        )
        return {
            "exists": False,
            "message": message,
            "project_dir": str(project_dir),
            "files": {
                "task_plan.md": False,
                "findings.md": (project_dir / "findings.md").exists(),
                "progress.md": (project_dir / "progress.md").exists(),
            },
        }
    task_plan_path = plan_dir / "task_plan.md"
    findings_path = plan_dir / "findings.md"
    progress_path = plan_dir / "progress.md"
    task_plan = task_plan_path.read_text(encoding="utf-8")
    counts = phase_counts(task_plan)
    tokens = mode_tokens(project_dir, plan_dir)
    return {
        "exists": True,
        "project_dir": str(project_dir),
        "plan_dir": str(plan_dir),
        "plan_id": plan_id_for(project_dir, plan_dir),
        "mode": " ".join(tokens) if tokens else "legacy",
        "attested": attestation_path_for(project_dir, plan_dir).is_file(),
        "current_phase": extract_current_phase(task_plan),
        "counts": counts,
        "files": {
            "task_plan.md": task_plan_path.exists(),
            "findings.md": findings_path.exists(),
            "progress.md": progress_path.exists(),
        },
        "recent_progress": tail_lines(progress_path, PROGRESS_TAIL_LINES),
        "plan_preview": head_lines(task_plan_path, PLAN_PREVIEW_LINES),
        "errors_logged": count_error_rows(task_plan),
    }
