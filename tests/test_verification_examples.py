"""Run the guide's real shell setup and subsequent snippets in a private project."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

import pytest


SKILL = Path(__file__).resolve().parents[1] / "skills" / "planning-with-files"


def test_verification_examples_are_pinned_to_the_installed_helper(tmp_path):
    blocks = re.findall(r"^```sh\n(.*?)^```",
                        (SKILL / "verification.md").read_text(encoding="utf-8"), re.S | re.M)
    assert len(blocks) >= 8
    for block in blocks:
        assert "/scripts/verify-plan.py" in block and "--expect-dir" in block
        assert not re.search(r"^verify[ (]", block, re.M)
    shell = shutil.which("sh")
    if not shell:
        pytest.skip("sh is unavailable")
    project = tmp_path.resolve() / "a private report"
    task = project / ".planning" / "2026-12-17-report"
    task.mkdir(parents=True)
    (task / "task_plan.md").write_text("### Phase 1: Work\n**Status:** in_progress\n")
    install = tmp_path.resolve() / "installed skill"
    (install / "scripts").mkdir(parents=True)
    shutil.copyfile(SKILL / "scripts/verify-plan.py", install / "scripts/verify-plan.py")
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("PWF_") and k not in ("PY", "PLAN_ID", "PLANNING_DISABLED", "TASK")}
    def shell_path(file):
        if os.name == "nt":
            return subprocess.check_output([shell, "-c", 'cygpath -u "$1"', "test", str(file)],
                                           text=True).strip()
        return str(file)

    def invoke(body, expected=0):
        proc = subprocess.run([shell, "-ec", body], cwd=project, env=env,
                              capture_output=True, timeout=20)
        assert proc.returncode == expected, (proc.stdout, proc.stderr)
        return proc.stdout

    missing = subprocess.run([shell, "-ec", blocks[0]], cwd=project, env=env,
                             capture_output=True, timeout=20)
    assert missing.returncode != 0 and not (task / ".pwf-verification.json").exists()
    env.update(PWF_TRUSTED_PYTHON=shell_path(Path(sys.executable)), PWF_SKILL_DIR=shell_path(install))
    first = json.loads(invoke(blocks[0]))
    env.update(PY=env["PWF_TRUSTED_PYTHON"], TASK=shell_path(task),
               PLAN_ID=task.name, SCOPE=first["scope"])
    corrected = next(x for x in blocks if "--json correct totals " in x)
    env["SCOPE"] = json.loads(invoke(corrected))["scope"]
    hold = json.loads(invoke(next(x for x in blocks if "--json block totals " in x)))
    env["HOLD"] = hold["blockers"]["totals"]["id"]
    guard = next(x for x in blocks if "--ready privacy" in x)
    assert json.loads(invoke(guard, 1))["next_outcome"] == "privacy"
    invoke(next(x for x in blocks if " resolve totals " in x))
    assert json.loads(invoke(guard, 1)).get("blockers", {}) == {}
