#!/usr/bin/env python3

import os
import runpy
import tempfile
import unittest

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]

IDENTITY = runpy.run_path(
    str(ROOT / "framework/security/app-identity.py")
)

MUTATION = runpy.run_path(
    str(ROOT / "framework/security/mutation-process.py")
)


class FrameworkTests(unittest.TestCase):

    def test_application_id(self):

        for value in (
            "qbittorrent-ee",
            "aria2-ee",
            "syncthing-ee",
        ):
            self.assertEqual(
                IDENTITY["validate_app_id"](value),
                value,
            )

    def test_invalid_application_id(self):

        for value in (
            "",
            "../other-app",
            "/etc",
            "Example App",
            "app;command",
        ):
            with self.assertRaises(ValueError):
                IDENTITY["validate_app_id"](value)

    def test_private_root_allowed(self):

        with tempfile.TemporaryDirectory() as directory:

            root = Path(directory)

            root.chmod(0o700)

            self.assertEqual(
                MUTATION["validate_root"](root),
                root,
            )

    def test_unsafe_root_rejected(self):

        with tempfile.TemporaryDirectory() as directory:

            root = Path(directory)

            for mode in (0o770, 0o775, 0o777):

                root.chmod(mode)

                with self.assertRaises(Exception):
                    MUTATION["validate_root"](root)

            root.chmod(0o700)

    def test_real_lock(self):

        with tempfile.TemporaryDirectory() as directory:

            root = Path(directory)

            with MUTATION["acquire_lock"](
                root,
                timeout=0,
            ) as descriptor:

                self.assertGreaterEqual(descriptor, 3)

                self.assertEqual(
                    os.fstat(descriptor).st_mode & 0o777,
                    0o600,
                )


if __name__ == "__main__":
    unittest.main(verbosity=2)
