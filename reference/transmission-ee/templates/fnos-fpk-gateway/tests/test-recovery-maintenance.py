#!/usr/bin/env python3

import json
import os
import runpy
import shutil
import subprocess
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch


REPO = Path(__file__).resolve().parents[3]

BIN = REPO / "package/transmission-ee/app/bin"


class MaintenanceTests(unittest.TestCase):

    def setUp(self):

        self.temp = tempfile.TemporaryDirectory(
            prefix="rc71-maintenance-"
        )

        self.addCleanup(self.temp.cleanup)

        workspace = Path(self.temp.name)

        self.root = workspace / "var"

        self.app = workspace / "app"

        self.bin = self.app / "bin"

        self.root.mkdir(mode=0o700)

        self.bin.mkdir(
            parents=True,
            mode=0o700,
        )

        for source in BIN.glob("*.py"):

            shutil.copy2(
                source,
                self.bin / source.name,
            )

        self.environment = {
            "TRIM_APPDEST": str(self.app),
            "TRIM_PKGVAR": str(self.root),
            "PATH": "/usr/bin:/bin",
            "LC_ALL": "C",
        }

        environment = patch.dict(
            os.environ,
            self.environment,
            clear=True,
        )

        environment.start()

        self.addCleanup(environment.stop)

        self.module = runpy.run_path(
            str(
                self.bin
                / "recovery-maintenance.py"
            )
        )

        self.mutation = self.module["MUTATION"]
        self.recovery = self.module["RECOVERY"]

        self.cleanup = self.module["cleanup_terminal"]

        self.Error = self.module["MaintenanceError"]

        config = self.root / "config"

        config.mkdir(mode=0o700)

        self.settings = config / "settings.json"

        self.gateway = config / "gateway.json"

        self.settings.write_bytes(
            b'{"rpc-port":19091}\n'
        )

        self.gateway.write_bytes(
            b'{"debug":true}\n'
        )

        self.settings.chmod(0o600)
        self.gateway.chmod(0o600)

    def inventory(self):

        result = {}

        for path in sorted(self.root.rglob("*")):

            if path.name == "lifecycle.lock":
                continue

            name = str(
                path.relative_to(self.root)
            )

            mode = path.lstat().st_mode

            if path.is_symlink():

                result[name] = (
                    mode,
                    os.readlink(path),
                )

            elif path.is_file():

                result[name] = (
                    mode,
                    path.read_bytes(),
                )

            else:

                result[name] = (mode, None)

        return result

    def live(self):

        return (
            self.settings.read_bytes(),
            self.gateway.read_bytes(),
        )

    def make_record(self, phase):

        directory = (
            self.root
            / ".config-transaction-maintenance"
        )

        directory.mkdir(mode=0o700)

        journal = self.recovery[
            "JOURNAL"
        ]["Journal"].create(
            directory,
            "gateway-only",
            True,
            True,
            ["gateway.json"],
        )

        if phase == "prepared":

            return journal

        snapshot = directory / "gateway.json"

        snapshot.write_bytes(
            b'{"debug":false}\n'
        )

        snapshot.chmod(0o600)

        journal.record_snapshot("gateway.json")

        journal.transition("stopping")
        journal.transition("writing")

        if phase == "writing":

            return journal

        if phase == "rolled_back":

            journal.transition("rolling_back")

            self.gateway.write_bytes(
                snapshot.read_bytes()
            )

            journal.transition("rolled_back")

            return journal

        journal.transition("starting")
        journal.transition("verifying")
        journal.transition("committed")

        return journal

    def invoke(self, *arguments):

        return subprocess.run(
            [
                "/usr/bin/python3",
                "-I",
                str(
                    self.bin
                    / "recovery-maintenance.py"
                ),
                *arguments,
            ],
            env=self.environment,
            capture_output=True,
            timeout=15,
        )

    def assert_clean(self):

        self.assertEqual(
            self.recovery["recovery_plan"](
                self.root
            )["status"],
            "clean",
        )

    def test_inspect_is_read_only(self):

        self.make_record("committed")

        before = self.inventory()

        result = self.invoke("inspect")

        self.assertEqual(
            result.returncode,
            0,
            result.stderr,
        )

        self.assertEqual(
            json.loads(result.stdout)["status"],
            "cleanup-required",
        )

        self.assertEqual(
            self.inventory(),
            before,
        )

        self.assertFalse(
            (self.root / "lifecycle.lock").exists()
        )

    def test_confirmation_required(self):

        self.make_record("committed")

        before = self.inventory()

        result = self.invoke("cleanup-terminal")

        self.assertNotEqual(
            result.returncode,
            0,
        )

        self.assertEqual(
            self.inventory(),
            before,
        )

    def test_committed_cleanup_preserves_live_config(self):

        journal = self.make_record("committed")

        before = self.live()

        result = self.invoke(
            "cleanup-terminal",
            "--offline-confirmed",
        )

        self.assertEqual(
            result.returncode,
            0,
            result.stderr,
        )

        self.assertEqual(
            json.loads(result.stdout)["cleaned"],
            [journal.directory.name],
        )

        self.assertEqual(self.live(), before)

        self.assert_clean()

        repeated = self.cleanup(
            self.root,
            offline_confirmed=True,
            timeout=0,
        )

        self.assertEqual(
            repeated["cleaned"],
            [],
        )

    def test_rolled_back_cleanup_preserves_live_config(self):

        self.make_record("rolled_back")

        before = self.live()

        self.cleanup(
            self.root,
            offline_confirmed=True,
            timeout=0,
        )

        self.assertEqual(self.live(), before)

        self.assert_clean()

    def test_detached_cleanup(self):

        journal = self.make_record("committed")

        target = (
            self.root
            / ".config-cleanup-maintenance"
        )

        with self.mutation["acquire_lock"](
            self.root,
            timeout=0,
        ):

            journal.directory.rename(target)

            self.recovery[
                "JOURNAL"
            ]["fsync_directory"](self.root)

        before = self.live()

        result = self.cleanup(
            self.root,
            offline_confirmed=True,
            timeout=0,
        )

        self.assertEqual(
            result["cleaned"],
            [target.name],
        )

        self.assertEqual(self.live(), before)

        self.assert_clean()

    def test_nonterminal_record_rejected(self):

        self.make_record("writing")

        before = self.inventory()

        with self.assertRaises(self.Error):

            self.cleanup(
                self.root,
                offline_confirmed=True,
                timeout=0,
            )

        self.assertEqual(
            self.inventory(),
            before,
        )

    def test_corrupt_record_rejected(self):

        journal = self.make_record("writing")

        (
            journal.directory
            / "gateway.json"
        ).write_bytes(b"corrupt")

        before = self.inventory()

        with self.assertRaises(self.Error):

            self.cleanup(
                self.root,
                offline_confirmed=True,
                timeout=0,
            )

        self.assertEqual(
            self.inventory(),
            before,
        )

    def test_busy_lock_rejected(self):

        self.make_record("committed")

        before = self.inventory()

        with self.mutation["acquire_lock"](
            self.root,
            timeout=0,
        ):

            with self.assertRaises(
                self.mutation["MutationLockTimeout"]
            ):

                self.cleanup(
                    self.root,
                    offline_confirmed=True,
                    timeout=0,
                )

        self.assertEqual(
            self.inventory(),
            before,
        )

    def test_runtime_record_rejected(self):

        self.make_record("committed")

        for name in ("app.pid", "gateway.pid"):

            path = self.root / name

            path.write_text("999999\n")

            before = self.inventory()

            with self.assertRaises(self.Error):

                self.cleanup(
                    self.root,
                    offline_confirmed=True,
                    timeout=0,
                )

            self.assertEqual(
                self.inventory(),
                before,
            )

            path.unlink()

    def test_inherited_lock_rejected(self):

        self.make_record("committed")

        before = self.inventory()

        with self.mutation["acquire_lock"](
            self.root,
            timeout=0,
        ) as descriptor:

            with patch.dict(
                os.environ,
                {
                    "FNOS_MUTATION_LOCK_FD":
                        str(descriptor)
                },
            ):

                with self.assertRaises(self.Error):

                    self.cleanup(
                        self.root,
                        offline_confirmed=True,
                        timeout=0,
                    )

        self.assertEqual(
            self.inventory(),
            before,
        )


if __name__ == "__main__":

    unittest.main()
