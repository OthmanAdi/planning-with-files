#!/usr/bin/env bash
# Check if all phases in task_plan.md are complete
# Default invocation: advisory echo, always exits 0 (Stop hook status report).
# With --phase-counts: read-only numeric report for adapters (total complete).
# With --validate: read-only creation check; exits 1 for an untrackable plan.
# With --gate: enable continuation in the project root .mode for all its plans
# or in a selected plan's .mode for that plan alone. A plan inherits the root gate.
# Used by Stop hook to report task completion status.
#
# Plan-file resolution (v2.40+):
#   1. $1 (explicit path) — first non-flag positional argument
#   2. resolve-plan-dir.sh with PLAN_ID and PWF_PLAN_ROOT when supplied
#   3. Legacy ./task_plan.md only when selection permits a root fallback
#
# This restores slug-mode parity: the Stop hook and any caller invoking with
# zero args now respects the active plan dir instead of silently defaulting to
# the legacy root path.
#
# Gate mode (v3, --gate flag):
#   The gate is OFF unless ALL of these hold (design "Gate decision table"):
#     1. The project root .mode OR the selected plan's .mode contains the
#        exact lowercase token "gate" separated by whitespace or file boundaries.
#     2. an in_progress phase exists (not merely complete<total)
#     3. the Stop hook input JSON on stdin does not set stop_hook_active=true
#     4. the block counter (<plan-dir>/.stop_blocks) is below cap (PWF_GATE_CAP, default 20)
#     5. phase status counts, progress.md, or worker ledgers changed since the last block.
#        PWF_GATE_PROGRESS=outcomes counts completed phases and checked tasks instead.
#   When all hold, it emits a single-line block-decision JSON on stdout and
#   exits 0. Otherwise it reports incomplete plans and exits 0; completed
#   plans stay silent in --gate mode, including legacy plans without .mode.
#   Without --gate, the explicit advisory report is unchanged.
#
# Stdin handling: the Claude Code Stop hook pipes a JSON payload on stdin. To
# avoid hanging when nothing is piped, stdin is read ONLY when fd 0 is not a
# TTY ([ -t 0 ]). Hook-piped input is EOF-terminated, so the read returns; an
# interactive terminal (TTY) is skipped entirely. No data on stdin is treated
# as stop_hook_active=false.

GATE=0
VALIDATE=0
PHASE_COUNTS_ONLY=0
PLAN_FILE=""
for _arg in "$@"; do
    case "$_arg" in
        --gate) GATE=1 ;;
        --phase-counts) PHASE_COUNTS_ONLY=1 ;;
        --validate) VALIDATE=1 ;;
        *)
            if [ -z "$PLAN_FILE" ]; then
                PLAN_FILE="$_arg"
            fi
            ;;
    esac
done

# Hook opt-out does not turn an explicitly requested format check into success.
[ "${PLANNING_DISABLED:-}" = "1" ] && [ "$VALIDATE" -eq 0 ] && exit 0

PLAN_DIR=""
if [ -n "${PLAN_FILE}" ]; then
    PLAN_DIR="$(dirname "${PLAN_FILE}")"
else
    SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd 2>/dev/null)" || SCRIPT_DIR="."
    RESOLVER="${SCRIPT_DIR}/resolve-plan-dir.sh"
    RESOLVED_DIR=""
    if [ -f "${RESOLVER}" ]; then
        RESOLVED_DIR="$(sh "${RESOLVER}" --include-pinned-root 2>/dev/null)"
        if [ -z "$RESOLVED_DIR" ] && [ "$(sh "${RESOLVER}" --check-ambiguity 2>/dev/null)" = "PWF_PLAN_AMBIGUOUS_V1" ]; then
            [ "$VALIDATE" -eq 1 ] && { echo "[planning-with-files] Plan format invalid: select one plan before validation." >&2; exit 1; }
            exit 0
        fi
    fi
    if [ -n "${RESOLVED_DIR}" ] && [ -f "${RESOLVED_DIR}/task_plan.md" ]; then
        PLAN_FILE="${RESOLVED_DIR}/task_plan.md"
        PLAN_DIR="${RESOLVED_DIR}"
    elif [ -n "${PLAN_ID:-}" ] || [ -n "${PWF_PLAN_ROOT:-}" ]; then
        # Explicit selectors are bindings, not hints (issue #237). The shared
        # resolver rejected one, so the legacy cwd fallback below must not run:
        # answering a mistyped pin with the ROOT plan's completion state is the
        # same wrong-plan harm the binding removes, and here it would decide
        # whether an autonomous run is allowed to stop.
        [ "$PHASE_COUNTS_ONLY" -eq 1 ] && exit 0
        echo "[planning-with-files] An explicit PLAN_ID or PWF_PLAN_ROOT did not resolve to a plan; no completion state was read and no other plan was substituted."
        exit "$VALIDATE"
    else
        PLAN_FILE="task_plan.md"
        PLAN_DIR="."
    fi
fi

if [ ! -f "$PLAN_FILE" ]; then
    [ "$VALIDATE" -eq 1 ] && { echo "[planning-with-files] Plan format invalid: task_plan.md was not found." >&2; exit 1; }
    # Automatic gate checks have nothing to report without a plan (header:
    # "plans stay silent in --gate mode"); the explicit report keeps its notice.
    if [ "$GATE" -eq 1 ] || [ "$PHASE_COUNTS_ONLY" -eq 1 ]; then exit 0; fi
    echo "[planning-with-files] No task_plan.md found — no active planning session."
    exit 0
fi

# Count native statuses inside real phases, excluding fenced examples (#377).
PLAN_COUNTS=$(LC_ALL=C awk '
        function finish_phase() {
            if (in_phase) {
                if (status_count != 1) invalid = 1
                else {
                    if (phase_status == "complete" && has_open_item) {
                        has_active_status = 1
                        unchecked_phase = 1
                    } else if (phase_status != "in_progress") counts[phase_status]++
                }
                if (has_active_status) {
                    counts["in_progress"]++
                    if (active_heading == "") {
                        active_heading = heading
                        active_has_open_item = (status_count == 1 && phase_status == "complete" && has_open_item)
                    }
                }
            }
            in_phase = 0; status_count = 0; phase_status = ""; has_active_status = 0; has_open_item = 0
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
            open_task = checked_task = 0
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
                checked_task = (body ~ /^\[[xX]\]([ \t]|$)/)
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
        /^ ? ? ?###[ \t]+Phase([0-9:]|-[0-9])/ { finish_phase(); malformed_heading = 1; next }
        /^ ? ? ?###[ \t]+Phase([ \t]|$)/ {
            finish_phase(); total++; in_phase = 1; heading = $0
        }
        !/^ ? ? ?###[ \t]+Phase([ \t]|$)/ && /^ ? ? ?(###|##|#)([ \t]|$)/ { finish_phase() }
        in_phase {
            read_status($0)
            if (open_task) has_open_item = 1
            if (checked_task) checked_items++
        }
        END {
            finish_phase()
            printf "%d %d %d %d %d %d %d %d %d\n%s\n", total, counts["complete"], counts["in_progress"], counts["pending"], invalid, (fence != "" || malformed_heading), unchecked_phase, active_has_open_item, checked_items, active_heading
        }
    ' 2>/dev/null < "$PLAN_FILE") || PLAN_COUNTS="0 0 0 0 0 1 0 0 0"
read -r TOTAL COMPLETE IN_PROGRESS PENDING INVALID UNKNOWN UNCHECKED_PHASE ACTIVE_HAS_OPEN_ITEM CHECKED_ITEMS <<EOF
$PLAN_COUNTS
EOF

if [ "$PHASE_COUNTS_ONLY" -eq 1 ]; then
    if [ "$TOTAL" -gt 0 ] && [ "$UNKNOWN" -eq 0 ] && [ "$INVALID" -eq 0 ]; then
        printf '%d %d\n' "$TOTAL" "$COMPLETE"
    fi
    exit 0
fi

if [ "$VALIDATE" -eq 1 ]; then
    if [ "$TOTAL" -eq 0 ] || [ "$INVALID" -ne 0 ] || [ "$UNKNOWN" -ne 0 ]; then
        echo "[planning-with-files] Plan format invalid: use ### Phase headings with exactly one native status per phase."
        exit 1
    fi
    printf '[planning-with-files] Plan format valid (%d phases).\n' "$TOTAL"
    exit 0
fi

# issue #191: no "### Phase" headings -> not a phase-structured plan. Report
# nothing rather than a false "0/0 phases complete" status. With TOTAL=0 the
# gate can never legitimately block (IN_PROGRESS is also 0), so exit is safe.
if [ "$TOTAL" -eq 0 ] && [ "$UNKNOWN" -eq 0 ]; then
    exit 0
fi

# Explicit status reports retain completion text. Automatic gate checks have
# nothing to report on success; keep evaluating all gate guards before here.
advisory_report() {
    if [ "$UNKNOWN" -ne 0 ]; then
        echo "[planning-with-files] Plan format or read error: phase completion unavailable."
    elif [ "$COMPLETE" -eq "$TOTAL" ] && [ "$TOTAL" -gt 0 ]; then
        [ "$GATE" -eq 1 ] && return 0
        echo "[planning-with-files] ALL PHASES COMPLETE ($COMPLETE/$TOTAL). Phase count only. Verify each deliverable against current evidence. If the user has additional work, add new phases to task_plan.md before starting."
    else
        echo "[planning-with-files] Task in progress ($COMPLETE/$TOTAL phases complete). Update progress.md before stopping."
        if [ "$UNCHECKED_PHASE" -eq 1 ]; then
            echo "[planning-with-files] A phase marked complete still has unchecked checklist items. Verify the remaining work or update the phase status."
        fi
        if [ "$IN_PROGRESS" -gt 0 ]; then
            echo "[planning-with-files] $IN_PROGRESS phase(s) still in progress."
        fi
        if [ "$PENDING" -gt 0 ]; then
            echo "[planning-with-files] $PENDING phase(s) pending."
        fi
    fi
}

# ---- Default (advisory) path: byte-equivalent to v2.43 ----
if [ "$GATE" -ne 1 ]; then
    advisory_report
    exit 0
fi

# ---- Gate path (--gate). Resolves to advisory unless every guard says block. ----

# Guard 1: the project or plan must explicitly enable the gate.
#
# The project's root .mode is a FLOOR, not a default that slug scope replaces
# (issue #238). Reading only <plan-dir>/.mode let a slug plan with no .mode
# drop a project-committed gate, the same way it dropped the attestation
# requirement in inject-plan.sh. "gate" from EITHER file arms the gate; a slug
# may raise strictness, never lower it. In root scope PLAN_DIR already IS the
# project root, so the second source stays empty and behavior is unchanged.
MODE_FILE="${PLAN_DIR}/.mode"
ROOT_MODE_FILE=""
_root_for_mode="${PWF_PLAN_ROOT:-.}"
if [ "${PLAN_DIR}" != "${_root_for_mode}" ] && [ "${PLAN_DIR}" != "." ]; then
    ROOT_MODE_FILE="${_root_for_mode}/.mode"
fi
has_gate_token() {
    # Strip a leading UTF-8 BOM only. Match ASCII whitespace, including CRLF.
    [ -f "$1" ] && LC_ALL=C awk '
        NR == 1 { sub(/^\357\273\277/, "") }
        /(^|[[:space:]])gate([[:space:]]|$)/ { found = 1; exit }
        END { exit !found }
    ' 2>/dev/null < "$1"
}
if ! has_gate_token "$MODE_FILE" && ! has_gate_token "$ROOT_MODE_FILE"; then
    advisory_report
    exit 0
fi

# Tracked outcomes need an explicit verification guard. Do not follow or
# interpret a receipt here, even if it is damaged or a dangling link.
if [ "${PWF_GATE_PROGRESS:-}" = outcomes ]; then
    RECEIPT="$PLAN_DIR/.pwf-verification.json"
    if [ -L "$RECEIPT" ] || [ -e "$RECEIPT" ]; then exit 0; fi
fi

# Guard 3: stop_hook_active. Read the Stop hook JSON from stdin only when fd 0
# is not a TTY (see header). A true value means we are already inside a forced
# continuation; allow the stop to avoid runaway recursion.
STDIN_JSON=""
if [ ! -t 0 ]; then
    STDIN_JSON="$(cat 2>/dev/null)"
fi
# Anchor on the VALUE: "stop_hook_active" immediately followed (allowing
# whitespace and the colon) by true. A bare glob like *stop_hook_active*true*
# false-positives on '{"stop_hook_active": false, "other": true}', which would
# silently disable the gate. Newlines are collapsed so the match works whether
# the payload is pretty-printed or single-line.
STOP_HOOK_ACTIVE="$(
    printf '%s' "${STDIN_JSON}" \
        | tr '\n' ' ' \
        | sed -n 's/.*"stop_hook_active"[[:space:]]*:[[:space:]]*true.*/FOUND/p'
)"
if [ "${STOP_HOOK_ACTIVE}" = "FOUND" ]; then
    advisory_report
    exit 0
fi

# Guard 2: an in_progress phase must exist. Merely complete<total is a normal
# state and must NOT block (issue #178 lesson).
if [ "$IN_PROGRESS" -le 0 ]; then
    advisory_report
    exit 0
fi

CAP="${PWF_GATE_CAP:-20}"
case "${CAP}" in
    ''|*[!0-9]*) CAP=20 ;;
esac
[ "${CAP}" -ge 0 ] 2>/dev/null || CAP=20
if [ "${CAP}" -eq 0 ]; then
    advisory_report
    exit 0
fi

gate_state_unavailable() {
    advisory_report
    echo "[planning-with-files] gate state unavailable -- allowing stop."
    exit 0
}

safe_gate_state() {
    [ ! -L "$1" ] && { [ ! -e "$1" ] || [ -f "$1" ]; }
}

read_gate_state() {
    safe_gate_state "$1" || return 1
    [ ! -f "$1" ] || cat "$1" 2>/dev/null
}

write_gate_state() (
    safe_gate_state "$1" || exit 1
    _temp="$(mktemp "$1.XXXXXX")" || exit 1
    trap 'rm -f "$_temp"' EXIT
    printf '%s\n' "$2" > "$_temp" || exit 1
    chmod =rw "$_temp" 2>/dev/null || true
    safe_gate_state "$1" && mv -f "$_temp" "$1"
) 2>/dev/null

gate_line_count() {
    [ ! -L "$1" ] && [ -f "$1" ] || { printf '0'; return; }
    LC_ALL=C awk 'END { print NR + 0 }' 2>/dev/null < "$1" || printf '0'
}

BLOCKS_FILE="${PLAN_DIR}/.stop_blocks"
COMPLETE_FILE="${PLAN_DIR}/.gate_last_complete"
MARKER_FILE="${PLAN_DIR}/.gate_last_progress"

# Sidecars are shared with PowerShell. Accept CRLF from earlier initializers.
CR="$(printf '\r')"
BLOCKS="$(read_gate_state "${BLOCKS_FILE}")" || gate_state_unavailable
BLOCKS="${BLOCKS%"${CR}"}"
case "${BLOCKS}" in
    ''|*[!0-9]*) BLOCKS=0 ;;
esac
# POSIX arithmetic treats a leading zero as octal.
while [ "${BLOCKS#0}" != "${BLOCKS}" ]; do BLOCKS="${BLOCKS#0}"; done
BLOCKS="${BLOCKS:-0}"
[ "${BLOCKS}" -ge 0 ] 2>/dev/null || gate_state_unavailable

MARKER_PREV="$(read_gate_state "${MARKER_FILE}")" || gate_state_unavailable
MARKER_PREV="${MARKER_PREV%"${CR}"}"

COMPLETE_PREV="$(read_gate_state "${COMPLETE_FILE}")" || gate_state_unavailable
COMPLETE_PREV="${COMPLETE_PREV%"${CR}"}"
case "${COMPLETE_PREV}" in
    ''|*[!0-9]*) COMPLETE_PREV="" ;;
esac
# Preserve existing budgets on upgrade or reopening. At the cap, still record
# a lower count so recompleting a reopened phase earns a new budget.
if [ "${COMPLETE}" != "${COMPLETE_PREV}" ]; then
    if [ -n "${COMPLETE_PREV}" ] && [ "${COMPLETE}" -gt "${COMPLETE_PREV}" ] 2>/dev/null; then
        write_gate_state "${BLOCKS_FILE}" 0 || gate_state_unavailable
        BLOCKS=0
    fi
    write_gate_state "${COMPLETE_FILE}" "${COMPLETE}" || gate_state_unavailable
fi

if [ "${PWF_GATE_PROGRESS:-}" = outcomes ]; then
    PROGRESS_NOW="outcomes|$COMPLETE|$CHECKED_ITEMS"
    # Compare against the last block, even after a task has reopened.
    CHANGE="$(printf '%s\n' "$MARKER_PREV" | LC_ALL=C awk -F '[|]' -v complete="$COMPLETE" -v checked="$CHECKED_ITEMS" '
        NF == 3 && $1 == "outcomes" && $2 ~ /^[0-9]+$/ && $3 ~ /^[0-9]+$/ {
            step = (complete > $2 || checked > $3) ? "advance" : "stall"
        }
        END { if (NR == 1) print step }
    ')" || gate_state_unavailable
    if [ "$BLOCKS" -gt 0 ] && [ -z "$CHANGE" ]; then
        # Switching from line counts establishes a baseline without spending a turn.
        write_gate_state "$MARKER_FILE" "$PROGRESS_NOW" || gate_state_unavailable
        CHANGE=stall
    fi
else
    case "$MARKER_PREV" in *[!0-9|]*) MARKER_PREV="" ;; esac
    PROGRESS_LINES="$(gate_line_count "${PLAN_DIR}/progress.md")"
    LEDGER_NOW=0
    for LEDGER in "${PLAN_DIR}"/ledger-*.jsonl; do
        LEDGER_NOW=$((LEDGER_NOW + $(gate_line_count "${LEDGER}")))
    done
    PROGRESS_NOW="${COMPLETE}|${IN_PROGRESS}|${PROGRESS_LINES}|${LEDGER_NOW}"
    if [ "${BLOCKS}" -gt 0 ] &&
        ! printf '%s\n' "${MARKER_PREV}" | grep -Eq '^[0-9]+\|[0-9]+\|[0-9]+\|[0-9]+$'; then
        # Older versions recorded only worker ledger lines. Treat the other fields
        # as unchanged on this check and establish a baseline for subsequent ones.
        LEDGER_PREV="$(read_gate_state "${PLAN_DIR}/.gate_last_ledger" || true)"
        LEDGER_PREV="${LEDGER_PREV%"${CR}"}"
        case "${LEDGER_PREV}" in
            ''|*[!0-9]*) LEDGER_PREV=0 ;;
        esac
        MARKER_PREV="${COMPLETE}|${IN_PROGRESS}|${PROGRESS_LINES}|${LEDGER_PREV}"
        write_gate_state "${MARKER_FILE}" "${MARKER_PREV}" || gate_state_unavailable
    fi
    CHANGE=advance
    if [ "$PROGRESS_NOW" = "$MARKER_PREV" ]; then CHANGE=stall; fi
fi

# Guard 4: block-count cap.
if [ "${BLOCKS}" -ge "${CAP}" ]; then
    advisory_report
    echo "[planning-with-files] gate cap reached ($BLOCKS/$CAP) — allowing stop."
    exit 0
fi

# Guard 5: stall detection.
if [ "$BLOCKS" -gt 0 ] && [ "$CHANGE" = stall ]; then
    advisory_report
    echo "[planning-with-files] no progress since last gate block — allowing stop."
    exit 0
fi

# All guards passed: block the stop.
# json_escape: escape a string for safe inclusion in a JSON string literal.
# Escapes backslash and double-quote, then neutralizes every bare control
# character JSON forbids (0x01-0x1F) by mapping it to a space. A phase heading
# may carry a literal tab or other control byte; left raw it produces invalid
# JSON ("Bad control character in string literal") that the Stop hook rejects.
json_escape() {
    printf "%s" "$1" \
        | sed -e 's/\\/\\\\/g' -e 's/"/\\"/g' \
        | tr '\001-\037' ' '
}

# Strip the Markdown prefix from the active heading on the second line.
first_in_progress_phase() {
    printf '%s\n' "$PLAN_COUNTS" | sed -n '2s/^ *###[[:blank:]][[:blank:]]*//p'
}

PHASE_NAME="$(first_in_progress_phase)"
if [ -z "${PHASE_NAME}" ]; then
    PHASE_NAME="unknown phase"
fi
PHASE_ESCAPED="$(json_escape "${PHASE_NAME}")"

PHASE_STATE="is in_progress"
[ "$ACTIVE_HAS_OPEN_ITEM" -eq 1 ] && PHASE_STATE="has unchecked checklist items"

NEW_BLOCKS=$((BLOCKS + 1))
write_gate_state "${MARKER_FILE}" "${PROGRESS_NOW}" &&
    write_gate_state "${BLOCKS_FILE}" "${NEW_BLOCKS}" || gate_state_unavailable

printf '{"decision":"block","reason":"[planning-with-files] Gated plan incomplete: phase '\''%s'\'' %s (%s/%s complete, gate block %s/%s). Finish or update the plan, then stop."}\n' \
    "${PHASE_ESCAPED}" "${PHASE_STATE}" "${COMPLETE}" "${TOTAL}" "${NEW_BLOCKS}" "${CAP}"
exit 0
