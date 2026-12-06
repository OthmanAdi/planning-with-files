"""Real offline sandbox tests. Requires ephemeral Linux runner with userns support."""
import json
import os
from pathlib import Path
import pwd
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

LAUNCHER = Path(__file__).resolve().parents[1] / "offline_sandbox.py"
PROBE = r"""
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sched.h>
#include <signal.h>
#include <sys/syscall.h>
#include <sys/wait.h>
#include <sys/socket.h>
#include <sys/types.h>
#include <sys/statvfs.h>
#include <unistd.h>
int main(int argc, char **argv) {
    int fd;
    if (argc > 1 && strcmp(argv[1], "sleep") == 0) {
        sleep(4);
        fd = open("/work/escaped-timeout", O_CREAT|O_WRONLY, 0600);
        if (fd >= 0) close(fd);
        return 0;
    }
    if (argc > 1 && strcmp(argv[1], "large") == 0) {
        for (int i=0; i<70000; ++i) putchar('a');
        return 0;
    }
    if (getuid() == 0 || getenv("PWF_TEST_SECRET") != NULL) return 11;
    if (socket(AF_INET, SOCK_STREAM, 0) != -1 || errno != EPERM) return 12;
    if (socket(AF_UNIX, SOCK_STREAM, 0) != -1 || errno != EPERM) return 13;
    if (unshare(CLONE_NEWUSER) != -1 || errno != EPERM) return 19;
    if (setns(-1, 0) != -1 || errno != EPERM) return 20;
    if (syscall(SYS_clone3, NULL, 0) != -1 || errno != ENOSYS) return 21;
    if (syscall(SYS_clone, CLONE_NEWUSER | SIGCHLD, NULL, NULL, NULL, 0) != -1 || errno != EPERM) return 22;
    pid_t child = fork();
    if (child < 0) return 23;
    if (child == 0) _exit(0);
    int status;
    if (waitpid(child, &status, 0) != child || !WIFEXITED(status) || WEXITSTATUS(status)) return 24;
    fd = open("/host-canary", O_RDONLY);
    if (fd >= 0 || errno != ENOENT) return 14;
    if (argc > 1) {
        fd = open(argv[1], O_RDONLY);
        if (fd >= 0) return 15;
    }
    struct statvfs bin_mount;
    if (statvfs("/bin", &bin_mount) != 0 || !(bin_mount.f_flag & ST_RDONLY)) return 16;
    fd = open("/work/probe.out", O_CREAT|O_WRONLY|O_TRUNC, 0600);
    if (fd < 0) return 17;
    if (write(fd, "ok\n", 3) != 3) return 18;
    close(fd);
    puts("sandbox-ok");
    return 0;
}
"""


@unittest.skipUnless(sys.platform == "linux" and os.geteuid() == 0
                     and os.environ.get("PWF_SANDBOX_INTEGRATION") == "1",
                     "requires explicit ephemeral root fixture provisioning")
class SandboxIntegration(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="pwf-sandbox-")
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.base.chmod(0o755)
        self.user = pwd.getpwnam("nobody")
        self.runtime = self.base / "runtime"
        self.runtime.mkdir(mode=0o755)
        for name in ("bin", "work", "proc", "dev", "tmp", "run", "home", "root", "var/tmp"):
            (self.runtime / name).mkdir(parents=True, exist_ok=True, mode=0o755)
        source = self.base / "probe.c"
        source.write_text(PROBE)
        subprocess.run(["/usr/bin/gcc", "-static", "-O2", "-Wall", "-Wextra", "-Werror",
                        str(source), "-o", str(self.runtime / "bin/probe")], check=True, timeout=30)
        self.workspace = self.base / "workspace"
        self.workspace.mkdir(mode=0o700)
        os.chown(self.workspace, self.user.pw_uid, self.user.pw_gid)
        self.launcher = self.base / "offline_sandbox.py"
        shutil.copyfile(LAUNCHER, self.launcher)
        self.launcher.chmod(0o644)
        self.canary = self.base / "outside-canary"
        self.canary.write_text("host-only")
        self.canary.chmod(0o644)

    def run_sandbox(self, *command, timeout=20, rootfs=None, workspace=None, root=False):
        uid = 0 if root else self.user.pw_uid
        gid = 0 if root else self.user.pw_gid
        return subprocess.run([sys.executable, "-I", "-B", str(self.launcher),
                               "--rootfs", str(rootfs or self.runtime),
                               "--workspace", str(workspace or self.workspace),
                               "--timeout", str(timeout), "--", *map(str, command)],
                              user=uid, group=gid, extra_groups=[], cwd="/",
                              env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8",
                                   "PWF_TEST_SECRET": "synthetic-secret"},
                              capture_output=True, timeout=timeout+15)

    def test_real_namespace_seccomp_and_mounts(self):
        p = self.run_sandbox("/bin/probe", self.canary)
        self.assertEqual(p.returncode, 0, (p.stdout, p.stderr))
        result = json.loads(p.stdout)
        self.assertIn("sandbox-ok", result["stdout"]["text"])
        self.assertEqual((self.workspace / "probe.out").read_text(), "ok\n")
        self.assertFalse((self.runtime / "bin/not-writable").exists())
        self.assertEqual(self.canary.read_text(), "host-only")

    def test_invalid_sandbox_configuration_is_refused(self):
        self.assertNotEqual(self.run_sandbox("/bin/probe", root=True).returncode, 0)
        link = self.base / "linked"
        link.symlink_to(self.workspace, target_is_directory=True)
        self.assertNotEqual(self.run_sandbox("/bin/probe", workspace=link).returncode, 0)
        self.assertNotEqual(self.run_sandbox("/bin/probe", rootfs=self.workspace).returncode, 0)
        self.assertNotEqual(self.run_sandbox("/bin/probe", rootfs="/").returncode, 0)
        self.assertNotEqual(self.run_sandbox("probe").returncode, 0)
        self.assertFalse((self.workspace / "probe.out").exists())

    def test_missing_sandbox_command_does_not_run_on_host(self):
        marker = self.workspace / "host-fallback"
        self.assertTrue(os.access("/usr/bin/touch", os.X_OK))
        self.assertFalse((self.runtime / "usr/bin/touch").exists())
        process = self.run_sandbox("/usr/bin/touch", marker)
        self.assertNotEqual(process.returncode, 0)
        result = json.loads(process.stdout)
        self.assertEqual(result["kind"], "untrusted-command-output")
        self.assertEqual(result["returncode"], process.returncode)
        self.assertIn("/usr/bin/touch", result["stderr"]["text"])
        self.assertFalse(marker.exists())

    def test_workspace_preflight_refuses_unsafe_inodes(self):
        import socket
        # A provisioned hardlink is an existing alias to a host inode: a
        # mount namespace does not sever that alias. Only synthetic fixtures.
        self.canary.chmod(0o600)
        os.chown(self.canary, self.user.pw_uid, self.user.pw_gid)
        entry = self.workspace / "unsafe"
        os.link(self.canary, entry)
        self.assertNotEqual(self.run_sandbox("/bin/probe").returncode, 0)
        entry.unlink()
        os.mkfifo(entry, 0o600)
        os.chown(entry, self.user.pw_uid, self.user.pw_gid)
        self.assertNotEqual(self.run_sandbox("/bin/probe").returncode, 0)
        entry.unlink()
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
            listener.bind(str(entry))
            os.chown(entry, self.user.pw_uid, self.user.pw_gid)
            self.assertNotEqual(self.run_sandbox("/bin/probe").returncode, 0)
        entry.unlink()
        entry.mkdir(mode=0o777)
        os.chown(entry, self.user.pw_uid, self.user.pw_gid)
        entry.chmod(0o777)
        self.assertNotEqual(self.run_sandbox("/bin/probe").returncode, 0)
        entry.rmdir()
        entry.write_text("foreign fixture")
        self.assertNotEqual(self.run_sandbox("/bin/probe").returncode, 0)
        entry.unlink()
        self.assertFalse((self.workspace / "probe.out").exists())
        self.assertEqual(self.canary.read_text(), "host-only")

        # Ordinary owned files and symbolic links remain usable; the scan
        # never follows a symlink, and it resolves inside the isolated root.
        entry.symlink_to(self.canary)
        os.chown(entry, self.user.pw_uid, self.user.pw_gid, follow_symlinks=False)
        result = self.run_sandbox("/bin/probe", "/work/unsafe")
        self.assertEqual(result.returncode, 0, (result.stdout, result.stderr))
        self.assertEqual(self.canary.read_text(), "host-only")

    def test_output_bounded_and_timeout_kills_work(self):
        p = self.run_sandbox("/bin/probe", "large")
        self.assertEqual(p.returncode, 0, (p.stdout, p.stderr))
        result = json.loads(p.stdout)
        self.assertTrue(result["stdout"]["truncated"])
        self.assertEqual(len(result["stdout"]["text"]), 65536)
        p = self.run_sandbox("/bin/probe", "sleep", timeout=1)
        self.assertEqual(p.returncode, 124, (p.stdout, p.stderr))
        self.assertTrue(json.loads(p.stdout)["timeout"])
        time.sleep(4.5)
        self.assertFalse((self.workspace / "escaped-timeout").exists())


    def test_installed_mcp_offline_end_to_end(self):
        import importlib.util
        from contextlib import ExitStack
        import hashlib
        spec = importlib.util.spec_from_file_location("installer", LAUNCHER.with_name("install_release.py"))
        installer = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(installer)
        # The installed adapter must have only root-owned, non-writable ancestors.
        with tempfile.TemporaryDirectory(prefix="pwf-installed-", dir="/run") as temp:
            dest = Path(temp)
            dest.chmod(0o755)
            source = LAUNCHER.parents[1]
            revision = "a" * 40
            with ExitStack() as stack:
                fd = installer.absolute_dir(str(source), stack)
                raw = installer.manifest(fd, revision)
            expected = hashlib.sha256(raw).hexdigest()
            result = installer.install(str(source), str(dest), revision, raw, expected)
            release = Path(result["release"])
            with self.assertRaises(ValueError):
                installer.install(str(source), str(dest), revision, raw, expected)
            self.assertEqual((release / "manifest.json").read_bytes(), raw)
            for file in installer.FILES:
                info = (release / file).stat()
                self.assertEqual(info.st_uid, 0)
                self.assertEqual(info.st_mode & 0o777, 0o644)
            config = dest / "agent.json"
            config.write_text(json.dumps({"format": "pwf-agent-config-v1", "uid": self.user.pw_uid,
                                          "rootfs": str(self.runtime), "workspace": str(self.workspace),
                                          "plan_id": "job", "timeout": 20}))
            config.chmod(0o644)
            command = [sys.executable, "-I", "-B", str(release / "secure-planning/agent_mcp.py"),
                       "--config", str(config)]
            messages = [
                {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "plan_init", "arguments": {}}},
                {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                 "params": {"name": "offline_exec", "arguments": {"argv": ["/bin/probe", str(self.canary)]}}},
                {"jsonrpc": "2.0", "id": 5, "method": "tools/call",
                 "params": {"name": "offline_exec", "arguments": {"argv": ["/bin/probe"], "workspace": "/"}}},
            ]
            payload = b"".join(json.dumps(m).encode() + b"\n" for m in messages)
            env = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "PWF_TEST_SECRET": "synthetic-secret"}
            p = subprocess.run(command, input=payload, capture_output=True, timeout=40,
                               user=self.user.pw_uid, group=self.user.pw_gid, extra_groups=[], env=env, cwd="/")
            self.assertEqual(p.returncode, 0, p.stderr)
            replies = {obj["id"]: obj for obj in map(json.loads, p.stdout.splitlines())}
            self.assertEqual(set(replies), {1, 2, 3, 4, 5})
            self.assertEqual(len(replies[2]["result"]["tools"]), 5)
            self.assertFalse(replies[3]["result"]["isError"])
            self.assertFalse(replies[4]["result"]["isError"], replies[4])
            self.assertTrue(replies[5]["result"]["isError"])
            output = json.loads(replies[4]["result"]["content"][0]["text"])
            self.assertIn("sandbox-ok", output["stdout"]["text"])
            self.assertEqual((self.workspace / "probe.out").read_text(), "ok\n")
            self.assertTrue((self.workspace / ".planning/job/task_plan.md").is_file())
            # Credential-like notes are refused and no value is echoed.
            plan = self.workspace / ".planning/job/task_plan.md"
            before = plan.read_bytes()
            bad = {"jsonrpc": "2.0", "id": 6, "method": "tools/call",
                   "params": {"name": "plan_write", "arguments": {"file": "task_plan.md",
                              "expect": hashlib.sha256(before).hexdigest(),
                              "content": "-----BEGIN PRIVATE KEY-----"}}}
            p = subprocess.run(command, input=b"".join(json.dumps(m).encode() + b"\n"
                               for m in [*messages[:2], bad]), capture_output=True, timeout=20,
                               user=self.user.pw_uid, group=self.user.pw_gid, extra_groups=[], env=env, cwd="/")
            self.assertEqual(p.returncode, 0, p.stderr)
            reply = json.loads(p.stdout.splitlines()[-1])
            self.assertTrue(reply["result"]["isError"])
            self.assertNotIn(b"PRIVATE KEY", p.stdout)
            self.assertEqual(plan.read_bytes(), before)
            denied = subprocess.run(command, input=payload, capture_output=True, timeout=5,
                                    env=env, cwd="/")
            self.assertNotEqual(denied.returncode, 0)




if __name__ == "__main__":
    unittest.main()
