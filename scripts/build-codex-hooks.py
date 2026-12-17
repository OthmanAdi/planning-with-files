#!/usr/bin/env python3
"""Render standalone Codex registrations without reading or replacing user config."""
from __future__ import annotations

import argparse
import base64
import json
import os
from pathlib import Path
import re
import shlex
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / ".codex" / "hooks"))
from plugin_dispatch import ROUTES


def windows_command(route: tuple[str, ...], project: Path | None) -> str:
    # Codex can use cmd or PowerShell. Use one quote-free command for both.
    # Neither the executable nor the script should be looked up in session cwd.
    system = os.environ.get("SystemRoot", "") if os.name == "nt" else ""
    if not system or system.lower() == r"c:\windows":
        system = r"C:\Windows"
    if not re.fullmatch(r"[a-zA-Z]:\\[\w.\\-]+", system):
        raise ValueError("expected an absolute, space-free Windows system directory")
    exe = system + r"\System32\WindowsPowerShell\v1.0\powershell.exe"
    if project is None:
        root = "$env:USERPROFILE"
    else:
        # Keep even PowerShell's typographic quote characters out of source.
        data = base64.b64encode(str(project).encode("utf-8")).decode("ascii")
        root = f"[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{data}'))"
    script = (
        rf"$r={root}; if ($r -match '^[A-Za-z]:[\\/]') {{ "
        r"$p=Join-Path $r '.codex\hooks\pwf-hook.cmd'; "
        f"if (Test-Path -LiteralPath $p) {{ & $p {' '.join(route)} }} }}"
    )
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    return f"{exe} -NoLogo -NoProfile -NonInteractive -EncodedCommand {encoded}"


def descriptor(project: Path | None) -> dict:
    # Reuse the plugin's event metadata, never its PLUGIN_ROOT commands.
    template = json.loads((ROOT / "hooks/codex-hooks.json").read_text(encoding="utf-8"))
    for event, groups in template["hooks"].items():
        hook = groups[0]["hooks"][0]
        route = ROUTES[event]
        script = ".codex/hooks/" + route[0]
        if project is None:
            path = f'"$HOME/{script}"'
        else:
            path = shlex.quote((project / script).as_posix())
        command = f"python3 -EsB -X utf8 {path}" + "".join(f" {arg}" for arg in route[1:])
        command += " 2>/dev/null || true"
        if project is None:
            command = f'case "$HOME" in /*) {command} ;; esac'
        hook["command"] = command
        hook["commandWindows"] = windows_command(route, project)
    return {"hooks": template["hooks"]}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, help="trusted checkout containing .codex/hooks")
    parser.add_argument("--output", type=Path, help="create a new file, default stdout")
    args = parser.parse_args()
    project = None
    if args.project is not None:
        project = args.project.resolve()
        if os.name == "nt" and project.drive.startswith("\\\\"):
            parser.error("workspace hooks require a local Windows drive")
        if not (project / ".codex/hooks").is_dir():
            parser.error("copy the reviewed .codex/hooks directory to the project first")
    rendered = json.dumps(descriptor(project), indent=2) + "\n"
    if args.output is None:
        sys.stdout.write(rendered)
    else:
        try:
            with args.output.open("x", encoding="utf-8", newline="\n") as out:
                out.write(rendered)
        except FileExistsError:
            parser.error(f"kept existing {args.output}. Generate a separate file and merge it manually.")


if __name__ == "__main__":
    main()
