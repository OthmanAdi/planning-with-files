"""Regression tests for publishing named session plans and their mode state."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


INIT = Path(__file__).resolve().parents[1] / "scripts" / "init-session.sh"


@unittest.skipUnless(sys.platform.startswith(("linux", "darwin", "freebsd", "openbsd", "netbsd")),
                     "POSIX mode initializer")
class InitPublicationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.env = os.environ.copy()
        for key in ("PWF_TRUSTED_PYTHON", "PYTHON_BIN", "PWF_PLAN_ROOT", "PLAN_ID", "CDPATH"):
            self.env.pop(key, None)

    def run_init(self, *args, cwd=None, script=INIT, **env):
        return subprocess.run(
            ["sh", "-c", 'cd "$1" && shift && exec sh "$@"', "init",
             str(cwd or self.root), str(script), *args],
            env={**self.env, **env}, text=True, capture_output=True, timeout=30,
        )

    def test_mode_setup_failure_keeps_prior_selection_and_retry_id(self):
        prior = self.run_init("First")
        self.assertEqual(0, prior.returncode, prior.stderr)
        planning = self.root / ".planning"
        pointer = planning / ".active_plan"
        prior_id = pointer.read_text().strip()
        for override in ("PWF_TRUSTED_PYTHON", "PYTHON_BIN"):
            with self.subTest(override=override):
                failure = self.run_init("--gated", "Second", **{override: shutil.which("false")})
                self.assertNotEqual(0, failure.returncode)
                self.assertEqual(prior_id, pointer.read_text().strip())
                self.assertEqual(sorted([".active_plan", prior_id]),
                                 sorted(path.name for path in planning.iterdir()))

        retry = self.run_init("--gated", "Second", PWF_TRUSTED_PYTHON=sys.executable)
        self.assertEqual(0, retry.returncode, retry.stderr)
        new_plan = planning / pointer.read_text().strip()
        self.assertTrue(new_plan.name.endswith("-second"), new_plan.name)
        self.assertEqual("autonomous gate", (new_plan / ".mode").read_text().strip())
        self.assertTrue((new_plan / ".attestation").is_file())

    def test_mode_init_from_logical_project_directory(self):
        for named in (False, True):
            with self.subTest(named=named):
                project = self.root / f"project-{named}"
                project.mkdir()
                alias = self.root / f"alias-{named}"
                alias.symlink_to(project, target_is_directory=True)
                args = ["--gated", "Work"] if named else ["--gated"]
                result = self.run_init(*args, cwd=alias, PWF_TRUSTED_PYTHON=sys.executable)
                self.assertEqual(0, result.returncode, result.stderr)
                plan = project
                if named:
                    planning = project / ".planning"
                    plan = planning / (planning / ".active_plan").read_text().strip()
                self.assertEqual("autonomous gate", (plan / ".mode").read_text().strip())
                self.assertTrue((plan / (".attestation" if named else ".plan-attestation")).is_file())

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root can read the template")
    def test_unreadable_template_can_be_retried_without_empty_plan(self):
        scripts = self.root / "scripts"
        scripts.mkdir()
        initializer = Path(shutil.copy(INIT, scripts))
        templates = self.root / "templates"
        templates.mkdir()
        source = templates / "analytics_task_plan.md"
        source.write_bytes(b"# Analytics\n\n")
        source.chmod(0)
        project = self.root / "project"
        project.mkdir()
        failure = self.run_init("--template", "analytics", cwd=project, script=initializer)
        self.assertNotEqual(0, failure.returncode)
        self.assertFalse((project / "task_plan.md").exists())

        source.chmod(0o600)
        retry = self.run_init("--template", "analytics", cwd=project, script=initializer)
        self.assertEqual(0, retry.returncode, retry.stderr)
        self.assertEqual(source.read_bytes(), (project / "task_plan.md").read_bytes())
