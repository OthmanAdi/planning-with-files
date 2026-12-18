"""The turn throttle is optional and may touch only its own private marker."""
from __future__ import annotations

import os
import runpy
import stat
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
INJECTOR = ROOT / "skills" / "planning-with-files" / "scripts" / "inject-plan.py"
turn_marker_seen = runpy.run_path(str(INJECTOR))["turn_marker_seen"]


class PrivateMarkerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="pwf-private-marker-")
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.cache = self.home / ".cache"
        self.root = self.cache / "pwf-turn"
        self.env = {"HOME": str(self.home), "PWF_SESSION_ID": "one"}

    def seen(self, action="claim"):
        return turn_marker_seen(action, self.env, str(self.home), str(self.home))

    def test_no_shared_temporary_or_relative_cache_fallback(self):
        self.env = {"TMPDIR": str(self.home)}
        self.assertFalse(self.seen())
        self.assertFalse((self.home / "pwf-turn").exists())
        for key in ("HOME", "XDG_CACHE_HOME"):
            self.env = {key: "relative"}
            with mock.patch.object(os, "mkdir") as mkdir:
                self.assertFalse(self.seen())
                mkdir.assert_not_called()

    def test_clear_never_creates_a_directory(self):
        self.assertFalse(self.seen("clear"))
        self.assertFalse(self.cache.exists())

    def test_simultaneous_first_claims_have_one_winner(self):
        with ThreadPoolExecutor(max_workers=4) as threads:
            results = list(threads.map(self.seen, ["claim"] * 8))
        self.assertEqual(1, results.count(False))
        marker, = self.root.iterdir()
        self.assertEqual(b"", marker.read_bytes())
        if os.name == "posix":
            self.assertEqual(0o700, stat.S_IMODE(self.root.stat().st_mode))
            self.assertEqual(0o600, stat.S_IMODE(marker.stat().st_mode))
        self.seen("clear")
        self.assertFalse(marker.exists())

    def test_non_ascii_cache_path_records_and_clears_one_reminder(self):
        cache = self.home / "Café 東京"
        self.env["XDG_CACHE_HOME"] = str(cache)
        self.assertFalse(self.seen())
        self.assertTrue(self.seen())
        self.seen("clear")
        self.assertEqual([], list((cache / "pwf-turn").iterdir()))
        self.assertFalse(self.seen())

    def test_multiple_links_do_not_suppress_or_get_cleared(self):
        self.assertFalse(self.seen())
        marker, = self.root.iterdir()
        os.link(marker, self.home / "other-name")
        self.assertFalse(self.seen())
        self.seen("clear")
        self.assertEqual(2, marker.stat().st_nlink)

    def directory_link(self, link):
        target = self.home / "other"
        target.mkdir(mode=0o700)
        if os.name == "nt":
            import _winapi

            _winapi.CreateJunction(str(target), str(link))
        else:
            link.symlink_to(target, target_is_directory=True)
        return target

    def test_linked_home_is_not_used_to_create_a_cache(self):
        linked_home = self.home / "linked-home"
        target = self.directory_link(linked_home)
        self.env["HOME"] = str(linked_home)
        self.assertFalse(self.seen())
        self.assertEqual([], list(target.iterdir()))

    def test_cache_directory_links_are_not_entered(self):
        self.cache.mkdir()
        target = self.directory_link(self.root)
        self.assertFalse(self.seen())
        self.assertFalse(self.seen())
        self.seen("clear")
        self.assertEqual([], list(target.iterdir()))

    @unittest.skipUnless(os.name == "posix", "POSIX permissions")
    def test_shared_or_foreign_directories_remain_untouched(self):
        self.root.mkdir(parents=True)
        self.root.chmod(0o777)
        self.assertFalse(self.seen())
        self.assertEqual(0o777, stat.S_IMODE(self.root.stat().st_mode))
        self.assertEqual([], list(self.root.iterdir()))
        self.root.chmod(0o700)
        with mock.patch.object(os, "getuid", return_value=os.getuid() + 1):
            self.assertFalse(self.seen())
            self.assertEqual([], list(self.root.iterdir()))

    @unittest.skipUnless(os.name == "posix", "POSIX permissions")
    def test_owner_only_upgrade_and_rejection_of_public_slots(self):
        self.root.mkdir(parents=True)
        self.root.chmod(0o755)
        self.assertFalse(self.seen())
        self.assertEqual(0o700, stat.S_IMODE(self.root.stat().st_mode))
        marker, = self.root.iterdir()
        marker.chmod(0o666)
        self.assertFalse(self.seen())
        self.seen("clear")
        self.assertTrue(marker.exists())

    @unittest.skipUnless(os.name == "nt", "Windows access control")
    def test_new_windows_cache_has_explicit_user_ownership_and_access(self):
        # The token's default owner can be a group on elevated runners.
        # Check the on-disk ACL independently of the hook's own validator.
        import subprocess

        self.cache.mkdir()
        self.assertFalse(self.seen())
        script = """
        $ErrorActionPreference = 'Stop'
        $acl = [IO.Directory]::GetAccessControl($env:PWF_TEST_DIRECTORY)
        $sid = [System.Security.Principal.SecurityIdentifier]
        $user = [System.Security.Principal.WindowsIdentity]::GetCurrent().User
        if ($acl.GetOwner($sid) -ne $user) { throw 'not owned by current user' }
        if (-not $acl.AreAccessRulesProtected) { throw 'inherited DACL' }
        $access = $acl.GetAccessRules($true, $false, $sid)
        if ($user -notin $access.IdentityReference) { throw 'missing explicit user access' }
        """
        subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                       env=dict(os.environ, PWF_TEST_DIRECTORY=str(self.root)), check=True)
        self.assertTrue(self.seen())

    @unittest.skipUnless(os.name == "nt", "Windows access control")
    def test_existing_windows_cache_with_extra_readers_is_never_repaired(self):
        import subprocess

        self.root.mkdir(parents=True)
        subprocess.run(["icacls", str(self.root), "/grant", "*S-1-5-32-545:(OI)(CI)(RX)"],
                       check=True, stdout=subprocess.DEVNULL)
        self.assertFalse(self.seen())
        self.assertFalse(self.seen())
        self.assertEqual([], list(self.root.iterdir()))

    @unittest.skipUnless(os.name == "nt", "Windows access control")
    def test_failed_directory_access_check_keeps_reminder_and_marker(self):
        self.assertFalse(self.seen())
        marker, = self.root.iterdir()
        with mock.patch.dict(turn_marker_seen.__globals__, {"_private_windows_turn_directory": lambda fd: False}):
            self.assertFalse(self.seen())
            self.seen("clear")
            self.assertTrue(marker.exists())
