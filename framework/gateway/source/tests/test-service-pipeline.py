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

SOURCE = BIN / "service-pipeline.py"

P = runpy.run_path(str(SOURCE))

M = P["MUTATION"]

ERROR = P["PipelineError"]

PYTHON = str(Path(sys.executable).resolve())


LOGGER = r"""
import json
import os
import pathlib
import sys

root = pathlib.Path(sys.argv[1])

targets = []

for name in os.listdir("/proc/self/fd"):
    try:
        targets.append(
            os.readlink("/proc/self/fd/" + name)
        )
    except OSError:
        pass

state = {
    "pid": os.getpid(),
    "session": os.getsid(0),
    "lock_env": os.environ.get(
        "FNOS_MUTATION_LOCK_FD"
    ),
    "fds": targets,
}

(root / "collector-state.json").write_text(
    json.dumps(state)
)

with (root / "service.log").open("ab") as log:
    while True:
        data = os.read(0, 65536)
        if not data:
            break
        log.write(data)
        log.flush()

(root / "collector-eof").touch()
"""


SERVICE = r"""
import json
import os
import pathlib
import sys
import time

root = pathlib.Path(sys.argv[1])

targets = []

for name in os.listdir("/proc/self/fd"):
    try:
        targets.append(
            os.readlink("/proc/self/fd/" + name)
        )
    except OSError:
        pass

state = {
    "pid": os.getpid(),
    "session": os.getsid(0),
    "lock_env": os.environ.get(
        "FNOS_MUTATION_LOCK_FD"
    ),
    "fds": targets,
}

(root / "service-state.json").write_text(
    json.dumps(state)
)

os.write(1, b"SERVICE_STDOUT\n")
os.write(2, b"SERVICE_STDERR\n")

deadline = time.monotonic() + 15

while not (root / "stop-service").exists():
    if time.monotonic() >= deadline:
        break
    time.sleep(0.02)
"""


class PipelineTests(unittest.TestCase):

    def setUp(self):

        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name)
        self.processes = []

        self.addCleanup(self.cleanup_processes)

    def cleanup_processes(self):

        (self.root / "stop-service").touch()

        for child in self.processes:
            try:
                child.wait(timeout=3)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait(timeout=3)

    def wait_for(self, predicate, timeout=10):

        deadline = time.monotonic() + timeout

        while time.monotonic() < deadline:
            if predicate():
                return
            time.sleep(0.02)

        self.fail("Timed out waiting for pipeline")

    def read_json(self, name):

        path = self.root / name

        self.wait_for(path.exists)

        def complete():
            try:
                json.loads(path.read_text())
                return True
            except (OSError, ValueError):
                return False

        self.wait_for(complete)

        return json.loads(path.read_text())

    def lock_available(self):

        try:

            with M["acquire_lock"](
                self.root,
                timeout=0,
            ):
                return True

        except M["MutationLockTimeout"]:

            return False

    def start(self, fd, pid_file="app.pid",
              service=None, logger=None):

        result = P["start_pipeline"](
            self.root,
            fd,
            pid_file,
            service or [
                PYTHON, "-I", "-c",
                SERVICE, str(self.root),
            ],
            logger or [
                PYTHON, "-I", "-c",
                LOGGER, str(self.root),
            ],
        )

        self.processes.extend([
            result["service"],
            result["collector"],
        ])

        return result

    def test_stdout_and_stderr_collection(self):

        with M["acquire_lock"](self.root) as fd:

            self.start(fd)

            log = self.root / "service.log"

            self.wait_for(
                lambda: log.exists()
                and b"SERVICE_STDERR\n"
                in log.read_bytes()
            )

            data = log.read_bytes()

            self.assertIn(
                b"SERVICE_STDOUT\n", data
            )

            self.assertIn(
                b"SERVICE_STDERR\n", data
            )

    def test_service_pid_matches_published_pid(self):

        with M["acquire_lock"](self.root) as fd:

            result = self.start(fd)

            state = self.read_json(
                "service-state.json"
            )

            self.assertEqual(
                state["pid"],
                result["service"].pid,
            )

            self.assertEqual(
                int(result["pid_file"].read_text()),
                state["pid"],
            )

    def test_service_does_not_inherit_lock(self):

        with M["acquire_lock"](self.root) as fd:

            self.start(fd)

            state = self.read_json(
                "service-state.json"
            )

            self.assertIsNone(state["lock_env"])

            self.assertNotIn(
                str(self.root / "lifecycle.lock"),
                state["fds"],
            )

    def test_collector_does_not_inherit_lock(self):

        with M["acquire_lock"](self.root) as fd:

            self.start(fd)

            state = self.read_json(
                "collector-state.json"
            )

            self.assertIsNone(state["lock_env"])

            self.assertNotIn(
                str(self.root / "lifecycle.lock"),
                state["fds"],
            )

    def test_independent_sessions(self):

        with M["acquire_lock"](self.root) as fd:

            self.start(fd)

            for name in (
                "service-state.json",
                "collector-state.json",
            ):

                state = self.read_json(name)

                self.assertEqual(
                    state["pid"],
                    state["session"],
                )

    def test_running_pipeline_releases_lock(self):

        with M["acquire_lock"](self.root) as fd:

            result = self.start(fd)

            self.read_json("service-state.json")
            self.read_json("collector-state.json")

        self.assertTrue(self.lock_available())

        self.assertIsNone(
            result["service"].poll()
        )

        self.assertIsNone(
            result["collector"].poll()
        )

    def test_collector_exits_after_service_exit(self):

        with M["acquire_lock"](self.root) as fd:

            result = self.start(fd)

            self.read_json("service-state.json")

        (self.root / "stop-service").touch()

        self.assertEqual(
            result["service"].wait(timeout=5),
            0,
        )

        self.assertEqual(
            result["collector"].wait(timeout=5),
            0,
        )

        self.assertTrue(
            (self.root / "collector-eof").exists()
        )

    def test_no_named_fifo_created(self):

        import stat

        with M["acquire_lock"](self.root) as fd:

            self.start(fd)

            self.read_json("service-state.json")

            for item in self.root.iterdir():

                self.assertFalse(
                    stat.S_ISFIFO(item.lstat().st_mode)
                )

    def test_gateway_pid_file_supported(self):

        with M["acquire_lock"](self.root) as fd:

            result = self.start(
                fd,
                pid_file="gateway.pid",
            )

            state = self.read_json(
                "service-state.json"
            )

            self.assertEqual(
                int(result["pid_file"].read_text()),
                state["pid"],
            )

    def test_existing_pid_record_rejected(self):

        target = self.root / "app.pid"

        target.write_text("12345\n")

        with M["acquire_lock"](self.root) as fd:

            with self.assertRaises(ERROR):
                self.start(fd)

        self.assertEqual(
            target.read_text(),
            "12345\n",
        )

    def test_invalid_pid_filename_rejected(self):

        with M["acquire_lock"](self.root) as fd:

            with self.assertRaises(ERROR):
                self.start(
                    fd,
                    pid_file="../invalid.pid",
                )

    def test_missing_service_exits_without_fifo_hang(self):

        with M["acquire_lock"](self.root) as fd:

            result = self.start(
                fd,
                service=[
                    str(self.root / "missing-service"),
                ],
            )

            self.assertNotEqual(
                result["service"].wait(timeout=5),
                0,
            )

            self.assertEqual(
                result["collector"].wait(timeout=5),
                0,
            )

        self.assertTrue(self.lock_available())

        self.assertFalse(
            result["pid_file"].exists()
        )

    def test_logger_launch_failure_does_not_start_service(self):

        with M["acquire_lock"](self.root) as fd:

            with self.assertRaises(FileNotFoundError):

                self.start(
                    fd,
                    logger=[
                        str(self.root / "missing-logger"),
                    ],
                )

        self.assertFalse(
            (self.root / "app.pid").exists()
        )

        self.assertTrue(self.lock_available())

    def test_service_spawn_failure_cleans_collector(self):

        real_popen = subprocess.Popen

        children = []

        def injected(*args, **kwargs):

            if children:
                raise OSError("Injected spawn failure")

            child = real_popen(*args, **kwargs)
            children.append(child)

            return child

        with M["acquire_lock"](self.root) as fd:

            with patch(
                "subprocess.Popen",
                side_effect=injected,
            ):

                with self.assertRaises(OSError):
                    self.start(fd)

        self.assertEqual(len(children), 1)

        self.assertIsNotNone(
            children[0].poll()
        )

        self.assertFalse(
            (self.root / "app.pid").exists()
        )

    def test_repeated_failure_does_not_leak_descriptors(self):

        before = len(
            os.listdir("/proc/self/fd")
        )

        with M["acquire_lock"](self.root) as fd:

            for _ in range(10):

                with self.assertRaises(FileNotFoundError):

                    self.start(
                        fd,
                        logger=[
                            str(self.root / "missing"),
                        ],
                    )

        after = len(
            os.listdir("/proc/self/fd")
        )

        self.assertEqual(before, after)

    def test_sigkill_pipeline_parent(self):

        code = r"""
import pathlib
import runpy
import sys
import time

p = runpy.run_path(sys.argv[1])

root = pathlib.Path(sys.argv[2])

m = p["MUTATION"]

with m["acquire_lock"](root) as fd:

    p["start_pipeline"](
        root,
        fd,
        "app.pid",
        [
            sys.executable,
            "-I", "-c",
            sys.argv[3],
            str(root),
        ],
        [
            sys.executable,
            "-I", "-c",
            sys.argv[4],
            str(root),
        ],
    )

    (root / "parent-ready").touch()

    time.sleep(30)
"""

        parent = subprocess.Popen(
            [
                PYTHON,
                "-I",
                "-c",
                code,
                str(SOURCE),
                str(self.root),
                SERVICE,
                LOGGER,
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
        )

        try:

            self.wait_for(
                (self.root / "parent-ready").exists
            )

            service = self.read_json(
                "service-state.json"
            )

            self.read_json(
                "collector-state.json"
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

            self.wait_for(
                self.lock_available
            )

            self.assertEqual(
                int(
                    (self.root / "app.pid").read_text()
                ),
                service["pid"],
            )

            os.kill(service["pid"], 0)

            (self.root / "stop-service").touch()

            self.wait_for(
                (self.root / "collector-eof").exists
            )

        finally:

            (self.root / "stop-service").touch()

            if parent.poll() is None:
                parent.kill()
                parent.wait(timeout=5)


if __name__ == "__main__":

    unittest.main(verbosity=2)
