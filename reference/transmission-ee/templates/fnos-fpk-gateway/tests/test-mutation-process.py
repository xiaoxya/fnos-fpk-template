#!/usr/bin/env python3

import fcntl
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


ROOT = Path(__file__).resolve().parents[3]

SOURCE = (
    ROOT
    / "package/transmission-ee/app/bin"
    / "mutation-process.py"
)

M = runpy.run_path(str(SOURCE))

ERROR = M["MutationProcessError"]

TIMEOUT = M["MutationLockTimeout"]

LOCK_ENV = M["LOCK_ENV"]

PYTHON = str(Path(sys.executable).resolve())


class MutationProcessTests(unittest.TestCase):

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

        self.fail("Timed out waiting for process state")

    def external_lock_available(self):

        result = subprocess.run(
            [
                "/usr/bin/flock",
                "-n",
                str(self.root / "lifecycle.lock"),
                "/usr/bin/true",
            ],
            capture_output=True,
            timeout=5,
        )

        self.assertIn(
            result.returncode,
            (0, 1),
        )

        return result.returncode == 0

    def test_lock_acquisition(self):

        with M["acquire_lock"](self.root) as fd:

            self.assertGreaterEqual(fd, 3)

            self.assertFalse(
                self.external_lock_available()
            )

        self.assertTrue(
            self.external_lock_available()
        )

    def test_lock_timeout(self):

        with M["acquire_lock"](self.root):

            with self.assertRaises(TIMEOUT):

                with M["acquire_lock"](
                    self.root,
                    timeout=0,
                ):

                    self.fail("Unexpected lock acquisition")

    def test_lock_permissions(self):

        with M["acquire_lock"](self.root):

            mode = (
                self.root / "lifecycle.lock"
            ).stat().st_mode & 0o777

            self.assertEqual(mode, 0o600)

    def test_lock_noninheritable_by_default(self):

        with M["acquire_lock"](self.root) as fd:

            self.assertFalse(
                os.get_inheritable(fd)
            )

    def test_unsafe_lock_permissions(self):

        path = self.root / "lifecycle.lock"

        path.touch()
        path.chmod(0o666)

        with self.assertRaises(ERROR):

            with M["acquire_lock"](self.root):

                self.fail("Unsafe lock accepted")

    def test_symlink_lock_rejected(self):

        target = self.root / "target"

        target.touch()

        (
            self.root / "lifecycle.lock"
        ).symlink_to(target)

        with self.assertRaises(
            (ERROR, OSError)
        ):

            with M["acquire_lock"](self.root):

                self.fail("Symlink lock accepted")

    def test_hardlink_lock_rejected(self):

        target = self.root / "target"

        target.touch()
        target.chmod(0o600)

        os.link(
            target,
            self.root / "lifecycle.lock",
        )

        with self.assertRaises(ERROR):

            with M["acquire_lock"](self.root):

                self.fail("Hardlinked lock accepted")

    def test_descriptor_identity_mismatch(self):

        target = self.root / "other"

        target.touch()
        target.chmod(0o600)

        fd = os.open(target, os.O_RDWR)

        try:

            with M["acquire_lock"](self.root):

                with self.assertRaises(ERROR):

                    M["validate_descriptor"](
                        self.root,
                        fd,
                    )

        finally:

            os.close(fd)

    def test_unlocked_descriptor_rejected(self):

        with M["acquire_lock"](self.root):

            pass

        fd = os.open(
            self.root / "lifecycle.lock",
            os.O_RDWR,
        )

        try:

            with self.assertRaises(ERROR):

                M["inherited_descriptor"](
                    self.root,
                    {LOCK_ENV: str(fd)},
                )

        finally:

            os.close(fd)

    def test_separately_opened_descriptor_rejected(self):

        with M["acquire_lock"](self.root):

            fd = os.open(
                self.root / "lifecycle.lock",
                os.O_RDWR,
            )

            try:

                with self.assertRaises(ERROR):

                    M["inherited_descriptor"](
                        self.root,
                        {LOCK_ENV: str(fd)},
                    )

            finally:

                os.close(fd)

    def test_invalid_environment_descriptor(self):

        for value in (
            "",
            "-1",
            "abc",
            "0",
            "1",
            "2",
            "１２",
        ):

            with self.subTest(value=value):

                with self.assertRaises(ERROR):

                    M["inherited_descriptor"](
                        self.root,
                        {LOCK_ENV: value},
                    )

    def test_missing_descriptor_environment(self):

        self.assertIsNone(
            M["inherited_descriptor"](
                self.root,
                {},
            )
        )

    def test_environment_isolation(self):

        with M["acquire_lock"](self.root) as fd:

            result = M["mutation_environment"](
                self.root,
                fd,
                {
                    LOCK_ENV: "99999",
                    "LD_PRELOAD": "invalid",
                    "LD_LIBRARY_PATH": "/invalid",
                    "PATH": "/usr/bin:/bin",
                },
            )

            self.assertEqual(
                result[LOCK_ENV],
                str(fd),
            )

            self.assertNotIn(
                "LD_PRELOAD", result
            )

            self.assertNotIn(
                "LD_LIBRARY_PATH", result
            )

    def test_mutation_child_inherits_lock(self):

        code = """
import os, runpy, sys
m = runpy.run_path(sys.argv[1])
fd = m["inherited_descriptor"](sys.argv[2])
assert fd is not None
print("LOCK_OK")
"""

        with M["acquire_lock"](self.root) as fd:

            result = M["run_mutation"](
                self.root,
                fd,
                [
                    PYTHON,
                    "-I",
                    "-c",
                    code,
                    str(SOURCE),
                    str(self.root),
                ],
                capture_output=True,
            )

            self.assertEqual(
                result.returncode, 0
            )

            self.assertEqual(
                result.stdout.strip(),
                "LOCK_OK",
            )

    def test_mutation_child_preserves_exit_code(self):

        with M["acquire_lock"](self.root) as fd:

            result = M["run_mutation"](
                self.root,
                fd,
                [
                    PYTHON,
                    "-I",
                    "-c",
                    "raise SystemExit(17)",
                ],
            )

            self.assertEqual(
                result.returncode, 17
            )

    def test_invalid_command_rejected(self):

        with M["acquire_lock"](self.root) as fd:

            for command in (
                [],
                ["python3", "-V"],
                [PYTHON, "bad\x00argument"],
            ):

                with self.subTest(command=command):

                    with self.assertRaises(ERROR):

                        M["run_mutation"](
                            self.root,
                            fd,
                            command,
                        )

    def test_invalid_timeout_rejected(self):

        with M["acquire_lock"](self.root) as fd:

            for value in (
                True,
                -1,
                float("nan"),
                float("inf"),
                181,
            ):

                with self.subTest(value=value):

                    with self.assertRaises(ERROR):

                        M["run_mutation"](
                            self.root,
                            fd,
                            ["/usr/bin/true"],
                            timeout=value,
                        )

    def test_service_does_not_inherit_lock(self):

        code = """
import json, os, sys

fd = int(sys.argv[1])

path = f"/proc/self/fd/{fd}"

target = (
    os.readlink(path)
    if os.path.exists(path)
    else ""
)

print(json.dumps({
    "lock_environment": os.environ.get(
        "FNOS_MUTATION_LOCK_FD"
    ),
    "descriptor_target": target,
    "pid": os.getpid(),
    "session": os.getsid(0),
}))
"""

        with M["acquire_lock"](self.root) as fd:

            process = M["spawn_service"](
                [
                    PYTHON,
                    "-I",
                    "-c",
                    code,
                    str(fd),
                ],
                environment={
                    **os.environ,
                    LOCK_ENV: str(fd),
                },
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )

            self.processes.append(process)

            stdout, stderr = process.communicate(
                timeout=10
            )

            self.assertEqual(
                process.returncode,
                0,
                stderr,
            )

            result = json.loads(stdout)

            self.assertIsNone(
                result["lock_environment"]
            )

            self.assertNotEqual(
                result["descriptor_target"],
                str(self.root / "lifecycle.lock"),
            )

            self.assertEqual(
                result["pid"],
                result["session"],
            )

    def test_long_running_service_does_not_block_lock(self):

        with M["acquire_lock"](self.root) as fd:

            service = M["spawn_service"](
                [
                    PYTHON,
                    "-I",
                    "-c",
                    "import time; time.sleep(20)",
                ],
                environment={
                    **os.environ,
                    LOCK_ENV: str(fd),
                },
            )

            self.processes.append(service)

        self.assertIsNone(service.poll())

        self.assertTrue(
            self.external_lock_available()
        )

    def test_parent_close_preserves_child_lock(self):

        with M["acquire_lock"](self.root) as fd:

            child = subprocess.Popen(
                [
                    PYTHON,
                    "-I",
                    "-c",
                    "import time; time.sleep(20)",
                ],
                pass_fds=(fd,),
                close_fds=True,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )

            self.processes.append(child)

        self.assertFalse(
            self.external_lock_available()
        )

        child.terminate()

        child.wait(timeout=5)

        self.assertTrue(
            self.external_lock_available()
        )

    def test_sigkill_parent_preserves_mutation_lock(self):

        ready = self.root / "child-ready"

        release = self.root / "child-release"

        finished = self.root / "child-finished"

        child_code = """
import pathlib
import sys
import time

ready, release, finished = map(
    pathlib.Path,
    sys.argv[1:],
)

ready.write_text("ready")

deadline = time.monotonic() + 15

while not release.exists():

    if time.monotonic() >= deadline:
        raise SystemExit(1)

    time.sleep(0.02)

finished.write_text("finished")
"""

        parent_code = """
import runpy
import sys

m = runpy.run_path(sys.argv[1])

root = sys.argv[2]

with m["acquire_lock"](root) as fd:

    m["run_mutation"](
        root,
        fd,
        [
            sys.executable,
            "-I",
            "-c",
            sys.argv[3],
            *sys.argv[4:],
        ],
        timeout=30,
    )
"""

        parent = subprocess.Popen(
            [
                PYTHON,
                "-I",
                "-c",
                parent_code,
                str(SOURCE),
                str(self.root),
                child_code,
                str(ready),
                str(release),
                str(finished),
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
        )

        self.processes.append(parent)

        try:

            self.wait_for(ready.exists)

            self.assertFalse(
                self.external_lock_available()
            )

            parent.kill()

            parent.wait(timeout=5)

            self.assertEqual(
                parent.returncode,
                -signal.SIGKILL,
            )

            # The original Worker is dead, but its
            # mutation child still owns the inherited
            # open file description.

            self.assertFalse(
                self.external_lock_available()
            )

            self.assertFalse(
                finished.exists()
            )

            release.touch()

            self.wait_for(finished.exists)

            self.wait_for(
                self.external_lock_available
            )

        finally:

            release.touch()

    def test_mutation_grandchild_inherits_lock(self):

        code = """
import os
import subprocess
import sys

fd = int(
    os.environ["FNOS_MUTATION_LOCK_FD"]
)

child = subprocess.run(
    [
        sys.executable,
        "-I",
        "-c",
        (
            "import os,sys;"
            "os.fstat(int(sys.argv[1]));"
            "print('GRANDCHILD_OK')"
        ),
        str(fd),
    ],
    pass_fds=(fd,),
    close_fds=True,
    capture_output=True,
    text=True,
    check=True,
)

print(child.stdout.strip())
"""

        with M["acquire_lock"](self.root) as fd:

            result = M["run_mutation"](
                self.root,
                fd,
                [
                    PYTHON,
                    "-I",
                    "-c",
                    code,
                ],
                capture_output=True,
            )

            self.assertEqual(
                result.returncode, 0
            )

            self.assertEqual(
                result.stdout.strip(),
                "GRANDCHILD_OK",
            )

    def test_service_environment_does_not_mutate_input(self):

        source = {
            LOCK_ENV: "5",
            "LD_PRELOAD": "invalid",
            "PATH": "/usr/bin:/bin",
        }

        original = dict(source)

        result = M["service_environment"](
            source
        )

        self.assertEqual(source, original)

        self.assertNotIn(LOCK_ENV, result)

        self.assertNotIn("LD_PRELOAD", result)


if __name__ == "__main__":

    unittest.main(verbosity=2)
