#!/usr/bin/env python3

import json
import os
import runpy
import signal
import subprocess
import sys
import tempfile
import time
import unittest

from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[3]

BIN = ROOT / "package/transmission-ee/app/bin"

SOURCE = BIN / "service-launch.py"

S = runpy.run_path(str(SOURCE))

M = S["MUTATION"]

ERROR = S["ServiceLaunchError"]

PYTHON = str(Path(sys.executable).resolve())


class ServiceLaunchTests(unittest.TestCase):

    def setUp(self):

        self.temp = tempfile.TemporaryDirectory()

        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name)

        self.processes = []

        self.addCleanup(
            self.cleanup_processes
        )

    def cleanup_processes(self):

        for process in reversed(self.processes):

            if process.poll() is None:

                process.kill()

            try:

                process.communicate(timeout=5)

            except subprocess.TimeoutExpired:

                pass

    def wait_for(self, predicate, timeout=10):

        deadline = time.monotonic() + timeout

        while time.monotonic() < deadline:

            if predicate():

                return

            time.sleep(0.02)

        self.fail("Timed out waiting for service")

    def lock_available(self):

        try:

            with M["acquire_lock"](
                self.root,
                timeout=0,
            ):

                return True

        except M["MutationLockTimeout"]:

            return False

    def launch_command(
        self,
        filename,
        command,
    ):

        return [
            PYTHON,
            "-I",
            str(SOURCE),
            "--root",
            str(self.root),
            "--pid-file",
            filename,
            "--",
            *command,
        ]

    def start(
        self,
        descriptor,
        filename,
        command,
        session=True,
    ):

        process = subprocess.Popen(
            self.launch_command(
                filename,
                command,
            ),
            env=M["mutation_environment"](
                self.root,
                descriptor,
            ),
            pass_fds=(descriptor,),
            close_fds=True,
            start_new_session=session,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

        self.processes.append(process)

        return process

    def test_pid_publication(self):

        target = S["publish_pid"](
            self.root,
            "app.pid",
        )

        self.assertEqual(
            target.read_text(),
            f"{os.getpid()}\n",
        )

        self.assertEqual(
            target.stat().st_mode & 0o777,
            0o600,
        )

        self.assertEqual(
            target.stat().st_nlink,
            1,
        )

        self.assertFalse(
            list(
                self.root.glob(
                    ".service-pid-*.tmp"
                )
            )
        )

    def test_existing_pid_not_overwritten(self):

        target = self.root / "app.pid"

        target.write_text("12345\n")
        target.chmod(0o600)

        with self.assertRaises(ERROR):

            S["publish_pid"](
                self.root,
                "app.pid",
            )

        self.assertEqual(
            target.read_text(),
            "12345\n",
        )

    def test_pid_symlink_rejected(self):

        outside = self.root / "outside"

        outside.write_text("unchanged")

        (self.root / "app.pid").symlink_to(
            outside
        )

        with self.assertRaises(ERROR):

            S["publish_pid"](
                self.root,
                "app.pid",
            )

        self.assertEqual(
            outside.read_text(),
            "unchanged",
        )

    def test_pid_path_traversal_rejected(self):

        for value in (
            "../app.pid",
            "/tmp/app.pid",
            "arbitrary.pid",
        ):

            with self.subTest(value=value):

                with self.assertRaises(ERROR):

                    S["publish_pid"](
                        self.root,
                        value,
                    )

    def test_pid_publication_failure(self):

        with patch(
            "os.link",
            side_effect=OSError(
                "Injected publication failure"
            ),
        ):

            with self.assertRaises(OSError):

                S["publish_pid"](
                    self.root,
                    "app.pid",
                )

        self.assertFalse(
            (self.root / "app.pid").exists()
        )

        self.assertFalse(
            list(
                self.root.glob(
                    ".service-pid-*.tmp"
                )
            )
        )

    def test_missing_lock_rejected(self):

        environment = dict(os.environ)

        environment.pop(
            M["LOCK_ENV"],
            None,
        )

        result = subprocess.run(
            self.launch_command(
                "app.pid",
                ["/usr/bin/true"],
            ),
            env=environment,
            start_new_session=True,
            capture_output=True,
            timeout=10,
        )

        self.assertNotEqual(
            result.returncode, 0
        )

        self.assertFalse(
            (self.root / "app.pid").exists()
        )

    def test_missing_independent_session_rejected(self):

        with M["acquire_lock"](self.root) as fd:

            process = self.start(
                fd,
                "app.pid",
                ["/usr/bin/true"],
                session=False,
            )

            self.assertNotEqual(
                process.wait(timeout=10),
                0,
            )

        self.assertFalse(
            (self.root / "app.pid").exists()
        )

    def test_missing_executable_rejected(self):

        with M["acquire_lock"](self.root) as fd:

            process = self.start(
                fd,
                "app.pid",
                [
                    str(
                        self.root / "nonexistent"
                    )
                ],
            )

            self.assertNotEqual(
                process.wait(timeout=10),
                0,
            )

        self.assertFalse(
            (self.root / "app.pid").exists()
        )

    def test_real_exec_preserves_pid(self):

        ready = self.root / "ready"

        code = """
import json
import os
import pathlib
import sys
import time

root = pathlib.Path(sys.argv[1])

pid = int(
    (root / "app.pid").read_text()
)

assert pid == os.getpid()

state = {
    "pid": os.getpid(),
    "session": os.getsid(0),
    "lock_env": os.environ.get(
        "FNOS_MUTATION_LOCK_FD"
    ),
}

(root / "ready").write_text(
    json.dumps(state)
)

time.sleep(20)
"""

        with M["acquire_lock"](self.root) as fd:

            process = self.start(
                fd,
                "app.pid",
                [
                    PYTHON,
                    "-I",
                    "-c",
                    code,
                    str(self.root),
                ],
            )

            self.wait_for(ready.exists)

            result = json.loads(
                ready.read_text()
            )

            self.assertEqual(
                result["pid"],
                process.pid,
            )

            self.assertEqual(
                result["session"],
                process.pid,
            )

            self.assertIsNone(
                result["lock_env"]
            )

            self.assertFalse(
                self.lock_available()
            )

        # The real service remains alive but must
        # no longer retain the lifecycle lock.

        self.assertIsNone(process.poll())

        self.assertTrue(
            self.lock_available()
        )

    def test_exec_failure_retains_pid(self):

        # Executable permission is valid, but its
        # interpreter does not exist. Validation
        # succeeds and execve itself fails.

        program = self.root / "invalid-service"

        program.write_text(
            "#!/nonexistent-test-interpreter\n"
        )

        program.chmod(0o700)

        with M["acquire_lock"](self.root) as fd:

            process = self.start(
                fd,
                "gateway.pid",
                [str(program)],
            )

            self.assertNotEqual(
                process.wait(timeout=10),
                0,
            )

            self.assertEqual(
                (
                    self.root / "gateway.pid"
                ).read_text(),
                f"{process.pid}\n",
            )

        self.assertTrue(
            self.lock_available()
        )

    def test_sigkill_parent_during_launch_handoff(self):

        ready = self.root / "before-exec"

        release = self.root / "allow-exec"

        finished = self.root / "service-running"

        # Inject a pause immediately before execve,
        # after the real launcher has published its
        # PID and enabled close-on-exec.

        child_code = """
import os
import pathlib
import runpy
import sys
import time

source = sys.argv[1]
root = pathlib.Path(sys.argv[2])

s = runpy.run_path(source)

real_exec = os.execve

def paused_exec(path, argv, env):

    assert int(
        (root / "gateway.pid").read_text()
    ) == os.getpid()

    (root / "before-exec").write_text(
        str(os.getpid())
    )

    deadline = time.monotonic() + 15

    while not (root / "allow-exec").exists():

        if time.monotonic() >= deadline:
            raise SystemExit(1)

        time.sleep(0.02)

    real_exec(path, argv, env)

os.execve = paused_exec

s["launch"](
    root,
    "gateway.pid",
    [
        sys.executable,
        "-I",
        "-c",
        sys.argv[3],
        str(root),
    ],
)
"""

        service_code = """
import os
import pathlib
import sys
import time

root = pathlib.Path(sys.argv[1])

assert int(
    (root / "gateway.pid").read_text()
) == os.getpid()

assert "FNOS_MUTATION_LOCK_FD" not in os.environ

(root / "service-running").write_text(
    str(os.getpid())
)

deadline = time.monotonic() + 15

while not (root / "stop-service").exists():

    if time.monotonic() >= deadline:
        break

    time.sleep(0.02)
"""

        parent_code = """
import pathlib
import runpy
import subprocess
import sys

module = sys.argv[1]

root = pathlib.Path(sys.argv[2])

m = runpy.run_path(module)

with m["acquire_lock"](root) as fd:

    child = subprocess.Popen(
        [
            sys.executable,
            "-I",
            "-c",
            sys.argv[3],
            sys.argv[4],
            str(root),
            sys.argv[5],
        ],
        env=m["mutation_environment"](
            root,
            fd,
        ),
        pass_fds=(fd,),
        close_fds=True,
        start_new_session=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    child.wait(timeout=40)
"""

        parent = subprocess.Popen(
            [
                PYTHON,
                "-I",
                "-c",
                parent_code,
                str(BIN / "mutation-process.py"),
                str(self.root),
                child_code,
                str(SOURCE),
                service_code,
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
        )

        self.processes.append(parent)

        try:

            self.wait_for(ready.exists)

            pid = int(ready.read_text())

            self.assertEqual(
                (
                    self.root / "gateway.pid"
                ).read_text(),
                f"{pid}\n",
            )

            self.assertFalse(
                self.lock_available()
            )

            parent.kill()

            parent.wait(timeout=5)

            self.assertEqual(
                parent.returncode,
                -signal.SIGKILL,
            )

            # The launching parent is gone. The
            # startup helper still holds the lock.

            self.assertFalse(
                self.lock_available()
            )

            self.assertFalse(
                finished.exists()
            )

            release.touch()

            self.wait_for(finished.exists)

            self.assertEqual(
                finished.read_text(),
                str(pid),
            )

            self.wait_for(
                self.lock_available
            )

            # The service is still alive after exec,
            # without retaining the lifecycle lock.

            os.kill(pid, 0)

        finally:

            release.touch()

            (
                self.root / "stop-service"
            ).touch()


if __name__ == "__main__":

    unittest.main(verbosity=2)
