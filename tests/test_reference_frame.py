"""Compare the frame documented for installed skills to an actual injected plan."""
import os
from pathlib import Path
import re
import subprocess
import sys


def test_installed_reference_uses_emitted_plan_frame(tmp_path):
    root = Path(__file__).resolve().parents[1]
    (tmp_path / "task_plan.md").write_text("# Hand-off\n", encoding="utf-8")
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("PWF_") and k not in ("PLAN_ID", "PLANNING_DISABLED")}
    result = subprocess.run(
        [sys.executable, "-I", str(root / "scripts/inject-plan.py"), "--context=userprompt"],
        cwd=tmp_path, env=env, stdin=subprocess.DEVNULL, capture_output=True,
        encoding="utf-8", check=True, timeout=30,
    )
    lines = result.stdout.splitlines()
    start = next(line for line in lines if line.startswith("===BEGIN-") and " kind=plan " in line)
    end = next(line for line in lines if line.startswith("===END-") and " kind=plan " in line)
    for folder in ("skills", ".agents/skills", ".pi/skills"):
        doc = (root / folder / "planning-with-files/reference.md").read_text(encoding="utf-8")
        for frame in (start, end):
            for key, placeholder in (("kind", "kind"), ("nonce", "nonce"), ("bytes", "count"),
                                     ("sha256", "digest"), ("truncated", "true|false")):
                frame = re.sub(rf"{key}=[^ =]+", f"{key}=<{placeholder}>", frame)
            assert f"`{frame}`" in doc
