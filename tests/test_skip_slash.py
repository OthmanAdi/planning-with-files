"""Claude slash command filtering is opt-in and limited to prompt context (#403)."""
import json
import shutil
import unittest

import test_pretool_throttle as throttle


@unittest.skipUnless(shutil.which("sh"), "requires POSIX sh")
class SkipSlashTests(unittest.TestCase):
    setUp = throttle.PretoolThrottleTests.setUp
    tearDown = throttle.PretoolThrottleTests.tearDown
    call = throttle.PretoolThrottleTests.call

    def test_skip_only_command_prompts(self):
        for route in ("python", "shell", "standalone", "standalone-shell"):
            with self.subTest(route=route):
                payload = json.dumps({"session_id": route, "prompt": "  /other:roll-up child"})
                self.assertIn("Throttle plan", self.call("userprompt", route, payload=payload))
                self.assertEqual("", self.call("userprompt", route, payload=payload, PWF_SKIP_SLASH="1"))
                normal = json.dumps({"prompt": "/tmp/work/report.md needs review", "nested": {"prompt": "/other"}})
                self.assertIn("Throttle plan", self.call("userprompt", route, payload=normal, PWF_SKIP_SLASH="1"))

    def test_skipped_prompt_rearms_nudges_without_seeding_a_view(self):
        for route in ("python", "shell", "standalone", "standalone-shell"):
            with self.subTest(route=route):
                settings = dict(payload=json.dumps({"session_id": route, "prompt": "/status"}), PWF_SKIP_SLASH="1")
                self.assertIn("Update progress.md", self.call("posttool", route, **settings))
                self.assertEqual("", self.call("userprompt", route, **settings))
                self.assertIn("Update progress.md", self.call("posttool", route, **settings))
                self.assertIn("Throttle plan", self.call("pretool", route, **settings))

    def test_slash_command_with_a_rejected_selector_clears_the_old_view(self):
        for route in ("python", "shell", "standalone", "standalone-shell"):
            with self.subTest(route=route):
                self.assertIn("Throttle plan", self.call("userprompt", route, session=route))
                payload = json.dumps({"session_id": route, "prompt": "/status"})
                self.assertEqual("", self.call("userprompt", route, payload=payload,
                                               PWF_SKIP_SLASH="1", PLAN_ID="invalid/selection"))
                self.assertIn("Throttle plan", self.call("pretool", route, session=route))

    def test_missing_identity_and_malformed_prompts(self):
        for route in ("python", "standalone"):
            self.assertEqual("", self.call("userprompt", route, payload='{"prompt":"/plan"}', PWF_SKIP_SLASH="1"))
            for payload in ('{"prompt":123}', 'invalid', '{"prompt":"please use /status"}'):
                self.assertIn("Throttle plan", self.call("userprompt", route, payload=payload, PWF_SKIP_SLASH="1"))
