"""V7/V8: installer verification, fixed scope, bounded protocol and mutation tests."""
from contextlib import ExitStack
import importlib.util
import json
import os
from pathlib import Path
import random
import subprocess
import tempfile
import unittest
from unittest.mock import patch

BASE = Path(__file__).resolve().parents[1]


def load(name):
    spec = importlib.util.spec_from_file_location(name, BASE / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


installer = load("install_release")
mcp = load("agent_mcp")
REV = "c" * 40


class InstallerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.source = Path(self.tmp.name)
        for name in installer.FILES:
            path = self.source / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(name.encode())

    def test_manifest_and_payload(self):
        with ExitStack() as stack:
            src = installer.absolute_dir(str(self.source), stack)
            raw = installer.manifest(src, REV)
            expected = installer.digest(raw)
            self.assertEqual(len(installer.verified_payload(src, raw, expected, REV)), len(installer.FILES))
            for bad, rev in ((expected, "d" * 40), ("0" * 64, REV)):
                with self.assertRaises(ValueError):
                    installer.verified_payload(src, raw, bad, rev)
            (self.source / installer.FILES[-1]).write_bytes(b"changed")
            with self.assertRaises(ValueError):
                installer.verified_payload(src, raw, expected, REV)

    def test_links_fifo_and_extra_paths(self):
        with ExitStack() as stack:
            src = installer.absolute_dir(str(self.source), stack)
            raw = installer.manifest(src, REV)
            m = installer.parse(raw)
            m["files"]["../escape"] = "0" * 64
            bad = installer.canonical(m)
            with self.assertRaises(ValueError):
                installer.verified_payload(src, bad, installer.digest(bad), REV)
            f = self.source / installer.FILES[-1]
            f.unlink()
            f.symlink_to(self.source / installer.FILES[0])
            with self.assertRaises((OSError, ValueError)):
                installer.manifest(src, REV)
            f.unlink()
            os.link(self.source / installer.FILES[0], f)
            with self.assertRaises(ValueError):
                installer.manifest(src, REV)
            f.unlink()
            os.mkfifo(f)
            with self.assertRaises(ValueError):
                installer.manifest(src, REV)


class MCPTests(unittest.TestCase):
    def setUp(self):
        self.config = {"format": "pwf-agent-config-v1", "uid": 1001,
                       "workspace": "/srv/jobs/job", "rootfs": "/opt/rootfs",
                       "plan_id": "job", "timeout": 90}
        self.calls = []
        def invoke(config, name, args):
            self.calls.append((name, args))
            argv, stdin, deadline = mcp.build_call(config, name, args)
            return {"content": [{"type": "text", "text": json.dumps(argv)}], "isError": False}
        self.session = mcp.Session(self.config, invoke)

    def call(self, method, params=None, id_=1):
        return self.session.handle({"jsonrpc": "2.0", "id": id_, "method": method,
                                    "params": params or {}})

    def ready(self):
        result = self.call("initialize", {"protocolVersion": "2025-06-18"})["result"]
        self.assertEqual(result["protocolVersion"], "2025-06-18")
        self.session.handle({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def test_handshake_and_fixed_tools(self):
        self.assertIn("error", self.call("tools/list"))
        self.ready()
        self.assertEqual(len(self.call("tools/list")["result"]["tools"]), 5)
        result = self.call("tools/call", {"name": "offline_exec", "arguments": {"argv": ["/bin/echo", "hi"]}})
        cmd = json.loads(result["result"]["content"][0]["text"])
        self.assertIn("/srv/jobs/job", cmd)
        self.assertEqual(cmd[-3:], ["--", "/bin/echo", "hi"])
        self.assertEqual(len(self.calls), 1)
        self.session.handle({"jsonrpc": "2.0", "method": "tools/call",
                             "params": {"name": "offline_exec", "arguments": {"argv": ["/bin/echo"]}}})
        self.assertEqual(len(self.calls), 1)

    def test_optional_call_arguments_and_metadata(self):
        self.ready()
        for params in ({"name": "plan_status"}, {"name": "plan_status", "_meta": {"progressToken": 12}}):
            self.assertFalse(self.call("tools/call", params)["result"]["isError"])
            self.assertEqual(self.calls[-1], ("plan_status", {}))
        self.assertTrue(self.call("tools/call", {"name": "plan_read"})["result"]["isError"])
        self.assertTrue(self.call("tools/call", {"name": "plan_status", "_meta": None})["result"]["isError"])

    def test_arguments_cannot_change_authority(self):
        self.ready()
        attacks = [
            ("offline_exec", {"argv": ["/bin/echo"], "workspace": "/"}),
            ("offline_exec", {"argv": ["--rootfs", "/"]}),
            ("offline_exec", {"argv": ["/../bin/sh"]}),
            ("offline_exec", {"argv": ["/bin/echo", "\x00"]}),
            ("offline_exec", {"argv": ["/bin/echo"] + ["x" * 4097]}),
            ("plan_read", {"file": "../secret"}),
            ("plan_write", {"file": "task_plan.md", "expect": "x", "content": "test"}),
            ("plan_write", {"file": "task_plan.md", "expect": "a" * 64, "content": "x" * (mcp.MAX_PLAN + 1)}),
            ("controller", {"action": "complete"}),
            ("plan_status", {"plan_id": "other"}),
        ]
        for name, args in attacks:
            with self.subTest(name=name):
                self.assertTrue(self.call("tools/call", {"name": name, "arguments": args})["result"]["isError"])

    def test_config_strict_and_malformed_protocol(self):
        self.assertEqual(mcp.config_from(mcp.canonical(self.config)), self.config)
        for key, value in (("uid", 0), ("uid", True), ("timeout", 0), ("timeout", 301),
                           ("workspace", "../escape"), ("workspace", "/"), ("plan_id", "../../other")):
            with self.assertRaises(ValueError):
                mcp.config_from(mcp.canonical(dict(self.config, **{key: value})))
        for rootfs, workspace in (("/opt/runtime", "/opt/runtime"),
                                  ("/opt/runtime", "/opt/runtime/work"),
                                  ("/opt/runtime/work", "/opt/runtime"),
                                  ("/opt/runtime/.", "/opt/runtime")):
            with self.subTest(rootfs=rootfs, workspace=workspace), self.assertRaises(ValueError):
                mcp.config_from(mcp.canonical(dict(self.config, rootfs=rootfs, workspace=workspace)))
        for raw in (b'{"method":"ping","method":"tools/call"}', b'{"x":NaN}', b'\xff', b'[]'):
            with self.assertRaises(ValueError):
                mcp.decode(raw)
        self.assertIn("error", self.session.handle({"jsonrpc": "2.0", "id": True, "method": "ping"}))

    @patch.object(mcp.subprocess, "run")
    def test_seeded_malformed_requests_never_execute(self, run):
        self.session = mcp.Session(self.config)
        self.ready()
        rng = random.Random(20261205)
        for i in range(500):
            # Random inputs are structurally invalid or have the wrong tool shape.
            data = {"jsonrpc": "2.0", "id": i, "method": "tools/call",
                    "params": {"name": "offline_exec", "arguments": {"argv": rng.choice(
                        [None, True, [], ["/bin/echo", i], ["relative"], ["/bin/echo", "\x00"]])}}}
            result = self.session.handle(data)
            self.assertTrue(result["result"]["isError"])
        run.assert_not_called()

        def return_status(argv, *, stdout, **kwargs):
            stdout.write(b'{"kind":"untrusted-data-metadata"}')
            return subprocess.CompletedProcess(argv, 0)

        run.side_effect = return_status
        result = self.call("tools/call", {"name": "plan_status"})
        self.assertFalse(result["result"]["isError"])
        run.assert_called_once()
        self.assertEqual(run.call_args.args[0][-1], "status")


if __name__ == "__main__":
    unittest.main()
