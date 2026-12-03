#!/bin/sh
# planning-with-files: emit a fixed-shape, cache-stable run-ledger summary (v3).
#
# This replaces raw `tail -20 progress.md` injection in autonomous mode. The
# output is synthesized from the machine ledger and task_plan.md status counts
# only: NO free text from disk reaches the model context, and there are NO
# timestamps, so the injected block is KV-cache stable by construction
# (architecture C3 injection rule).
#
# Plan-dir resolution:
#   0. Explicit plan-dir argument (issue #212, see below)
#   1. $PLAN_ID env var -> ./.planning/$PLAN_ID/   (via resolve-plan-dir.sh)
#   2. ./.planning/.active_plan                    (via resolve-plan-dir.sh)
#   3. Newest ./.planning/<dir>/ by mtime          (via resolve-plan-dir.sh)
#   4. Legacy: project root
#
# Usage:
#   sh scripts/ledger-summary.sh [plan-dir]
#
# The optional argument is the caller's already-resolved plan directory and
# wins over self-resolution: inject-plan.sh passes the dir it resolved,
# because a cwd-based re-resolution here would pair a PWF_PLAN_ROOT-pinned
# plan's body with the PARENT project's phase counts and agent events — a
# false termination signal for an autonomous loop. No argument keeps the
# self-resolution above unchanged.
#
# Output block (stable shape):
#   === RUN LEDGER ===
#   entries: <N>
#   phases: <complete>/<total> complete
#   in_progress: <phase heading or none>
#   agent <name>: <last event type>
#   ...
#   ==================
#
# When no plan directory is determinable at all (argument names a missing dir,
# or no argument AND resolve-plan-dir.sh is not next to this script), the block
# is replaced by a clearly marked unavailable state instead of a confident
# "phases: 0/0 complete" — see emit_unavailable below.

set -u

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
RESOLVER="${SCRIPT_DIR}/resolve-plan-dir.sh"
ARG_DIR="${1:-}"

# Loud degradation: when the counts below are NOT computable — the caller
# named a plan dir that is gone, or no dir was passed and the resolver is
# missing next to this script — emit a clearly marked unavailable block
# instead of a confident "phases: 0/0 complete" + "in_progress: none", which
# an autonomous loop would read as its termination signal. Fixed strings
# only, so the block stays byte-stable (no timestamps, no free text from
# disk). Exit 0: this feeds hook output and must never error the agent loop.
emit_unavailable() {
    printf '=== RUN LEDGER ===\n'
    printf 'ledger: unavailable (%s)\n' "$1"
    printf '==================\n'
    exit 0
}

PLAN_DIR=""
if [ -n "${ARG_DIR}" ]; then
    # The caller already resolved the plan dir; never second-guess it with a
    # cwd-based re-resolution (that is exactly the parent/child mismatch this
    # argument exists to prevent). If the named dir is gone, say so.
    [ -d "${ARG_DIR}" ] || emit_unavailable "plan dir argument does not exist"
    PLAN_DIR="${ARG_DIR}"
elif [ -f "${RESOLVER}" ]; then
    PLAN_DIR="$(sh "${RESOLVER}" 2>/dev/null)"
    if [ -z "${PLAN_DIR}" ] || [ ! -d "${PLAN_DIR}" ]; then
        # Explicit selectors are bindings, not hints (issue #237). A rejected
        # PLAN_ID or PWF_PLAN_ROOT must not fall back to the cwd: this summary
        # is injected into autonomous turns, so reporting the ROOT plan's
        # phase counts under a mistyped pin feeds the loop another plan's
        # termination signal. Degrade loudly, the same way a missing resolver
        # already does.
        if [ -n "${PLAN_ID:-}" ] || [ -n "${PWF_PLAN_ROOT:-}" ]; then
            emit_unavailable "explicit PLAN_ID or PWF_PLAN_ROOT did not resolve"
        fi
        PLAN_DIR="."
    fi
else
    emit_unavailable "resolve-plan-dir.sh missing and no plan dir argument"
fi

if [ "${PLAN_DIR}" = "." ]; then
    PLAN_FILE="./task_plan.md"
else
    PLAN_FILE="${PLAN_DIR}/task_plan.md"
fi

TOTAL=0
COMPLETE=0
IN_PROGRESS=0
IN_PROGRESS_HEADING="none"
UNKNOWN=0
if [ -f "$PLAN_FILE" ]; then
# Count native statuses inside real phases, excluding fenced examples (#377).
PLAN_COUNTS=$(LC_ALL=C awk '
        function finish_phase() {
            if (in_phase) {
                if (status_count != 1) invalid = 1
                else {
                    if (phase_status == "complete" && has_open_task) has_active_status = 1
                    else if (phase_status != "in_progress") counts[phase_status]++
                }
                if (has_active_status) {
                    counts["in_progress"]++
                    if (active_heading == "") active_heading = heading
                }
            }
            in_phase = 0; status_count = 0; phase_status = ""; has_active_status = 0; has_open_task = 0
        }
        # Mask inline HTML comments while preserving offsets for the phase writer.
        function visible_text(line,    result, pos, rest, close_at, hidden, ticks, code, take, slash) {
            if (!html_comment && !index(line, "<!--")) return line
            pos = 1
            while (pos <= length(line)) {
                rest = substr(line, pos)
                if (html_comment || (!code && substr(rest, 1, 4) == "<!--")) {
                    close_at = index(rest, "-->")
                    hidden = close_at ? substr(rest, 1, close_at + 2) : rest
                    html_comment = !close_at
                    gsub(/./, " ", hidden)
                    result = result hidden; pos += length(hidden)
                } else if (!code && substr(rest, 1, 1) == sprintf("%c", 92)) {
                    result = result substr(rest, 1, 2); pos += 2
                } else if (match(rest, /^`+/)) {
                    ticks = substr(rest, 1, RLENGTH)
                    if (code == length(ticks)) code = 0
                    else if (!code && substr(rest, length(ticks) + 1) ~ ("(^|[^`])" ticks "([^`]|$)")) code = length(ticks)
                    result = result ticks; pos += length(ticks)
                } else {
                    # Copy ordinary text in one pass, even for long plan lines.
                    take = match(rest, /^[^<`]+/) ? RLENGTH : 1
                    slash = index(substr(rest, 1, take), sprintf("%c", 92))
                    if (slash) take = slash == 1 ? 1 : slash - 1
                    result = result substr(rest, 1, take); pos += take
                }
            }
            return result
        }
        function scan_plan_line(line) {
            visible_line = line
            if (html_comment) {
                visible_line = visible_text(line)
                return skip_example(visible_line)
            }
            if (skip_example(line)) return 1
            visible_line = visible_text(line)
            return visible_line ~ /^[ \t]*$/
        }
        # List content columns distinguish nested tasks and fences from indented code.
        function columns(whitespace, column,    i) {
            for (i = 1; i <= length(whitespace); i++)
                column += (substr(whitespace, i, 1) == "\t" ? 4 - column % 4 : 1)
            return column
        }
        function skip_example(line,    indent, body, base, marker, padding, start, run, tail) {
            open_task = 0
            match(line, /^[ \t]*/)
            indent = columns(substr(line, 1, RLENGTH), 0)
            body = substr(line, RLENGTH + 1)
            if (body == "") return 1
            if (fence != "" && indent >= fence_base) {
                if (indent <= fence_base + 3 && substr(body, 1, 1) == fence) {
                    for (run = 0; substr(body, run + 1, 1) == fence; run++) {}
                    if (run >= fence_length && substr(body, run + 1) ~ /^[ \t]*$/) fence = ""
                }
                return 1
            }
            fence = ""
            while (depth && list_column[depth] > indent) depth--
            base = depth ? list_column[depth] : 0
            if (indent > base + 3 || body ~ /^>/) return 1
            while (match(body, /^([-*+]|[0-9]+[.)])([ \t]+|$)/)) {
                marker = substr(body, 1, RLENGTH)
                sub(/[ \t].*$/, "", marker)
                if (length(marker) > 10) break
                body = substr(body, length(marker) + 1)
                match(body, /^[ \t]*/)
                padding = substr(body, 1, RLENGTH)
                body = substr(body, RLENGTH + 1)
                start = indent + length(marker)
                base = columns(padding, start)
                if (body == "" || base > start + 4) base = start + 1
                list_column[++depth] = base
                # Extra padding beyond four columns introduces indented code.
                if (columns(padding, start) > base + 3) return 1
                open_task = (body ~ /^\[ \]([ \t]|$)/)
                indent = base
            }
            if (body ~ /^>/) return 1
            if (body ~ /^(```|~~~)/) {
                marker = substr(body, 1, 1)
                for (run = 0; substr(body, run + 1, 1) == marker; run++) {}
                tail = substr(body, run + 1)
                if (marker == "~" || !index(tail, "`")) {
                    fence = marker; fence_length = run; fence_base = base
                    return 1
                }
            }
            return 0
        }
        function read_status(line,    token, boundary) {
            while (match(line, /\*\*Status:\*\*[ \t]+(pending|in_progress|complete)([^A-Za-z0-9_]|$)|\[(pending|in_progress|complete)\]/)) {
                token = substr(line, RSTART, RLENGTH)
                boundary = substr(token, 1, 2) == "**" && token ~ /[^A-Za-z0-9_]$/
                sub(/^\*\*Status:\*\*[ \t]+|^\[/, "", token)
                sub(/[^a-z_].*$/, "", token)
                status_count++; phase_status = token
                if (token == "in_progress") has_active_status = 1
                line = substr(line, RSTART + RLENGTH - boundary)
            }
        }
        NR == 1 { sub(/^\357\273\277/, "") }
        { sub(/\r$/, "") }
        scan_plan_line($0) { next }
        { $0 = visible_line }
        /^ ? ? ?### Phase([0-9:]|-[0-9])/ { finish_phase(); malformed_heading = 1; next }
        /^ ? ? ?### Phase([ \t]|$)/ {
            finish_phase(); total++; in_phase = 1; heading = $0
        }
        !/^ ? ? ?### Phase([ \t]|$)/ && /^ ? ? ?(###|##|#)([ \t]|$)/ { finish_phase() }
        in_phase {
            if (open_task) has_open_task = 1
            read_status($0)
        }
        END {
            finish_phase()
            printf "%d %d %d %d %d %d\n%s\n", total, counts["complete"], counts["in_progress"], counts["pending"], invalid, (fence != "" || malformed_heading), active_heading
        }
    ' 2>/dev/null < "$PLAN_FILE") || PLAN_COUNTS="0 0 0 0 0 1"
read -r TOTAL COMPLETE IN_PROGRESS PENDING INVALID UNKNOWN <<EOF
$PLAN_COUNTS
EOF
    _active_heading=$(printf '%s\n' "$PLAN_COUNTS" | sed -n '2p')
    [ -z "$_active_heading" ] || IN_PROGRESS_HEADING="$_active_heading"
fi

# --- Ledger stats: total entries + last event type per agent ---
TOTAL_ENTRIES=0
for f in "${PLAN_DIR}"/ledger-*.jsonl; do
    [ -f "${f}" ] || continue
    n=$(grep -c '"tick"' "${f}" 2>/dev/null || true)
    : "${n:=0}"
    TOTAL_ENTRIES=$((TOTAL_ENTRIES + n))
done

printf '=== RUN LEDGER ===\n'
printf 'entries: %s\n' "${TOTAL_ENTRIES}"
if [ "$UNKNOWN" -ne 0 ]; then
    printf 'phases: unavailable (plan format or read error)\n'
else
    printf 'phases: %s/%s complete\n' "${COMPLETE}" "${TOTAL}"
fi
printf 'in_progress: %s\n' "${IN_PROGRESS_HEADING}"

# Per-agent last event type. Agent name comes from the filename
# (ledger-<agent>.jsonl); the last event is parsed from the final line.
for f in "${PLAN_DIR}"/ledger-*.jsonl; do
    [ -f "${f}" ] || continue
    base="$(basename "${f}")"
    agent="${base#ledger-}"
    agent="${agent%.jsonl}"
    last_line="$(tail -n 1 "${f}" 2>/dev/null)"
    last_event="$(printf '%s' "${last_line}" | sed -n 's/.*"event"[[:space:]]*:[[:space:]]*"\([A-Za-z_]*\)".*/\1/p')"
    [ -z "${last_event}" ] && last_event="none"
    printf 'agent %s: %s\n' "${agent}" "${last_event}"
done

printf '==================\n'
exit 0
