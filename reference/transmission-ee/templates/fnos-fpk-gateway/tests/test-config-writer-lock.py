#!/usr/bin/env python3

import os
import runpy
import subprocess
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch


REPO = Path(__file__).resolve().parents[3]

BIN = REPO / "package/transmission-ee/app/bin"

WRITER = runpy.run_path(
    str(BIN / "config-writer-lock.py")
)

MUTATION = WRITER["MUTATION"]

LOCK = WRITER["writer_lock"]

ERROR = WRITER["WriterLockError"]

LOCK_ENV = "FNOS_MUTATION_LOCK_FD"


class WriterLockTests(unittest.TestCase):

    def setUp(self):

        self.temp = tempfile.TemporaryDirectory()

        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name)

        self.environment = patch.dict(
            os.environ,
            {
                "TRIM_PKGVAR": str(self.root),
                "PATH": "/usr/bin:/bin",
            },
            clear=True,
        )

        self.environment.start()

        self.addCleanup(self.environment.stop)

    def assert_available(self):

        with MUTATION["acquire_lock"](
            self.root,
            timeout=0,
        ):

            pass

    def test_independent_writer_lock(self):

        for operation in (
            "install",
            "apply",
            "backup",
            "rotate",
        ):

            with self.subTest(operation=operation):

                with LOCK(
                    self.root,
                    operation,
                    timeout=0,
                ) as descriptor:

                    os.fstat(descriptor)

                    with self.assertRaises(
                        MUTATION["MutationLockTimeout"]
                    ):

                        with MUTATION["acquire_lock"](
                            self.root,
                            timeout=0,
                        ):

                            self.fail("Writer lock was lost")

                self.assert_available()

    def test_busy_lock_rejected(self):

        with MUTATION["acquire_lock"](
            self.root,
            timeout=0,
        ):

            with self.assertRaises(
                MUTATION["MutationLockTimeout"]
            ):

                with LOCK(
                    self.root,
                    "backup",
                    timeout=0,
                ):

                    self.fail("Busy lock accepted")

    def test_inherited_lock_reused(self):

        with MUTATION["acquire_lock"](
            self.root,
            timeout=0,
        ) as descriptor:

            with patch.dict(
                os.environ,
                {LOCK_ENV: str(descriptor)},
            ):

                with LOCK(
                    self.root,
                    "apply",
                    timeout=0,
                ) as inherited:

                    self.assertEqual(
                        descriptor,
                        inherited,
                    )

                os.fstat(descriptor)

                with self.assertRaises(
                    MUTATION["MutationLockTimeout"]
                ):

                    with MUTATION["acquire_lock"](
                        self.root,
                        timeout=0,
                    ):

                        self.fail("Caller lock was released")

        self.assert_available()

    def test_pending_record_blocks_independent_writer(self):

        record = (
            self.root
            / ".config-transaction-legacy"
        )

        record.mkdir(mode=0o700)

        for operation in (
            "install",
            "apply",
            "backup",
            "rotate",
        ):

            with self.assertRaises(ERROR):

                with LOCK(
                    self.root,
                    operation,
                    timeout=0,
                ):

                    self.fail("Pending record accepted")

        self.assertTrue(record.exists())

        self.assert_available()

    def test_internal_transaction_allows_pending_record(self):

        record = (
            self.root
            / ".config-transaction-legacy"
        )

        record.mkdir(mode=0o700)

        with MUTATION["acquire_lock"](
            self.root,
            timeout=0,
        ) as descriptor:

            with patch.dict(
                os.environ,
                {LOCK_ENV: str(descriptor)},
            ):

                with LOCK(
                    self.root,
                    "apply",
                    timeout=0,
                ) as inherited:

                    self.assertEqual(
                        inherited,
                        descriptor,
                    )

        self.assertTrue(record.exists())

    def test_invalid_descriptor_rejected(self):

        with patch.dict(
            os.environ,
            {LOCK_ENV: "999999"},
        ):

            with self.assertRaises(Exception):

                with LOCK(
                    self.root,
                    "backup",
                    timeout=0,
                ):

                    self.fail("Invalid descriptor accepted")

        self.assert_available()

    def test_pid_record_blocks_independent_apply(self):

        record = self.root / "app.pid"

        record.write_text("999999\n")

        with self.assertRaises(ERROR):

            with LOCK(
                self.root,
                "apply",
                timeout=0,
            ):

                self.fail("PID record accepted")

        self.assertTrue(record.exists())

        self.assert_available()

    def test_exception_releases_owned_lock(self):

        with self.assertRaisesRegex(
            RuntimeError,
            "Injected failure",
        ):

            with LOCK(
                self.root,
                "backup",
                timeout=0,
            ):

                raise RuntimeError(
                    "Injected failure"
                )

        self.assert_available()

    def test_real_backup_manager_rotation(self):

        directory = self.root / "backups"

        directory.mkdir(mode=0o700)

        for index in range(12):

            path = (
                directory
                / f"settings-{index:02d}.json"
            )

            path.write_text("{}\n")
            path.chmod(0o600)

        result = subprocess.run(
            [
                "/usr/bin/python3",
                "-I",
                str(BIN / "backup-manager.py"),
            ],
            env=dict(os.environ),
            capture_output=True,
            timeout=15,
        )

        self.assertEqual(
            result.returncode,
            0,
            result.stderr,
        )

        self.assertEqual(
            len(list(directory.glob("settings-*.json"))),
            10,
        )

        self.assert_available()

    def test_real_backup_manager_rejects_pending_record(self):

        directory = self.root / "backups"

        directory.mkdir(mode=0o700)

        for index in range(12):

            path = (
                directory
                / f"settings-{index:02d}.json"
            )

            path.write_text("{}\n")

        before = sorted(
            path.name
            for path in directory.iterdir()
        )

        record = (
            self.root
            / ".config-transaction-legacy"
        )

        record.mkdir(mode=0o700)

        result = subprocess.run(
            [
                "/usr/bin/python3",
                "-I",
                str(BIN / "backup-manager.py"),
            ],
            env=dict(os.environ),
            capture_output=True,
            timeout=15,
        )

        self.assertNotEqual(
            result.returncode,
            0,
        )

        self.assertEqual(
            sorted(
                path.name
                for path in directory.iterdir()
            ),
            before,
        )

        self.assert_available()


if __name__ == "__main__":

    unittest.main()
