"""Host Stop hooks use the packaged checker's effective checklist status."""
import json
import os
from pathlib import Path
import shutil
import subprocess

import pytest


ROOT = Path(__file__).resolve().parents[1]
HOOKS = (
    (".codex/hooks/stop.sh", ".agents/skills/planning-with-files"),
    (".cursor/hooks/stop.sh", ".cursor/skills/planning-with-files"),
    (".cursor/hooks/stop.ps1", ".cursor/skills/planning-with-files"),
    (".github/hooks/scripts/agent-stop.sh", ".github/skills/planning-with-files"),
    (".github/hooks/scripts/agent-stop.ps1", ".github/skills/planning-with-files"),
)


@pytest.mark.parametrize(("hook_path", "skill_path"), HOOKS)
def test_installed_stop_hooks_report_unchecked_phase(tmp_path, hook_path, skill_path):
    hook = tmp_path / hook_path
    shutil.copytree((ROOT / hook_path).parent, hook.parent)
    skill = tmp_path / skill_path / "scripts"
    skill.mkdir(parents=True)
    suffix = hook.suffix
    for name in ("check-complete", "resolve-plan-dir"):
        filename = name + suffix
        shutil.copy2(ROOT / "skills/planning-with-files/scripts" / filename, skill)
    env = os.environ.copy()
    for key in ("PLANNING_DISABLED", "PLAN_ID", "PWF_PLAN_ROOT"):
        env.pop(key, None)
    if suffix == ".sh":
        sh = shutil.which("sh")
        if not sh:
            pytest.skip("POSIX shell unavailable")
        env["PATH"] = str(Path(sh).parent) + os.pathsep + env["PATH"]
        command = [sh, str(hook)]
    else:
        pwsh = shutil.which("powershell.exe") or shutil.which("pwsh")
        if not pwsh:
            pytest.skip("PowerShell unavailable")
        command = [pwsh, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(hook)]

    copilot = hook_path.startswith(".github")
    plan = tmp_path / "task_plan.md"
    if hook_path.startswith(".codex"):
        # A standalone Codex install must check the named plan through .agents.
        plan.write_text("### Phase 1\n**Status:** complete\n", encoding="utf-8")
        env["PLAN_ID"] = "release"
        plan = tmp_path / ".planning" / "release" / "task_plan.md"
        plan.parent.mkdir(parents=True)
    for marker in ("[ ]", "[X]"):
        plan.write_bytes((
            "### Phase 1\n**Status:** complete\n"
            "> - [ ] quoted example\n"
            "```markdown\n- [ ] fenced example\n```\n"
            + "1. Parent item\n   2) " + marker + " Verify actual result\n"
            + "## Notes\n- [ ] future work outside this phase\n"
        ).replace("\n", "\r\n").encode())
        result = subprocess.run(
            command, cwd=tmp_path, env=env, input="{}", encoding="utf-8",
            capture_output=True, timeout=30, check=True,
        )
        output = result.stdout.strip().lstrip("\ufeff")
        if marker == "[X]" and not copilot:
            assert output == ""
            continue
        payload = json.loads(output)
        if copilot:
            message = payload["hookSpecificOutput"]["additionalContext"]
        else:
            message = payload["followup_message"]
        assert ("0/1" if marker == "[ ]" else "1/1") in message
