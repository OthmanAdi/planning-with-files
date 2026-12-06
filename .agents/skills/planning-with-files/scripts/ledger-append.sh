#!/bin/sh
# planning-with-files: append one structured entry to the run-ledger (v3).
#
# The run-ledger is the machine layer of progress tracking: an append-only
# JSON-lines file per agent under the active plan dir. Workers append here;
# the orchestrator owns progress.md and task_plan.md. See architecture C3.
#
# Plan-dir resolution (via resolve-plan-dir.sh):
#   1. $PLAN_ID env var -> ./.planning/$PLAN_ID/
#   2. ./.planning/.active_plan
#   3. Newest ./.planning/<dir>/ by mtime
#   4. Legacy: project root (ledger lands beside ./task_plan.md)
#
# Usage:
#   sh scripts/ledger-append.sh <event> <summary> [options]
#
# Arguments:
#   <event>    one of: progress phase_complete error gate_block attest note
#   <summary>  free text, truncated to 200 chars, kept valid UTF-8,
#              newlines stripped
#
# Options:
#   --agent NAME      ledger owner (default "main"); sanitized to [A-Za-z0-9_-]
#   --phase N         phase number/name this entry concerns (default "")
#   --files f1,f2     comma-separated file list recorded as a JSON array
#
# Writes ONE JSON line to <plan-dir>/ledger-<agent>.jsonl:
#   {"tick":N,"ts":"ISO8601Z","agent":"...","phase":"...",
#    "event":"...","summary":"...","files":["..."]}
#
# tick = 1 + max tick across ALL ledger-*.jsonl in the plan dir, so concurrent
# agents share a monotonic counter and the stall detector (gate C2) sees one
# ordered stream.

set -u

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
RESOLVER="${SCRIPT_DIR}/resolve-plan-dir.sh"

VALID_EVENTS="progress phase_complete error gate_block attest note"

usage() {
    printf "Usage: %s <event> <summary> [--agent NAME] [--phase N] [--files f1,f2]\n" "$0" >&2
    printf "  event one of: %s\n" "${VALID_EVENTS}" >&2
}

resolve_plan_dir() {
    plan_dir=""
    if [ -f "${RESOLVER}" ]; then
        plan_dir="$(sh "${RESOLVER}" 2>/dev/null)"
        if [ -z "${plan_dir}" ] && [ "$(sh "${RESOLVER}" --check-ambiguity 2>/dev/null)" = "PWF_PLAN_AMBIGUOUS_V1" ]; then
            return 1
        fi
    fi
    if [ -n "${plan_dir}" ] && [ -d "${plan_dir}" ]; then
        printf "%s\n" "${plan_dir}"
        return 0
    fi
    # Explicit selectors are bindings, not hints (issue #237). This script
    # WRITES ledger rows into the plan dir it picks, so a legacy cwd fallback
    # after a rejected selector files another plan's run history.
    if [ -n "${PLAN_ID:-}" ] || [ -n "${PWF_PLAN_ROOT:-}" ]; then
        return 1
    fi
    # Legacy single-file mode: ledger lives beside ./task_plan.md at root.
    printf "%s\n" "."
    return 0
}

# Sanitize agent name to [A-Za-z0-9_-]; empty result falls back to "main".
sanitize_agent() {
    raw="$1"
    clean="$(printf '%s' "${raw}" | tr -cd 'A-Za-z0-9_-')"
    if [ -z "${clean}" ]; then
        clean="main"
    fi
    printf '%s' "${clean}"
}

# Escape a string for embedding inside a JSON string literal: backslash, double
# quote, and every bare control character JSON forbids. The single tr range
# 0x01-0x1F maps newline, CR, tab, vertical-tab (0x0B), form-feed (0x0C) and the
# rest of 0x01-0x08/0x0E-0x1F to spaces in one pass, matching the PS1
# ConvertTo-JsonString behavior so JSONL stays cross-platform parseable.
json_escape() {
    printf '%s' "$1" \
        | sed -e 's/\\/\\\\/g' -e 's/"/\\"/g' \
        | tr '\001-\037' ' '
}

# Emit $1 with any trailing incomplete UTF-8 sequence removed. GNU cut -c
# counts BYTES, so the 200 truncation below can clip a multibyte character and
# leave a tail that strict UTF-8 readers reject, poisoning the whole JSONL
# line. Preferred path: iconv -c drops every malformed byte (glibc, BSD/macOS,
# Git for Windows all ship it); its output is used whenever non-empty because
# GNU libiconv exits nonzero even after -c repaired the tail. Fallback: read
# the last <=4 bytes with od, count trailing continuation bytes (128-191),
# compare against the lead byte's declared length, drop the trailing character
# only when it is incomplete. A complete multibyte character at the boundary
# survives both paths. The fallback repairs truncation damage only; input that
# was invalid UTF-8 before truncation passes through unchanged.
utf8_trim_incomplete() {
    str="$1"
    if [ -z "${str}" ]; then
        return 0
    fi
    if command -v iconv >/dev/null 2>&1; then
        cleaned="$(printf '%s' "${str}" | iconv -f UTF-8 -t UTF-8 -c 2>/dev/null || true)"
        if [ -n "${cleaned}" ]; then
            printf '%s' "${cleaned}"
            return 0
        fi
        # Empty output for non-empty input: iconv missing the -c flag
        # (busybox) or a hard failure. Fall through to the byte-level trim.
    fi
    # The byte-level trim needs od, dd, and wc. On a PATH without them the
    # string passes through unchanged, the pre-repair behavior: an append
    # must never fail or lose the whole summary because a repair tool is
    # missing.
    if ! command -v od >/dev/null 2>&1 || ! command -v dd >/dev/null 2>&1; then
        printf '%s' "${str}"
        return 0
    fi
    # tr -cd normalizes BSD wc padding and yields empty when wc is absent.
    nbytes="$(printf '%s' "${str}" | wc -c 2>/dev/null | tr -cd '0-9')"
    if [ -z "${nbytes}" ] || [ "${nbytes}" -le 0 ]; then
        printf '%s' "${str}"
        return 0
    fi
    win=4
    if [ "${nbytes}" -lt 4 ]; then
        win="${nbytes}"
    fi
    # Last <win> bytes as decimal values, oldest first; a UTF-8 character is
    # at most 4 bytes, so the window always covers the trailing character.
    # shellcheck disable=SC2046
    set -- $(printf '%s' "${str}" | tail -c "${win}" | od -An -tu1 | tr '\n' ' ')
    last=""; prev1=""; prev2=""; prev3=""
    case $# in
        1) last="$1" ;;
        2) last="$2"; prev1="$1" ;;
        3) last="$3"; prev1="$2"; prev2="$1" ;;
        4) last="$4"; prev1="$3"; prev2="$2"; prev3="$1" ;;
        *) printf '%s' "${str}"; return 0 ;;
    esac
    cont=0
    lead=""
    for b in "${last}" "${prev1}" "${prev2}" "${prev3}"; do
        if [ -z "${b}" ]; then
            break
        fi
        if [ "${b}" -ge 128 ] && [ "${b}" -le 191 ]; then
            cont=$((cont + 1))
        else
            lead="${b}"
            break
        fi
    done
    have=$((cont + 1))
    strip=0
    if [ -z "${lead}" ]; then
        # 4+ trailing continuation bytes: invalid before truncation, keep.
        strip=0
    elif [ "${lead}" -lt 128 ]; then
        # Stray continuations after ASCII: invalid before truncation.
        strip="${cont}"
    elif [ "${lead}" -ge 194 ] && [ "${lead}" -le 223 ]; then
        if [ "${have}" -lt 2 ]; then strip="${have}"; fi
    elif [ "${lead}" -ge 224 ] && [ "${lead}" -le 239 ]; then
        if [ "${have}" -lt 3 ]; then strip="${have}"; fi
    elif [ "${lead}" -ge 240 ] && [ "${lead}" -le 244 ]; then
        if [ "${have}" -lt 4 ]; then strip="${have}"; fi
    else
        # 0xC0, 0xC1, 0xF5-0xFF are never valid UTF-8 lead bytes.
        strip="${have}"
    fi
    if [ "${strip}" -le 0 ]; then
        printf '%s' "${str}"
        return 0
    fi
    keep=$((nbytes - strip))
    if [ "${keep}" -le 0 ]; then
        return 0
    fi
    printf '%s' "${str}" | dd bs=1 count="${keep}" 2>/dev/null
    return 0
}

# Largest numeric tick already present across every ledger-*.jsonl in the dir.
# Greps the "tick":N field with sed (no jq), sorts numerically, takes the max.
# Missing/garbage files contribute nothing.
max_tick_in_dir() {
    dir="$1"
    max=0
    for f in "${dir}"/ledger-*.jsonl; do
        [ -f "${f}" ] || continue
        # Extract every "tick":<digits> value, one per line.
        ticks="$(sed -n 's/.*"tick"[[:space:]]*:[[:space:]]*\([0-9][0-9]*\).*/\1/p' "${f}" 2>/dev/null)"
        for t in ${ticks}; do
            if [ "${t}" -gt "${max}" ] 2>/dev/null; then
                max="${t}"
            fi
        done
    done
    printf '%s' "${max}"
}

iso_utc() {
    # ISO8601 UTC, second precision. GNU/BSD date both honor -u; fall back to
    # python, then a fixed epoch-zero marker that still parses as ISO8601.
    out="$(date -u +%Y-%m-%dT%H:%M:%SZ 2>/dev/null)"
    if [ -n "${out}" ]; then printf '%s' "${out}"; return 0; fi
    if command -v python3 >/dev/null 2>&1; then
        out="$(python3 -c "import datetime;print(datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'))" 2>/dev/null)"
        if [ -n "${out}" ]; then printf '%s' "${out}"; return 0; fi
    fi
    if command -v python >/dev/null 2>&1; then
        out="$(python -c "import datetime;print(datetime.datetime.utcnow().strftime('%Y-%m-%dT%H:%M:%SZ'))" 2>/dev/null)"
        if [ -n "${out}" ]; then printf '%s' "${out}"; return 0; fi
    fi
    printf '1970-01-01T00:00:00Z'
}

EVENT="${1:-}"
case "${EVENT}" in
    -h|--help|"")
        usage
        [ -z "${EVENT}" ] && exit 2 || exit 0
        ;;
esac
shift

SUMMARY="${1:-}"
if [ -z "${SUMMARY}" ]; then
    printf "[ledger] missing <summary> argument.\n" >&2
    usage
    exit 2
fi
shift

AGENT="main"
PHASE=""
FILES_CSV=""

while [ $# -gt 0 ]; do
    case "$1" in
        --agent)
            AGENT="${2:-}"
            shift 2 || { printf "[ledger] --agent needs a value.\n" >&2; exit 2; }
            ;;
        --phase)
            PHASE="${2:-}"
            shift 2 || { printf "[ledger] --phase needs a value.\n" >&2; exit 2; }
            ;;
        --files)
            FILES_CSV="${2:-}"
            shift 2 || { printf "[ledger] --files needs a value.\n" >&2; exit 2; }
            ;;
        *)
            printf "[ledger] unknown option: %s\n" "$1" >&2
            usage
            exit 2
            ;;
    esac
done

# Validate event against the allowlist.
valid=0
for e in ${VALID_EVENTS}; do
    if [ "${EVENT}" = "${e}" ]; then valid=1; break; fi
done
if [ "${valid}" -ne 1 ]; then
    printf "[ledger] invalid event '%s' (allowed: %s)\n" "${EVENT}" "${VALID_EVENTS}" >&2
    exit 2
fi

AGENT="$(sanitize_agent "${AGENT}")"

# Truncate summary to 200 BEFORE escaping (200 is a source-text budget).
# GNU cut -c counts bytes and can land mid-codepoint on multibyte input;
# BSD cut -c counts characters and clips cleanly. The trim removes any
# incomplete trailing UTF-8 sequence so the JSONL line stays valid UTF-8.
SUMMARY="$(printf '%s' "${SUMMARY}" | cut -c1-200)"
SUMMARY="$(utf8_trim_incomplete "${SUMMARY}")"

PLAN_DIR="$(resolve_plan_dir)" || {
    printf "[ledger-append] Plan selection was ambiguous or the selected plan could not be found. Set PLAN_ID or PWF_PLAN_ROOT to select a valid plan. Nothing was written.\n" >&2
    exit 1
}
LEDGER_FILE="${PLAN_DIR}/ledger-${AGENT}.jsonl"
LOCK_FILE="${PLAN_DIR}/.ledger_lock"

# Unix writers use descriptor-relative I/O and a persistent lock inode.
# The existing portable fallback remains for native Windows/MSYS only.
case "$(/usr/bin/uname -s 2>/dev/null || /bin/uname -s 2>/dev/null || uname -s 2>/dev/null)" in
    Linux|Darwin|FreeBSD|OpenBSD|NetBSD)
        py=""
        for candidate in "${PWF_TRUSTED_PYTHON:-}" /usr/bin/python3 /usr/local/bin/python3 /opt/homebrew/bin/python3; do
            case "$candidate" in /*) ;; *) continue ;; esac
            if [ -f "$candidate" ] && [ -x "$candidate" ]; then py="$candidate"; break; fi
        done
        if [ -z "$py" ]; then
            printf '[ledger] Set PWF_TRUSTED_PYTHON to the absolute path of a trusted Python 3 executable for Unix ledger writes.\n' >&2
            exit 1
        fi
        "$py" -I -B - "$PLAN_DIR" "${PWF_PLAN_ROOT:-$PWD}" "$AGENT" "$EVENT" "$SUMMARY" "$PHASE" "$FILES_CSV" <<'PWF_LEDGER_PY'
import datetime
import fcntl
import json
import os
import stat
import sys
import time
from contextlib import ExitStack

MAX_FILE = 262144
MAX_FILES = 32
MAX_ENTRY = 16384
MAX_TICK = 2**63 - 2
FLAGS = os.O_NOFOLLOW | os.O_NONBLOCK
plan, resolver_root, agent, event, summary, phase, files = sys.argv[1:]

def clean(value):
    value = value.encode("utf-8", "surrogateescape").decode("utf-8", "ignore")
    return "".join(" " if ord(c) < 32 else c for c in value)

def checked(fd, directory, name):
    info = os.fstat(fd)
    current = os.stat(name, dir_fd=directory, follow_symlinks=False)
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or info.st_uid != os.geteuid()
            or (info.st_dev, info.st_ino) != (current.st_dev, current.st_ino)):
        raise ValueError("unsafe ledger file")
    return info

def run(stack):
    os.umask(0o077)
    # The resolver emits paths spelled with the root pin or the shell's PWD.
    # Only the root may be an alias. Open each descendant without following links.
    root = os.path.realpath(os.environ.get("PWF_PLAN_ROOT") or ".")
    relative = os.path.relpath(plan, resolver_root) if os.path.isabs(plan) else plan
    if relative == ".." or relative.startswith("../"):
        raise ValueError("plan outside project")
    directory = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    stack.callback(os.close, directory)
    for part in relative.split(os.sep):
        if part == ".":
            continue
        directory = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                            dir_fd=directory)
        stack.callback(os.close, directory)

    # Never truncate or unlink the lock; all cooperating writers use one inode.
    lock = os.open(".ledger_lock", os.O_RDWR | os.O_CREAT | FLAGS, 0o600,
                   dir_fd=directory)
    stack.callback(os.close, lock)
    checked(lock, directory, ".ledger_lock")
    deadline = time.monotonic() + 5
    while True:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except BlockingIOError:
            if time.monotonic() >= deadline:
                raise TimeoutError("ledger lock timeout")
            time.sleep(0.05)
    checked(lock, directory, ".ledger_lock")

    name = "ledger-" + agent + ".jsonl"
    names = sorted(n for n in os.listdir(directory)
                   if n.startswith("ledger-") and n.endswith(".jsonl"))
    if len(names) + (name not in names) > MAX_FILES:
        raise SystemExit("[ledger] Plan capacity reached (32 ledgers). See the legacy ledger rollover in docs/legacy-ledger-rollover.md.")
    # Older writers had no file-size limit. Share the existing total scan budget
    # across their files so a large retained ledger does not block a continuation.
    remaining = MAX_FILE * MAX_FILES
    tick = 0
    for item in names:
        fd = os.open(item, os.O_RDONLY | FLAGS, dir_fd=directory)
        with os.fdopen(fd, "rb") as stream:
            info = checked(stream.fileno(), directory, item)
            if info.st_size > remaining:
                raise SystemExit("[ledger] Plan history exceeds 8 MiB. See the legacy ledger rollover in docs/legacy-ledger-rollover.md.")
            data = stream.read(info.st_size)
            if len(data) != info.st_size or stream.read(1):
                raise ValueError("ledger changed during read")
            remaining -= len(data)
        if data and not data.endswith(b"\n"):
            raise ValueError("incomplete ledger")
        for line in data.splitlines():
            row = json.loads(line)
            number = row.get("tick") if isinstance(row, dict) else None
            if type(number) is not int or not 0 < number <= MAX_TICK:
                raise ValueError("invalid ledger tick")
            tick = max(tick, number)

    if tick == MAX_TICK:
        raise SystemExit("[ledger] Plan tick limit reached. Record further work in a new plan.")
    row = {"tick": tick + 1,
           "ts": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "agent": agent, "phase": clean(phase), "event": event,
           "summary": clean(summary), "files": [clean(f) for f in files.split(",") if f]}
    data = (json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
    if len(data) > MAX_ENTRY:
        raise ValueError("ledger entry too large")
    if len(data) > remaining:
        raise SystemExit("[ledger] Plan capacity reached (8 MiB). See the legacy ledger rollover in docs/legacy-ledger-rollover.md.")
    # Under the plan lock, an absent name must be created exclusively. A
    # changed directory entry makes the scan stale; let the caller retry.
    created = name not in names
    flags = os.O_WRONLY | os.O_APPEND | FLAGS
    if created:
        flags |= os.O_CREAT | os.O_EXCL
    fd = os.open(name, flags, 0o600, dir_fd=directory)
    stack.callback(os.close, fd)
    info = checked(fd, directory, name)
    if info.st_size + len(data) > MAX_FILE:
        if info.st_size > MAX_FILE or len(names) == MAX_FILES:
            raise SystemExit("[ledger] Agent ledger capacity reached (256 KiB). See the legacy ledger rollover in docs/legacy-ledger-rollover.md.")
        raise SystemExit("[ledger] Agent ledger capacity reached (256 KiB). "
                         "Keep this ledger and retry with an unused --agent name.")
    # Existing files may have been created with a permissive umask.
    if not created:
        os.fchmod(fd, 0o600)
    before = info.st_size
    try:
        if os.write(fd, data) != len(data):
            raise OSError("short ledger write")
        os.fsync(fd)
    except OSError:
        checked(fd, directory, name)
        os.ftruncate(fd, before)
        if created and before == 0 and checked(fd, directory, name).st_size == 0:
            os.unlink(name, dir_fd=directory)
        raise
    return "[ledger] tick {} -> {} (event={} agent={})\n".format(
        tick + 1, os.path.join(plan, name), event, agent)

try:
    with ExitStack() as stack:
        status = run(stack)
except (OSError, ValueError, TypeError, UnicodeError, RecursionError):
    print("[ledger] Refused unsafe, unavailable, invalid or oversized ledger state.", file=sys.stderr)
    sys.exit(1)

# Release the lock before writing to a pipe that might block. The row is
# already committed, so a failed status write must not trigger a retry.
try:
    os.write(1, os.fsencode(status))
except OSError:
    pass
PWF_LEDGER_PY
        exit $?
        ;;
    MINGW*|MSYS*|CYGWIN*) ;;
    *)
        printf '[ledger] Unsupported platform for safe ledger writes.\n' >&2
        exit 1
        ;;
esac

TS="$(iso_utc)"

# Build the files JSON array from the comma-separated list.
FILES_JSON="[]"
if [ -n "${FILES_CSV}" ]; then
    FILES_JSON="["
    first=1
    # Word-split on commas only.
    OLD_IFS="$IFS"
    IFS=','
    for item in ${FILES_CSV}; do
        IFS="$OLD_IFS"
        [ -z "${item}" ] && { IFS=','; continue; }
        esc="$(json_escape "${item}")"
        if [ "${first}" -eq 1 ]; then
            FILES_JSON="${FILES_JSON}\"${esc}\""
            first=0
        else
            FILES_JSON="${FILES_JSON},\"${esc}\""
        fi
        IFS=','
    done
    IFS="$OLD_IFS"
    FILES_JSON="${FILES_JSON}]"
fi

SUMMARY_ESC="$(json_escape "${SUMMARY}")"
PHASE_ESC="$(json_escape "${PHASE}")"

# Append under an advisory flock when available. The single printf write keeps
# the line atomic-enough on platforms without flock (line-buffered, <4KB).
append_line() {
    tick="$(max_tick_in_dir "${PLAN_DIR}")"
    tick=$((tick + 1))
    printf '{"tick":%s,"ts":"%s","agent":"%s","phase":"%s","event":"%s","summary":"%s","files":%s}\n' \
        "${tick}" "${TS}" "${AGENT}" "${PHASE_ESC}" "${EVENT}" "${SUMMARY_ESC}" "${FILES_JSON}" \
        >> "${LEDGER_FILE}" || return 1
    printf '%s' "${tick}"
}

if command -v flock >/dev/null 2>&1; then
    # Compute tick AND write while holding the lock so concurrent appenders do
    # not pick the same tick number. The subshell scopes fd 9 to the lock.
    written_tick="$(
        (
            flock -w 5 9 || exit 1
            append_line
        ) 9>>"${LOCK_FILE}" 2>/dev/null
    )" || {
        printf '[ledger] Could not lock the ledger or append the entry.\n' >&2
        exit 1
    }
    # Do not unlink a lock inode while another writer may hold it.
else
    written_tick="$(append_line)" || {
        printf '[ledger] Could not append the entry.\n' >&2
        exit 1
    }
fi

printf "[ledger] tick %s -> %s (event=%s agent=%s)\n" \
    "${written_tick:-?}" "${LEDGER_FILE}" "${EVENT}" "${AGENT}"
exit 0
