#!/usr/bin/env python3

import contextlib
import fcntl
import os
import runpy
import subprocess
import tempfile
import unittest

from pathlib import Path
from unittest.mock import Mock


MODULE = Path(__file__).resolve().parents[1]
ROOT = MODULE.parents[1]

BIN = (
    ROOT
    / "package/transmission-ee/app/bin"
)

SOURCE = runpy.run_path(
    str(BIN / "lifecycle-control.py")
)

AUTH = runpy.run_path(
    str(
        BIN
        / "config-authorized-transaction.py"
    )
)

Lifecycle = SOURCE["Lifecycle"]

ERROR = SOURCE["LifecycleError"]


class LifecycleTests(unittest.TestCase):

    def setUp(self):

        self.temp = tempfile.TemporaryDirectory()

        self.addCleanup(
            self.temp.cleanup
        )

        self.directory = Path(
            self.temp.name
        )

        self.app = self.directory / "app"
        self.root = self.directory / "var"

        self.app.mkdir()
        self.root.mkdir(mode=0o700)

        (self.app / "bin").mkdir()

        self.config = self.root / "config"

        self.config.mkdir(mode=0o700)

        self.settings = (
            self.config / "settings.json"
        )

        self.settings.write_text("{}\n")

        self.environment = {
            "PATH": "/usr/bin:/bin",
            "TRIM_APPDEST": str(self.app),
            "TRIM_PKGVAR": str(self.root),
        }

        self.events = []

        self.locked = False

        self.runner = Mock(
            side_effect=self.run_command
        )

        self.controller = Lifecycle(
            self.app,
            self.root,
            self.environment,
            self.lock,
            self.runner,
        )

    @contextlib.contextmanager
    def lock(self, root):

        self.assertEqual(root, self.root)

        self.assertFalse(
            self.locked,
            "Recursive lifecycle lock",
        )

        self.locked = True

        self.events.append("lock")

        try:

            yield

        finally:

            self.events.append("unlock")

            self.locked = False

    def run_command(self, args, **kwargs):

        self.assertTrue(
            kwargs["close_fds"]
        )

        if args[-1] != "status":

            self.assertTrue(
                self.locked
            )

        self.events.append(
            tuple(args)
        )

        if args[0] == "/usr/bin/tar":

            return subprocess.run(
                args,
                **kwargs,
            )

        return subprocess.CompletedProcess(
            args,
            0,
        )

    def execute(self, action):

        return self.controller.execute(
            action
        )

    def test_status_without_lock(self):

        self.assertEqual(
            self.execute("status"),
            0,
        )

        self.assertNotIn(
            "lock", self.events
        )

    def test_status_preserves_stopped_code(self):

        self.runner.side_effect = None

        self.runner.return_value = (
            subprocess.CompletedProcess([], 3)
        )

        self.assertEqual(
            self.execute("status"), 3
        )

    def test_start_under_lock(self):

        self.execute("start")

        self.assertEqual(
            self.events[0], "lock"
        )

        self.assertEqual(
            self.events[-1], "unlock"
        )

        self.assertEqual(
            self.events[1][-1], "start"
        )

    def test_stop_under_lock(self):

        self.execute("stop")

        self.assertEqual(
            self.events[1][-1], "stop"
        )

    def test_restart_under_lock(self):

        self.execute("restart")

        self.assertEqual(
            self.events[1][-1], "restart"
        )

    def test_legacy_configuration_under_lock(self):

        self.execute("configure-legacy")

        self.assertTrue(
            self.events[1][0].endswith(
                "/config-transaction"
            )
        )

    def test_install_sequence(self):

        self.execute("install")

        commands = self.events[1:-1]

        self.assertEqual(
            len(commands), 3
        )

        self.assertEqual(
            commands[0][-1],
            "validate-install",
        )

        self.assertTrue(
            commands[1][-2].endswith(
                "/manage-config.py"
            )
        )

        self.assertEqual(
            commands[1][-1],
            "install",
        )

        self.assertTrue(
            commands[2][-2].endswith(
                "/gateway-wizard.py"
            )
        )

    def test_failed_install_validation_stops(self):

        self.runner.side_effect = None

        self.runner.return_value = (
            subprocess.CompletedProcess([], 1)
        )

        with self.assertRaises(ERROR):

            self.execute("install")

        self.runner.assert_called_once()

        self.assertFalse(self.locked)

    def test_upgrade_stop_and_backup_same_lock(self):

        self.execute("upgrade-prepare")

        self.assertEqual(
            self.events[0], "lock"
        )

        self.assertEqual(
            self.events[1][-1], "stop"
        )

        self.assertEqual(
            self.events[2][0],
            "/usr/bin/tar",
        )

        self.assertEqual(
            self.events[-1], "unlock"
        )

        self.assertEqual(
            self.events.count("lock"),
            1,
        )

    def test_upgrade_backup_permissions(self):

        self.execute("upgrade-prepare")

        files = list(
            (self.root / "backups").glob(
                "*.tar.gz"
            )
        )

        self.assertEqual(
            len(files), 1
        )

        self.assertEqual(
            files[0].stat().st_mode & 0o777,
            0o600,
        )

    def test_upgrade_backup_contains_configuration(self):

        import tarfile

        self.execute("upgrade-prepare")

        archive = next(
            (self.root / "backups").glob(
                "*.tar.gz"
            )
        )

        with tarfile.open(archive) as stream:

            self.assertIn(
                "config/settings.json",
                stream.getnames(),
            )

    def test_upgrade_backups_do_not_overwrite(self):

        self.execute("upgrade-prepare")
        self.execute("upgrade-prepare")

        files = list(
            (self.root / "backups").glob(
                "*.tar.gz"
            )
        )

        self.assertEqual(
            len(files), 2
        )

    def test_stop_failure_prevents_backup(self):

        self.runner.side_effect = None

        self.runner.return_value = (
            subprocess.CompletedProcess([], 1)
        )

        with self.assertRaises(ERROR):

            self.execute("upgrade-prepare")

        self.assertFalse(
            (self.root / "backups").exists()
        )

        self.assertFalse(self.locked)

    def test_backup_failure_cleans_temporary_file(self):

        def runner(args, **kwargs):

            return subprocess.CompletedProcess(
                args,
                1 if args[0] == "/usr/bin/tar"
                else 0,
            )

        self.runner.side_effect = runner

        with self.assertRaises(ERROR):

            self.execute("upgrade-prepare")

        self.assertEqual(
            list(
                (self.root / "backups").iterdir()
            ),
            [],
        )

        self.assertFalse(self.locked)

    def test_symlink_backup_directory_rejected(self):

        outside = self.directory / "outside"

        outside.mkdir()

        (self.root / "backups").symlink_to(
            outside
        )

        with self.assertRaises(ERROR):

            self.execute("upgrade-prepare")

        self.assertEqual(
            list(outside.iterdir()),
            [],
        )

    def test_upgrade_finish_under_lock(self):

        self.execute("upgrade-finish")

        self.assertTrue(
            self.events[1][-1].endswith(
                "/backup-manager.py"
            )
        )

    def test_upgrade_finish_missing_settings(self):

        self.settings.unlink()

        with self.assertRaises(ERROR):

            self.execute("upgrade-finish")

        self.runner.assert_not_called()

    def test_unknown_operation_rejected(self):

        with self.assertRaises(ERROR):

            self.execute("unknown")

        self.runner.assert_not_called()

        self.assertFalse(self.locked)

    def test_service_failure_releases_lock(self):

        self.runner.side_effect = None

        self.runner.return_value = (
            subprocess.CompletedProcess([], 1)
        )

        with self.assertRaises(ERROR):

            self.execute("start")

        self.assertFalse(
            self.locked
        )

    def test_shared_lock_prevents_concurrent_operation(self):

        self.controller.lock_factory = (
            lambda root:
                AUTH["lifecycle_lock"](
                    root,
                    timeout=0,
                )
        )

        with AUTH["lifecycle_lock"](self.root):

            with self.assertRaises(
                AUTH["LifecycleLockTimeout"]
            ):

                self.execute("start")

        self.runner.assert_not_called()

    def test_shared_lock_symlink_rejected(self):

        outside = self.directory / "outside.lock"

        outside.touch(mode=0o600)

        (self.root / "lifecycle.lock").symlink_to(
            outside
        )

        self.controller.lock_factory = (
            AUTH["lifecycle_lock"]
        )

        with self.assertRaises(
            (OSError, ValueError)
        ):

            self.execute("start")

        self.runner.assert_not_called()

    def test_shared_lock_not_inherited(self):

        result = []

        def runner(args, **kwargs):

            # A separate subprocess must see
            # the lock as currently held.

            probe = subprocess.run(
                [
                    "/usr/bin/flock",
                    "-n",
                    str(
                        self.root
                        / "lifecycle.lock"
                    ),
                    "/usr/bin/true",
                ],
                close_fds=True,
                check=False,
            )

            result.append(
                probe.returncode
            )

            return subprocess.CompletedProcess(
                args, 0
            )

        self.controller.lock_factory = (
            AUTH["lifecycle_lock"]
        )

        self.runner.side_effect = runner

        self.execute("start")

        self.assertEqual(
            result, [1]
        )

        probe = subprocess.run(
            [
                "/usr/bin/flock",
                "-n",
                str(
                    self.root
                    / "lifecycle.lock"
                ),
                "/usr/bin/true",
            ],
            check=False,
        )

        self.assertEqual(
            probe.returncode, 0
        )

    def test_runtime_paths(self):

        app, root = SOURCE["runtime_paths"](
            self.environment,
            self.app / "bin",
        )

        self.assertEqual(app, self.app)
        self.assertEqual(root, self.root)

    def test_runtime_path_mismatch_rejected(self):

        with self.assertRaises(ERROR):

            SOURCE["runtime_paths"](
                self.environment,
                self.directory / "other",
            )

    def test_unsafe_data_directory_rejected(self):

        self.root.chmod(0o777)

        with self.assertRaises(ERROR):

            SOURCE["runtime_paths"](
                self.environment,
                self.app / "bin",
            )

    def test_environment_isolation(self):

        source = {
            **self.environment,
            "LD_LIBRARY_PATH": "/unsafe",
            "LD_PRELOAD": "/unsafe.so",
            "PYTHONPATH": "/unsafe",
            "BASH_ENV": "/unsafe.sh",
            "BASH_FUNC_test%%": "() { :; }",
            "wizard_rpc_port": "19091",
        }

        result = SOURCE["clean_environment"](
            source,
            self.app,
            self.root,
        )

        for key in (
            "LD_LIBRARY_PATH",
            "LD_PRELOAD",
            "PYTHONPATH",
            "BASH_ENV",
            "BASH_FUNC_test%%",
        ):

            self.assertNotIn(key, result)

        self.assertEqual(
            result["wizard_rpc_port"],
            "19091",
        )


    def test_child_exit_code_preserved(self):

        self.runner.side_effect = None

        self.runner.return_value = (
            subprocess.CompletedProcess([], 17)
        )

        with self.assertRaises(ERROR) as caught:

            self.execute("configure-legacy")

        self.assertEqual(
            caught.exception.exit_code,
            17,
        )

        self.assertFalse(self.locked)

    def test_child_signal_exit_code_preserved(self):

        self.runner.side_effect = None

        self.runner.return_value = (
            subprocess.CompletedProcess([], -15)
        )

        with self.assertRaises(ERROR) as caught:

            self.execute("start")

        self.assertEqual(
            caught.exception.exit_code,
            143,
        )

        self.assertFalse(self.locked)

    def test_validation_error_exit_code(self):

        with self.assertRaises(ERROR) as caught:

            self.execute("invalid-operation")

        self.assertEqual(
            caught.exception.exit_code,
            1,
        )

        self.runner.assert_not_called()



if __name__ == "__main__":

    unittest.main(verbosity=2)
