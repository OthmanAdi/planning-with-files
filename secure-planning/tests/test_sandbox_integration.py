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
    fd = open("/bin/not-writable", O_CREAT|O_WRONLY, 0600);
    if (fd >= 0) return 16;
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

    def test_fail_closed_and_no_host_fallback(self):
        self.assertNotEqual(self.run_sandbox("/bin/probe", root=True).returncode, 0)
        link = self.base / "linked"
        link.symlink_to(self.workspace, target_is_directory=True)
        self.assertNotEqual(self.run_sandbox("/bin/probe", workspace=link).returncode, 0)
        self.assertNotEqual(self.run_sandbox("/bin/probe", rootfs=self.workspace).returncode, 0)
        self.assertNotEqual(self.run_sandbox("/bin/probe", rootfs="/").returncode, 0)
        self.assertNotEqual(self.run_sandbox("probe").returncode, 0)
        self.assertFalse((self.workspace / "probe.out").exists())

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


if __name__ == "__main__":
    unittest.main()
