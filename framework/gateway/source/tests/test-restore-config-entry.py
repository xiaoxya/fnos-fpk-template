#!/usr/bin/env python3

import json
import os
import runpy
import shutil
import subprocess
import tempfile
import unittest

from pathlib import Path


REPO = Path(__file__).resolve().parents[3]
BIN = REPO / "package/transmission-ee/app/bin"

MUTATION = runpy.run_path(
    str(BIN / "mutation-process.py")
)


class RestoreEntryTests(unittest.TestCase):

    def setUp(self):

        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        base = Path(self.temp.name)

        self.root = base / "var"
        self.app = base / "app"
        self.bin = self.app / "bin"

        self.root.mkdir(mode=0o700)
        self.bin.mkdir(
            parents=True,
            mode=0o700,
        )

        self.config = self.root / "config"
        self.backups = self.root / "backups"

        self.config.mkdir(mode=0o700)
        self.backups.mkdir(mode=0o700)

        for path in BIN.glob("*.py"):
            shutil.copy2(path, self.bin / path.name)

        shutil.copy2(
            BIN / "restore-config",
            self.bin / "restore-config",
        )

        self.settings = (
            self.config / "settings.json"
        )

        self.source = (
            self.backups / "settings-20261207-010101.json"
        )

        self.original = b'{"rpc-port":19091}\n'
        self.replacement = b'{"rpc-port":29091}\n'

        self.settings.write_bytes(self.original)
        self.source.write_bytes(self.replacement)

        self.settings.chmod(0o600)
        self.source.chmod(0o600)

        self.environment = {
            "TRIM_APPDEST": str(self.app),
            "TRIM_PKGVAR": str(self.root),
            "PATH": "/usr/bin:/bin",
        }

        self.status_code(3)

        # Backup probe checks actual inherited FD.
        # It also simulates rotation of the chosen file.

        probe = '''
import os
import runpy
from pathlib import Path

root = Path(os.environ["TRIM_PKGVAR"])

mutation = runpy.run_path(
    str(Path(__file__).parent / "mutation-process.py")
)

assert mutation["inherited_descriptor"](root) is not None

source = root / "config/settings.json"
target = root / "backups/settings-20261207-020202.json"

target.write_bytes(source.read_bytes())
target.chmod(0o600)

(root / "backups/settings-20261207-010101.json").unlink()
'''

        (self.bin / "manage-config.py").write_text(probe)

        module = runpy.run_path(
            str(self.bin / "restore-config-entry.py")
        )

        self.restore = module["restore"]

        self.Error = module["RestoreError"]

    def status_code(self, code):

        path = self.bin / "service-control"

        path.write_text(
            f"#!/bin/bash\nexit {code}\n"
        )

        path.chmod(0o755)

    def invoke(self, *args):

        return subprocess.run(
            [
                "/bin/bash",
                str(self.bin / "restore-config"),
                *args,
            ],
            env=self.environment,
            capture_output=True,
            timeout=15,
        )

    def assert_unchanged(self):

        self.assertEqual(
            self.settings.read_bytes(),
            self.original,
        )

    def assert_lock_available(self):

        with MUTATION["acquire_lock"](
            self.root,
            timeout=0,
        ):
            pass

    def test_restore_survives_backup_rotation(self):

        result = self.invoke(self.source.name)

        self.assertEqual(
            result.returncode,
            0,
            result.stderr,
        )

        self.assertEqual(
            self.settings.read_bytes(),
            self.replacement,
        )

        self.assertFalse(self.source.exists())

        self.assertEqual(
            self.settings.stat().st_mode & 0o777,
            0o600,
        )

        self.assert_lock_available()

    def test_running_core_rejected(self):

        self.status_code(0)

        self.assertNotEqual(
            self.invoke(self.source.name).returncode,
            0,
        )

        self.assert_unchanged()
        self.assert_lock_available()

    def test_unknown_status_rejected(self):

        self.status_code(1)

        self.assertNotEqual(
            self.invoke(self.source.name).returncode,
            0,
        )

        self.assert_unchanged()

    def test_pending_transaction_rejected(self):

        record = (
            self.root / ".config-transaction-legacy"
        )

        record.mkdir(mode=0o700)

        self.assertNotEqual(
            self.invoke(self.source.name).returncode,
            0,
        )

        self.assertTrue(record.exists())
        self.assert_unchanged()

    def test_stale_pid_rejected(self):

        (self.root / "app.pid").write_text("999999\n")

        self.assertNotEqual(
            self.invoke(self.source.name).returncode,
            0,
        )

        self.assert_unchanged()

    def test_symlink_backup_rejected(self):

        self.source.unlink()
        self.source.symlink_to(self.settings)

        self.assertNotEqual(
            self.invoke(self.source.name).returncode,
            0,
        )

        self.assert_unchanged()

    def test_invalid_json_rejected(self):

        self.source.write_bytes(b"invalid-json")

        self.assertNotEqual(
            self.invoke(self.source.name).returncode,
            0,
        )

        self.assert_unchanged()

    def test_backup_failure_preserves_settings(self):

        (self.bin / "manage-config.py").write_text(
            "raise SystemExit(17)\n"
        )

        self.assertNotEqual(
            self.invoke(self.source.name).returncode,
            0,
        )

        self.assert_unchanged()
        self.assert_lock_available()

    def test_list_remains_read_only(self):

        result = self.invoke("list")

        self.assertEqual(
            result.returncode,
            0,
            result.stderr,
        )

        self.assertIn(
            self.source.name.encode(),
            result.stdout,
        )

        self.assert_unchanged()

    def test_ambient_descriptor_rejected(self):

        environment = dict(self.environment)

        environment[
            "FNOS_MUTATION_LOCK_FD"
        ] = "99999"

        with self.assertRaises(self.Error):

            self.restore(
                self.source.name,
                environment,
            )

        self.assert_unchanged()


if __name__ == "__main__":
    unittest.main()
