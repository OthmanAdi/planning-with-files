#!/bin/sh
# planning-with-files: Stop-hook dispatcher for the v3 completion gate.
#
# Any tracked guard setting selects a read-only handoff. Otherwise pass the
# Stop payload to check-complete.sh --gate, where either the project or the
# selected plan can request gated mode and stop_hook_active prevents recursion.
#
# Without a tracked Stop request, exit with check-complete's code.
# Without a gate token in either location, the phase checker stays advisory.

set -u

# issue #195: per-invocation opt-out (PLANNING_DISABLED=1) for one-shot/CI
# sessions that share a cwd with a plan but never opted into it.
[ "${PLANNING_DISABLED:-}" = "1" ] && exit 0

# A tracked Stop is a handoff, even on an in-progress gated plan. Do not
# enter the legacy gate, which may request a continuation and write counters.
# As in resolve-plan-dir.sh, never discover a Python interpreter via PATH.
tracked_stop() {
    _python="${PWF_TRUSTED_PYTHON:-${PYTHON_BIN:-}}"
    case "$_python" in
        //*|*[Ww][Ii][Nn][Dd][Oo][Ww][Ss][Aa][Pp][Pp][Ss]*) return 1 ;;
        [A-Za-z]:[\\/]*)
            # A drive path is a relative filename on POSIX. Convert it only
            # under Git Bash using the same fixed utility as the resolver.
            [ -x /usr/bin/cygpath.exe ] || return 1
            _python=$(/usr/bin/cygpath.exe -u "$_python") || return 1
            ;;
        /*) ;;
        *) return 1 ;;
    esac
    [ -f "$_python" ] && [ -x "$_python" ] || return 1
    "$_python" -I -B -c '
import json, os, re, runpy, stat, subprocess, sys
from pathlib import Path

# Trust siblings of the installed wrapper only, never a cwd or HOME fallback.
wrapper = Path(sys.argv[1])
if not wrapper.is_absolute():
    sys.exit(1)
scripts = wrapper.resolve(strict=True).parent
injector, verifier = scripts / "inject-plan.py", scripts / "verify-plan.py"
for helper in (injector, verifier):
    info = helper.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or getattr(info, "st_reparse_tag", 0):
        sys.exit(1)

# The Claude plugin passes raw Stop stdin through. Apply native session
# admission before the verifier can open any declared input.
raw = sys.stdin.buffer.read() if not sys.stdin.isatty() else b""
hooks = runpy.run_path(str(injector))
if os.environ.get("PWF_SKIP_SUBAGENTS") == "1" and not hooks["hook_is_main"](raw):
    print("skip")
    sys.exit(0)
root = Path(os.environ.get("PWF_PLAN_ROOT") or Path.cwd())
if not root.is_absolute() or ".." in root.parts:
    sys.exit(1)
root.relative_to(Path.cwd())
if root.resolve(strict=True) != root:
    sys.exit(1)
sessions = root / ".planning" / "sessions"
try:
    sessions.lstat()
except FileNotFoundError:
    pass
else:
    sid = hooks["hook_identity"](raw, {}).get("PWF_SESSION_ID")
    if not sid or not hooks["session_attached"](root, sessions, sid):
        print("skip")
        sys.exit(0)
payload = json.loads(raw) if raw.strip() else {}
if not isinstance(payload, dict) or Path(payload.get("cwd", Path.cwd())) != Path.cwd():
    sys.exit(1)

# Distinguish an admitted session with invalid pins from a caller whose
# identity could not be established. This marker never leaves the wrapper.
print("admitted:", end="", flush=True)
scope = os.environ.get("PWF_GUARD_SCOPE", "")
directory = os.environ.get("PWF_GUARD_DIR", "")
names = os.environ.get("PWF_GUARD_REQUIRE", "").split(" ")
independent = os.environ.get("PWF_GUARD_INDEPENDENT")
if (not re.fullmatch(r"[a-f0-9]{64}", scope) or not Path(directory).is_absolute()
        or len(names) > 64
        or not all(re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,79}", n) for n in names)
        or (independent is not None and names.count(independent) != 1)):
    sys.exit(1)
extra = ["--independent", independent] if independent is not None else []
# The verifier needs task selection, not the host credentials or hook payload.
keep = ("PWF_PLAN_ROOT", "PLAN_ID", "PLANNING_DISABLED", "SYSTEMROOT", "WINDIR",
        "LANG", "LC_ALL", "LC_CTYPE")
result = subprocess.run(
    [sys.executable, "-I", "-B", str(verifier), "--json", "--expect-dir", directory,
     "guard", "--scope", scope, "--require", *names, *extra, "--stop"],
    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=5,
    env={key: os.environ[key] for key in keep if key in os.environ},
)
report = json.loads(result.stdout) if result.returncode == 0 else {}
if independent is not None and report.get("independent") != {
        "id": independent, "status": "passed", "reason": "current"}:
    sys.exit(1)
if report.get("verified") is True and report.get("scope") == scope and report.get("action") == "handoff":
    print("verified")
' "$0"
}

# Any supplied guard setting selects a read-only handoff. Presence matters:
# an empty or incomplete configuration must never spend a continuation.
if [ "${PWF_GUARD_SCOPE+x}" = x ] || [ "${PWF_GUARD_DIR+x}" = x ] ||
    [ "${PWF_GUARD_REQUIRE+x}" = x ] || [ "${PWF_GUARD_INDEPENDENT+x}" = x ]; then
    _status=0
    _result=$(tracked_stop 2>/dev/null) || _status=$?
    case "$_result" in
        skip) exit 0 ;;
        admitted:verified) [ "$_status" -ne 0 ] || exit 0 ;;
        admitted:*) ;;
        *)
            # Without admission, do not address a possibly detached session,
            # probe an unchecked root pin or emit a reminder to a subagent.
            if [ "${PWF_SKIP_SUBAGENTS:-}" = 1 ] || [ -n "${PWF_PLAN_ROOT:-}" ] ||
                [ -e .planning/sessions ] || [ -L .planning/sessions ]; then exit 0; fi
            ;;
    esac
    printf '%s\n' '[planning-with-files] Tracked goal unverified. Review the current scope and check results before claiming completion.'
    exit 0
fi

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd 2>/dev/null)" || SCRIPT_DIR="."

TARGET="${SCRIPT_DIR}/check-complete.sh"
if [ ! -f "$TARGET" ] && [ -n "${HOME:-}" ]; then
    TARGET="${HOME}/.claude/skills/planning-with-files/scripts/check-complete.sh"
    if [ ! -f "$TARGET" ]; then
        TARGET="${HOME}/.claude/plugins/marketplaces/planning-with-files/scripts/check-complete.sh"
    fi
fi

[ -n "${TARGET:-}" ] && [ -f "$TARGET" ] || exit 0

sh "$TARGET" --gate
