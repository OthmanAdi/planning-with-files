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

    def test_contained_planning_link_and_project_relative_hash_tool(self):
        project = self.root / "project"
        tools = project / "tools"
        tools.mkdir(parents=True)
        store = project / "plan-store"
        store.mkdir()
        (project / ".planning").symlink_to(store, target_is_directory=True)
        hash_program = shutil.which("sha256sum") or shutil.which("shasum")
        if not hash_program:
            self.skipTest("requires a SHA-256 tool")
        shim = tools / "sha256sum"
        shim.write_text(
            '#!/bin/sh\npwd -P >> "$PWF_TEST_HASH_LOG"\n'
            'exec "$PWF_TEST_HASH_TOOL" ${PWF_TEST_HASH_ARGS:-} "$@"\n'
        )
        shim.chmod(0o700)
        if not os.access(shim, os.X_OK):
            self.skipTest("fixture directory is mounted noexec")
        hash_log = self.root / "hash-cwd"
        result = self.run_init(
            "--gated", "Linked store", cwd=project, PATH="tools:" + os.environ["PATH"],
            PWF_TEST_HASH_TOOL=hash_program, PWF_TEST_HASH_LOG=str(hash_log),
            PWF_TEST_HASH_ARGS="-a 256" if Path(hash_program).name == "shasum" else "",
            PWF_TRUSTED_PYTHON=sys.executable,
        )
        self.assertEqual(0, result.returncode, result.stderr)
        plan = store / (store / ".active_plan").read_text().strip()
        self.assertEqual("autonomous gate", (plan / ".mode").read_text().strip())
        self.assertTrue((plan / ".attestation").is_file())
        self.assertEqual([str(project.resolve())], hash_log.read_text().splitlines())

    def test_unused_trailing_tool_directory_is_not_visited(self):
        project = self.root / "project"
        project.mkdir()
        unused = self.root / "unused-profile"
        unused.mkdir()
        # Shell tracing includes raw bytes from the accent table. Inspect cd arguments as bytes.
        result = subprocess.run(
            [shutil.which("sh"), "-x", str(INIT), "Path check"], cwd=project,
            env={**self.env, "PATH": os.environ["PATH"] + ":" + str(unused)},
            capture_output=True, timeout=30,
        )
        self.assertEqual(0, result.returncode, result.stderr)
        directory_changes = [line for line in result.stderr.splitlines()
                             if line.lstrip(b"+ ").startswith(b"cd ")]
        self.assertFalse(any(os.fsencode(unused) in line for line in directory_changes))

    def test_name_is_reserved_before_a_directory_exists(self):
        from datetime import date

        planning = self.root / ".planning"
        planning.mkdir()
        base = f"{date.today().isoformat()}-same"
        claim = planning / (".init-claim-" + base)
        claim.write_bytes(b"held by the first initializer")

        result = self.run_init("Same")
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(base + "-2", (planning / ".active_plan").read_text().strip())
        self.assertEqual(b"held by the first initializer", claim.read_bytes())
        self.assertFalse((planning / base).exists())
        self.assertEqual([claim], list(planning.glob(".init-claim-*")))

        claim.unlink()
        retry = self.run_init("Same")
        self.assertEqual(0, retry.returncode, retry.stderr)
        self.assertEqual(base, (planning / ".active_plan").read_text().strip())
        self.assertEqual([], list(planning.glob(".init-claim-*")))

    def test_concurrent_named_plans_keep_distinct_ids(self):
        from concurrent.futures import ThreadPoolExecutor

        project = self.root / "project"
        project.mkdir()
        with ThreadPoolExecutor(max_workers=4) as executor:
            runs = [executor.submit(self.run_init, "Same", cwd=project) for _ in range(4)]
            for run in runs:
                result = run.result()
                self.assertEqual(0, result.returncode, result.stderr)
        planning = project / ".planning"
        plans = sorted(planning.glob("*/task_plan.md"))
        self.assertEqual(4, len(plans))
        base = plans[0].parent.name.split("-same")[0] + "-same"
        ids = {file.parent.name for file in plans}
        self.assertEqual({base, base + "-2", base + "-3", base + "-4"}, ids)
        self.assertIn((planning / ".active_plan").read_text().strip(), ids)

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
