#!/usr/bin/env python3

import json
import os
import runpy
import socket
import tempfile
import unittest

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]

module = runpy.run_path(
    str(ROOT / "scripts/gateway-control.py")
)

ControlError = module["ControlError"]


class LifecycleTests(unittest.TestCase):

    def setUp(self):

        self.temp = tempfile.TemporaryDirectory(
            prefix="gwctl-"
        )

        self.addCleanup(
            self.temp.cleanup
        )

        self.root = Path(self.temp.name)

    def test_current_process_identity(self):

        record = module[
            "process_info"
        ](os.getpid())

        self.assertEqual(
            record["pid"],
            os.getpid(),
        )

        self.assertTrue(
            module["same_process"](record)
        )

    def test_pid_reuse_rejected(self):

        record = module[
            "process_info"
        ](os.getpid())

        record["start_time"] = "0"

        self.assertFalse(
            module["same_process"](record)
        )

    def test_wrong_executable_rejected(self):

        record = module[
            "process_info"
        ](os.getpid())

        record["executable"] = "/wrong/executable"

        self.assertFalse(
            module["same_process"](record)
        )

    def test_invalid_pid_rejected(self):

        with self.assertRaises(ControlError):

            module["process_info"](1)

    def test_atomic_state(self):

        path = self.root / "state.json"

        data = {"version": 1}

        module["atomic_json"](path, data)

        self.assertEqual(
            json.loads(path.read_text()),
            data,
        )

        self.assertEqual(
            path.stat().st_mode & 0o777,
            0o600,
        )

    def test_state_replacement(self):

        path = self.root / "state.json"

        module["atomic_json"](path, {"x": 1})
        module["atomic_json"](path, {"x": 2})

        self.assertEqual(
            json.loads(path.read_text()),
            {"x": 2},
        )

    def test_lifecycle_lock(self):

        path = self.root / "lifecycle.lock"

        with module["lifecycle_lock"](path):

            self.assertTrue(path.exists())

        with module["lifecycle_lock"](path):

            self.assertTrue(path.exists())

    def test_concurrent_lock_timeout(self):

        path = self.root / "lifecycle.lock"

        with module["lifecycle_lock"](path):

            with self.assertRaises(ControlError):

                with module["lifecycle_lock"](
                    path, timeout=0.1
                ):

                    self.fail("Unexpected lock acquisition")

    def test_lock_symlink_rejected(self):

        path = self.root / "lock"

        target = self.root / "original"

        target.write_text("keep")

        path.symlink_to(target)

        with self.assertRaises(OSError):

            with module["lifecycle_lock"](path):

                self.fail("Unexpected lock acquisition")

        self.assertEqual(
            target.read_text(), "keep"
        )

    def test_live_socket_preserved(self):

        path = self.root / "gateway.sock"

        with socket.socket(
            socket.AF_UNIX
        ) as server:

            server.bind(str(path))
            server.listen(4)

            with self.assertRaises(ControlError):

                module["clean_stale_socket"](path)

            self.assertTrue(path.exists())

    def test_stale_socket_cleanup(self):

        path = self.root / "gateway.sock"

        with socket.socket(
            socket.AF_UNIX
        ) as server:

            server.bind(str(path))

        module["clean_stale_socket"](path)

        self.assertFalse(path.exists())

    def test_regular_file_preserved(self):

        path = self.root / "gateway.sock"

        path.write_text("keep")

        with self.assertRaises(ControlError):

            module["clean_stale_socket"](path)

        self.assertEqual(
            path.read_text(), "keep"
        )

    def test_socket_symlink_preserved(self):

        path = self.root / "gateway.sock"

        path.symlink_to(
            self.root / "missing"
        )

        with self.assertRaises(ControlError):

            module["clean_stale_socket"](path)

        self.assertTrue(path.is_symlink())

    def test_missing_socket_cleanup(self):

        module["clean_stale_socket"](
            self.root / "missing.sock"
        )

    def test_plan_hash(self):

        first = {"argv": ["gateway", "--debug"]}

        second = {"argv": ["gateway"]}

        self.assertNotEqual(
            module["plan_hash"](first),
            module["plan_hash"](second),
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
