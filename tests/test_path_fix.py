"""Test the path sanitization in scripts/session-catchup.py.

Loads the real module via importlib (the filename has a hyphen, so it can't
be `import`-ed normally) and exercises its actual get_project_dir_claude,
instead of reimplementing the logic here. An earlier version of this file
reimplemented a fixed sanitizer for testing "to avoid import issues" — that
reimplementation was correct, but it meant the suite stayed green while the
shipped session-catchup.py (which it never touched) was still broken on
Windows. See CHANGELOG for the fix this guards.
"""
import importlib.util
import os
import subprocess
import sys
import unittest
import tempfile
from unittest import mock
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
MODULE_PATH = REPO_ROOT / "scripts" / "session-catchup.py"
EXCLUDED_PARTS = {".kiro", "clawhub-upload", "node_modules", "__pycache__", ".planning", ".git"}

spec = importlib.util.spec_from_file_location("session_catchup", MODULE_PATH)
assert spec is not None and spec.loader is not None
session_catchup = importlib.util.module_from_spec(spec)
sys.modules["session_catchup"] = session_catchup
spec.loader.exec_module(session_catchup)


def _shipped_catchup_scripts() -> list[Path]:
    proc = subprocess.run(
        ["git", "-c", "core.quotepath=off", "ls-files", "--", "*session-catchup.py"],
        cwd=str(REPO_ROOT),
        text=True,
        encoding="utf-8",
        capture_output=True,
        check=False,
    )
    if proc.returncode == 0 and proc.stdout.strip():
        candidates = [REPO_ROOT / line for line in proc.stdout.splitlines() if line]
    else:
        candidates = sorted(REPO_ROOT.rglob("session-catchup.py"))
    return sorted(
        path
        for path in candidates
        if path.name == "session-catchup.py"
        and path.is_file()
        and not EXCLUDED_PARTS.intersection(path.relative_to(REPO_ROOT).parts)
    )


def _load_catchup_copy(path: Path):
    name = f"_pwf_path_fix_{abs(hash(str(path)))}"
    copy_spec = importlib.util.spec_from_file_location(name, path)
    assert copy_spec is not None and copy_spec.loader is not None
    module = importlib.util.module_from_spec(copy_spec)
    sys.modules[name] = module
    copy_spec.loader.exec_module(module)
    return module


def _normalize_fn(module):
    for name in ("normalize_path", "normalize_project_path"):
        fn = getattr(module, name, None)
        if callable(fn):
            return fn
    raise AssertionError(f"no path normalizer exported by {module.__file__}")


class _FakePosixPath:
    """Minimal POSIX Path.resolve() stand-in so POSIX behavior is tested on Windows too."""

    def __init__(self, raw: str) -> None:
        self._raw = raw

    def resolve(self) -> str:
        if self._raw.startswith("/"):
            return self._raw
        return f"/fake-cwd/{self._raw}"


class SessionCatchupPathSanitizeTests(unittest.TestCase):
    def _sanitized_name(self, project_path: str) -> str:
        # Keep lookup independent of installed session stores and user profiles.
        with tempfile.TemporaryDirectory() as config, mock.patch.dict(
            os.environ, {"CLAUDE_CONFIG_DIR": config}
        ):
            project_dir = session_catchup.get_project_dir_claude(project_path)
        return project_dir.name

    @unittest.skipUnless(os.name == "nt", "Windows-shaped input; on POSIX Path.resolve() treats C:/... as relative and prepends the CWD")
    def test_windows_native_path(self) -> None:
        # A real Documents folder may contain junctions that resolve to a different project path.
        result = self._sanitized_name("C:/pwf-path-fixture/Docs/planning-with-files-repo")
        self.assertEqual(result, "C--pwf-path-fixture-Docs-planning-with-files-repo")

    @unittest.skipUnless(os.name == "nt", "Windows-shaped input; on POSIX Path.resolve() treats C:/... as relative and prepends the CWD")
    def test_git_bash_path(self) -> None:
        result = self._sanitized_name("/c/pwf-path-fixture/Docs/planning-with-files-repo")
        self.assertEqual(result, "C--pwf-path-fixture-Docs-planning-with-files-repo")

    @unittest.skipIf(os.name == "nt", "exercises the real-Unix-path branch, not meaningful on Windows")
    def test_unix_absolute_path_unchanged(self) -> None:
        # Real Unix paths never contain ':' or '\\', so this must take the
        # legacy branch untouched by the Windows fix (regression guard).
        result = self._sanitized_name("/home/user/project")
        self.assertEqual(result, "-home-user-project")

    def test_posix_single_letter_root_paths_not_rewritten_to_windows_drives(self) -> None:
        scripts = _shipped_catchup_scripts()
        self.assertGreaterEqual(len(scripts), 18)
        for script in scripts:
            module = _load_catchup_copy(script)
            normalize = _normalize_fn(module)
            rel = script.relative_to(REPO_ROOT).as_posix()
            with self.subTest(copy=rel):
                with mock.patch.object(module.os, "name", "posix"), mock.patch.object(
                    module, "Path", _FakePosixPath
                ):
                    for unix_path in ("/d/project", "/a/repo", "/1/foo", "///tmp/x", "/\u00e9/project"):
                        self.assertEqual(normalize(unix_path), unix_path, unix_path)

    def test_windows_non_ascii_and_non_alpha_leading_segments_not_rewritten_as_drives(self) -> None:
        scripts = _shipped_catchup_scripts()
        self.assertGreaterEqual(len(scripts), 18)
        for script in scripts:
            module = _load_catchup_copy(script)
            normalize = _normalize_fn(module)
            rel = script.relative_to(REPO_ROOT).as_posix()
            with self.subTest(copy=rel):
                with mock.patch.object(module.os, "name", "nt"), mock.patch.object(
                    module, "Path", side_effect=OSError("skip resolve")
                ):
                    self.assertEqual(normalize("/c/Users/dev/project"), "C:/Users/dev/project")
                    self.assertEqual(normalize("/1/foo"), "/1/foo")
                    self.assertEqual(normalize("///tmp/x"), "///tmp/x")
                    self.assertEqual(normalize("/\u00e9/project"), "/\u00e9/project")


if __name__ == "__main__":
    unittest.main()
