#!/usr/bin/env python3

import contextlib
import json
import runpy
import tempfile
import unittest

from pathlib import Path
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[3]

BIN = ROOT / "package/transmission-ee/app/bin"

SOURCE = runpy.run_path(
    str(BIN / "recovery-executor.py")
)

RECOVERY = SOURCE["RECOVERY"]

Journal = SOURCE["Journal"]

Executor = SOURCE["RecoveryExecutor"]

ERROR = SOURCE["RecoveryExecutionError"]

TX = runpy.run_path(
    str(BIN / "config-transaction.py")
)

AUTH = runpy.run_path(
    str(BIN / "config-authorized-transaction.py")
)


class RecoveryExecutorTests(unittest.TestCase):

    def setUp(self):

        self.temp = tempfile.TemporaryDirectory()

        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name)

        self.config = self.root / "config"

        self.config.mkdir(mode=0o700)

        self.settings = (
            self.config / "settings.json"
        )

        self.gateway = (
            self.config / "gateway.json"
        )

        self.original_core = (
            b'{"rpc-port":19091}\n'
        )

        self.original_gateway = (
            b'{"debug":false}\n'
        )

        self.write(
            self.settings,
            self.original_core,
        )

        self.write(
            self.gateway,
            self.original_gateway,
        )

        self.events = []

        self.states = {
            "core": True,
            "gateway": True,
        }

        self.tx = TX["Transaction"](
            self.root,
            BIN,
        )

        self.tx.run = Mock(
            side_effect=self.command
        )

        self.tx.core_running = Mock(
            side_effect=lambda: self.states["core"]
        )

        self.tx.gateway_running = Mock(
            side_effect=lambda: self.states["gateway"]
        )

        self.factory = Mock(
            return_value=self.tx
        )

        self.executor = Executor(
            self.root,
            self.factory,
        )

    def write(self, path, data):

        path.write_bytes(data)
        path.chmod(0o600)

    def command(self, args, **kwargs):

        action = args[-1]

        if Path(args[0]) == self.tx.core:

            service = "core"

            running = action == "core-start"

        else:

            service = "gateway"

            running = action == "start"

        self.events.append(
            (service, action)
        )

        self.states[service] = running

    def create(
        self,
        kind="gateway-only",
        phase="writing",
        core=True,
        gateway=True,
        missing_gateway=False,
        core_only=False,
    ):

        directory = (
            self.root / ".config-transaction-test"
        )

        directory.mkdir(mode=0o700)

        expected = (
            ["settings.json"]
            if core_only
            else (
                ["settings.json", "gateway.json"]
                if kind == "full"
                else ["gateway.json"]
            )
        )

        journal = Journal.create(
            directory,
            kind,
            core,
            gateway,
            expected,
        )

        if phase == "prepared":

            return journal

        if not core_only:

            if missing_gateway:

                journal.record_snapshot(
                    "gateway.json",
                    exists=False,
                )

            else:

                self.write(
                    directory / "gateway.json",
                    self.original_gateway,
                )

                journal.record_snapshot(
                    "gateway.json"
                )

        if kind != "write-only":

            journal.transition("stopping")

        if phase == "stopping":

            return journal

        if kind == "full":

            self.write(
                directory / "settings.json",
                self.original_core,
            )

            journal.record_snapshot(
                "settings.json"
            )

        journal.transition("writing")

        if phase in {
            "starting",
            "verifying",
            "committed",
        }:

            journal.transition("starting")

        if phase in {
            "verifying",
            "committed",
        }:

            journal.transition("verifying")

        if phase == "committed":

            journal.transition("committed")

        if phase == "rolling_back":

            journal.transition("rolling_back")

        return journal

    def execute(self):

        with AUTH["lifecycle_lock"](
            self.root
        ) as descriptor:

            self.executor.mutation_lock_fd = descriptor

            try:

                return self.executor.execute_locked(
                    mutation_processes_quiescent=True,
                )

            finally:

                self.executor.mutation_lock_fd = None

    def mutate(self):

        self.write(
            self.settings,
            b'{"rpc-port":29091}\n',
        )

        self.write(
            self.gateway,
            b'{"debug":true}\n',
        )

    def test_clean_root_no_service_calls(self):

        result = self.execute()

        self.assertEqual(
            result["status"],
            "clean",
        )

        self.factory.assert_not_called()

        self.assertEqual(self.events, [])

    def test_isolation_precondition_required(self):

        self.create()

        with self.assertRaisesRegex(
            ERROR,
            "isolation not established",
        ):

            self.executor.execute_locked()

        self.factory.assert_not_called()

    def test_prepared_only_terminalizes(self):

        journal = self.create(
            kind="full",
            phase="prepared",
        )

        result = self.execute()

        self.factory.assert_not_called()

        self.assertEqual(
            result["restored"]["restored_files"],
            [],
        )

        self.assertFalse(
            journal.directory.exists()
        )

    def test_stopping_preserves_shutdown_writeback(self):

        self.create(
            kind="full",
            phase="stopping",
        )

        writeback = (
            b'{"rpc-port":19091,"runtime":true}\n'
        )

        self.write(
            self.settings,
            writeback,
        )

        result = self.execute()

        self.assertEqual(
            self.settings.read_bytes(),
            writeback,
        )

        self.assertEqual(
            result["restored"]["restored_files"],
            [],
        )

    def test_gateway_only_restoration(self):

        self.create()

        self.mutate()

        core = self.settings.read_bytes()

        self.execute()

        self.assertEqual(
            self.gateway.read_bytes(),
            self.original_gateway,
        )

        self.assertEqual(
            self.settings.read_bytes(),
            core,
        )

        self.assertEqual(
            self.events,
            [
                ("gateway", "stop"),
                ("gateway", "start"),
            ],
        )

        self.tx.core_running.assert_not_called()

    def test_full_recovery_order(self):

        self.create(kind="full")

        self.mutate()

        self.execute()

        self.assertEqual(
            self.events,
            [
                ("gateway", "stop"),
                ("core", "core-stop"),
                ("core", "core-start"),
                ("gateway", "start"),
            ],
        )

        self.assertEqual(
            self.settings.read_bytes(),
            self.original_core,
        )

        self.assertEqual(
            self.gateway.read_bytes(),
            self.original_gateway,
        )

    def test_full_core_only_snapshot(self):

        self.create(
            kind="full",
            core_only=True,
        )

        self.mutate()

        gateway = self.gateway.read_bytes()

        self.execute()

        self.assertEqual(
            self.settings.read_bytes(),
            self.original_core,
        )

        self.assertEqual(
            self.gateway.read_bytes(),
            gateway,
        )

    def test_write_only_does_not_touch_services(self):

        self.create(kind="write-only")

        self.mutate()

        self.execute()

        self.assertEqual(self.events, [])

        self.tx.core_running.assert_not_called()

        self.tx.gateway_running.assert_not_called()

        self.assertEqual(
            self.gateway.read_bytes(),
            self.original_gateway,
        )

    def test_original_stopped_state_restored(self):

        self.create(
            kind="full",
            core=False,
            gateway=False,
        )

        self.execute()

        self.assertFalse(self.states["core"])

        self.assertFalse(self.states["gateway"])

        self.assertEqual(
            self.events,
            [
                ("gateway", "stop"),
                ("core", "core-stop"),
            ],
        )

    def test_degraded_gateway_remains_stopped(self):

        self.create(
            core=True,
            gateway=False,
        )

        self.execute()

        self.assertTrue(self.states["core"])

        self.assertFalse(self.states["gateway"])

        self.assertEqual(
            self.events,
            [("gateway", "stop")],
        )

    def test_missing_gateway_restored_as_absent(self):

        self.create(
            missing_gateway=True
        )

        self.execute()

        self.assertFalse(
            self.gateway.exists()
        )

    def test_committed_configuration_not_rolled_back(self):

        self.create(
            phase="committed"
        )

        self.mutate()

        before = self.gateway.read_bytes()

        self.execute()

        self.factory.assert_not_called()

        self.assertEqual(
            self.gateway.read_bytes(),
            before,
        )

    def test_resume_rolling_back(self):

        self.create(
            phase="rolling_back"
        )

        self.mutate()

        self.execute()

        self.assertEqual(
            self.gateway.read_bytes(),
            self.original_gateway,
        )

    def test_recovery_idempotent_after_completion(self):

        self.create()

        self.execute()

        previous = list(self.events)

        result = self.execute()

        self.assertEqual(
            self.events,
            previous,
        )

        self.assertIsNone(
            result["restored"]
        )

        self.assertEqual(
            result["cleaned"], []
        )

    def test_corrupt_snapshot_blocks_service_changes(self):

        journal = self.create()

        self.write(
            journal.directory / "gateway.json",
            b"corrupted",
        )

        with self.assertRaises(ERROR):

            self.execute()

        self.factory.assert_not_called()

        self.assertEqual(self.events, [])

        self.assertTrue(
            journal.directory.exists()
        )

    def test_legacy_record_blocks_recovery(self):

        legacy = (
            self.root
            / ".config-transaction-legacy"
        )

        legacy.mkdir(mode=0o700)

        with self.assertRaises(ERROR):

            self.execute()

        self.factory.assert_not_called()

    def test_multiple_active_records_block_recovery(self):

        self.create()

        another = (
            self.root
            / ".config-transaction-other"
        )

        another.mkdir(mode=0o700)

        Journal.create(
            another,
            "gateway-only",
            True,
            True,
            ["gateway.json"],
        )

        with self.assertRaises(ERROR):

            self.execute()

        self.factory.assert_not_called()

    def test_unsafe_live_symlink_rejected(self):

        journal = self.create()

        self.gateway.unlink()

        self.gateway.symlink_to(
            self.settings
        )

        with self.assertRaises(ERROR):

            self.execute()

        self.assertEqual(self.events, [])

        self.assertEqual(
            Journal.open(
                journal.directory
            ).phase,
            "writing",
        )

    def test_stop_failure_retains_journal(self):

        journal = self.create()

        self.tx.run.side_effect = OSError(
            "Injected stop failure"
        )

        with self.assertRaises(OSError):

            self.execute()

        reopened = Journal.open(
            journal.directory
        )

        self.assertEqual(
            reopened.phase,
            "rolling_back",
        )

        self.assertEqual(
            reopened.state()["rollback_from"],
            "writing",
        )

    def test_restore_failure_retains_snapshots(self):

        journal = self.create()

        with patch.object(
            self.tx,
            "restore_file",
            side_effect=OSError(
                "Injected restore failure"
            ),
        ):

            with self.assertRaises(OSError):

                self.execute()

        reopened = Journal.open(
            journal.directory
        )

        self.assertEqual(
            reopened.phase,
            "rolling_back",
        )

        self.assertEqual(
            reopened.verify_snapshots(True)[
                "gateway.json"
            ].read_bytes(),
            self.original_gateway,
        )

    def test_start_failure_then_retry(self):

        journal = self.create()

        self.mutate()

        def fail_start(args, **kwargs):

            if args[-1] == "start":

                raise OSError(
                    "Injected recovery start failure"
                )

            return self.command(args, **kwargs)

        self.tx.run.side_effect = fail_start

        with self.assertRaises(OSError):

            self.execute()

        self.assertEqual(
            Journal.open(
                journal.directory
            ).phase,
            "rolling_back",
        )

        self.tx.run.side_effect = self.command

        result = self.execute()

        self.assertEqual(
            result["status"], "clean"
        )

        self.assertTrue(
            self.states["gateway"]
        )

        self.assertEqual(
            self.gateway.read_bytes(),
            self.original_gateway,
        )

    def test_recovery_sync_failure_retains_record(self):

        journal = self.create()

        with patch.object(
            self.tx,
            "sync_live_configuration",
            side_effect=OSError(
                "Injected sync failure"
            ),
        ):

            with self.assertRaises(OSError):

                self.execute()

        self.assertEqual(
            Journal.open(
                journal.directory
            ).phase,
            "rolling_back",
        )

    def test_recovery_marker_precedes_service_change(self):

        journal = self.create()

        def inspect(args, **kwargs):

            current = Journal.open(
                journal.directory
            )

            self.assertEqual(
                current.phase,
                "rolling_back",
            )

            return self.command(
                args,
                **kwargs,
            )

        self.tx.run.side_effect = inspect

        self.execute()

    def test_terminal_marker_precedes_cleanup(self):

        journal = self.create()

        # Obtain the exact module globals used by
        # the executor rather than reloading runpy.

        cleanup = RECOVERY["cleanup_only"]

        def inspect(root):

            self.assertEqual(
                Journal.open(
                    journal.directory
                ).phase,
                "rolled_back",
            )

            return cleanup(root)

        with patch.dict(
            RECOVERY,
            {"cleanup_only": inspect},
        ):

            self.execute()

    def test_wrapper_holds_real_lifecycle_lock(self):

        self.create()

        import fcntl
        import os

        def factory(root):

            descriptor = os.open(
                root / "lifecycle.lock",
                os.O_RDWR,
            )

            try:

                with self.assertRaises(
                    BlockingIOError
                ):

                    fcntl.flock(
                        descriptor,
                        fcntl.LOCK_EX
                        | fcntl.LOCK_NB,
                    )

            finally:

                os.close(descriptor)

            return self.tx

        result = SOURCE["recover_with_lock"](
            self.root,
            mutation_processes_quiescent=True,
            transaction_factory=factory,
        )

        self.assertEqual(
            result["status"],
            "clean",
        )

    def test_wrapper_rejects_occupied_lock(self):

        self.create()

        with AUTH["lifecycle_lock"](self.root):

            with self.assertRaises(
                AUTH["LifecycleLockTimeout"]
            ):

                SOURCE["recover_with_lock"](
                    self.root,
                    mutation_processes_quiescent=True,
                    transaction_factory=self.factory,
                    lock_factory=lambda root:
                        AUTH["lifecycle_lock"](
                            root,
                            timeout=0,
                        ),
                )

        self.factory.assert_not_called()

    def test_recovery_output_excludes_snapshot_contents(self):

        self.create()

        result = self.execute()

        text = json.dumps(result)

        self.assertNotIn(
            self.original_gateway.decode().strip(),
            text,
        )



class RecoveryLockTests(unittest.TestCase):

    def setUp(self):

        import os

        self.os = os

        self.temp = tempfile.TemporaryDirectory()

        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name)

        (self.root / "config").mkdir(mode=0o700)

        self.factory = Mock()

        self.lock = AUTH["lifecycle_lock"]

        self.mutation = SOURCE["MUTATION"]

    def executor(self, descriptor=None):

        return Executor(
            self.root,
            self.factory,
            mutation_lock_fd=descriptor,
        )

    def available(self):

        try:

            with self.lock(self.root, timeout=0):

                return True

        except AUTH["LifecycleLockTimeout"]:

            return False

    def prepared(self):

        directory = (
            self.root
            / ".config-transaction-locktest"
        )

        directory.mkdir(mode=0o700)

        return Journal.create(
            directory,
            "gateway-only",
            True,
            True,
            ["gateway.json"],
        )

    def writing(self):

        journal = self.prepared()

        snapshot = (
            journal.directory / "gateway.json"
        )

        snapshot.write_bytes(
            b'{"debug":false}\n'
        )

        snapshot.chmod(0o600)

        journal.record_snapshot("gateway.json")

        journal.transition("stopping")
        journal.transition("writing")

        gateway = (
            self.root / "config/gateway.json"
        )

        gateway.write_bytes(
            b'{"debug":true}\n'
        )

        gateway.chmod(0o600)

        return journal

    def test_missing_fd_rejected(self):

        with self.assertRaisesRegex(
            ERROR,
            "valid lifecycle lock FD",
        ):

            self.executor().execute_locked(
                mutation_processes_quiescent=True,
            )

        self.factory.assert_not_called()

    def test_missing_fd_preserves_prepared_record(self):

        journal = self.prepared()

        before = (
            journal.directory / "journal.json"
        ).read_bytes()

        with self.assertRaises(ERROR):

            self.executor().execute_locked(
                mutation_processes_quiescent=True,
            )

        self.assertEqual(
            (
                journal.directory / "journal.json"
            ).read_bytes(),
            before,
        )

        self.factory.assert_not_called()

    def test_boolean_descriptor_rejected(self):

        with self.assertRaises(ERROR):

            self.executor(True).execute_locked(
                mutation_processes_quiescent=True,
            )

    def test_string_descriptor_rejected(self):

        with self.lock(self.root) as descriptor:

            with self.assertRaises(ERROR):

                self.executor(
                    str(descriptor)
                ).execute_locked(
                    mutation_processes_quiescent=True,
                )

    def test_closed_descriptor_rejected(self):

        with self.lock(self.root) as descriptor:

            executor = self.executor(descriptor)

        with self.assertRaises(ERROR):

            executor.execute_locked(
                mutation_processes_quiescent=True,
            )

    def test_wrong_file_descriptor_rejected(self):

        path = self.root / "unrelated"

        path.write_text("test")

        with self.lock(self.root):

            with path.open("rb") as stream:

                with self.assertRaises(ERROR):

                    self.executor(
                        stream.fileno()
                    ).execute_locked(
                        mutation_processes_quiescent=True,
                    )

    def test_unlocked_descriptor_rejected(self):

        with self.lock(self.root):

            pass

        descriptor = self.os.open(
            self.root / "lifecycle.lock",
            self.os.O_RDWR,
        )

        try:

            with self.assertRaises(ERROR):

                self.executor(
                    descriptor
                ).execute_locked(
                    mutation_processes_quiescent=True,
                )

        finally:

            self.os.close(descriptor)

        self.assertTrue(self.available())

    def test_separate_open_descriptor_rejected(self):

        with self.lock(self.root):

            descriptor = self.os.open(
                self.root / "lifecycle.lock",
                self.os.O_RDWR,
            )

            try:

                with self.assertRaises(ERROR):

                    self.executor(
                        descriptor
                    ).execute_locked(
                        mutation_processes_quiescent=True,
                    )

            finally:

                self.os.close(descriptor)

    def test_descriptor_from_other_root_rejected(self):

        other = self.root / "other-root"

        other.mkdir(mode=0o700)

        with self.lock(other) as descriptor:

            with self.assertRaises(ERROR):

                self.executor(
                    descriptor
                ).execute_locked(
                    mutation_processes_quiescent=True,
                )

    def test_valid_fd_clean_root(self):

        with self.lock(self.root) as descriptor:

            result = self.executor(
                descriptor
            ).execute_locked(
                mutation_processes_quiescent=True,
            )

            self.assertEqual(
                result["status"],
                "clean",
            )

            self.assertFalse(self.available())

            self.os.fstat(descriptor)

        self.assertTrue(self.available())

        self.factory.assert_not_called()

    def test_valid_fd_still_requires_quiescence(self):

        with self.lock(self.root) as descriptor:

            with self.assertRaisesRegex(
                ERROR,
                "isolation not established",
            ):

                self.executor(
                    descriptor
                ).execute_locked()

        self.factory.assert_not_called()

    def test_direct_active_recovery_requires_fd(self):

        journal = self.prepared()

        before = journal.state()

        with self.assertRaises(ERROR):

            self.executor().recover_active(
                journal.directory.name
            )

        self.assertEqual(
            Journal.open(
                journal.directory
            ).state(),
            before,
        )

    def test_prepared_cleanup_retains_caller_lock(self):

        journal = self.prepared()

        with self.lock(self.root) as descriptor:

            result = self.executor(
                descriptor
            ).execute_locked(
                mutation_processes_quiescent=True,
            )

            self.assertEqual(
                result["status"],
                "clean",
            )

            self.assertFalse(
                journal.directory.exists()
            )

            self.assertFalse(self.available())

            self.os.fstat(descriptor)

        self.assertTrue(self.available())

        self.factory.assert_not_called()

    def test_terminal_cleanup_without_fd_rejected(self):

        journal = self.prepared()

        journal.transition("rolling_back")
        journal.transition("rolled_back")

        with self.assertRaises(ERROR):

            self.executor().execute_locked(
                mutation_processes_quiescent=True,
            )

        self.assertTrue(
            journal.directory.exists()
        )

    def test_binding_failure_preserves_original_phase(self):

        journal = self.writing()

        tx = TX["Transaction"](
            self.root,
            BIN,
        )

        tx.bind_mutation_lock = Mock(
            side_effect=RuntimeError(
                "Injected binding failure"
            )
        )

        tx.run = Mock()

        self.factory.return_value = tx

        with self.lock(self.root) as descriptor:

            with self.assertRaisesRegex(
                RuntimeError,
                "Injected binding failure",
            ):

                self.executor(
                    descriptor
                ).execute_locked(
                    mutation_processes_quiescent=True,
                )

            self.assertFalse(self.available())

        self.assertEqual(
            Journal.open(
                journal.directory
            ).phase,
            "writing",
        )

        tx.run.assert_not_called()

    def test_real_child_inherits_recovery_descriptor(self):

        import sys

        journal = self.writing()

        tx = TX["Transaction"](
            self.root,
            BIN,
        )

        real_run = tx.run

        state = {"gateway": True}

        commands = []

        tx.gateway_running = Mock(
            side_effect=lambda: state["gateway"]
        )

        tx.core_running = Mock(
            side_effect=AssertionError(
                "Gateway recovery inspected Core"
            )
        )

        self.factory.return_value = tx

        def command(args, **kwargs):

            action = args[-1]

            code = """
import os
import sys

fd = int(os.environ["FNOS_MUTATION_LOCK_FD"])

assert os.readlink(
    "/proc/self/fd/" + str(fd)
) == sys.argv[1]

print(fd)
"""

            output = real_run(
                [
                    sys.executable,
                    "-I",
                    "-c",
                    code,
                    str(
                        self.root / "lifecycle.lock"
                    ),
                ],
                capture=True,
            )

            self.assertEqual(
                int(output.strip()),
                tx.mutation_lock_fd,
            )

            self.assertFalse(self.available())

            self.assertEqual(
                Journal.open(
                    journal.directory
                ).phase,
                "rolling_back",
            )

            commands.append(action)

            state["gateway"] = action == "start"

        tx.run = command

        with self.lock(self.root) as descriptor:

            result = self.executor(
                descriptor
            ).execute_locked(
                mutation_processes_quiescent=True,
            )

            self.assertEqual(
                tx.mutation_lock_fd,
                descriptor,
            )

            self.assertEqual(
                result["status"],
                "clean",
            )

            self.assertFalse(self.available())

            self.os.fstat(descriptor)

        self.assertEqual(
            commands,
            ["stop", "start"],
        )

        self.assertEqual(
            tx.gateway.read_bytes(),
            b'{"debug":false}\n',
        )

        self.assertFalse(
            journal.directory.exists()
        )

        self.assertTrue(self.available())

    def test_wrapper_rejects_missing_fd(self):

        @contextlib.contextmanager
        def bad_lock(root):

            yield None

        journal = self.prepared()

        with self.assertRaises(ERROR):

            SOURCE["recover_with_lock"](
                self.root,
                mutation_processes_quiescent=True,
                transaction_factory=self.factory,
                lock_factory=bad_lock,
            )

        self.assertTrue(
            journal.directory.exists()
        )

        self.factory.assert_not_called()

    def test_wrapper_releases_lock_after_failure(self):

        journal = self.writing()

        self.factory.side_effect = RuntimeError(
            "Injected factory failure"
        )

        with self.assertRaisesRegex(
            RuntimeError,
            "Injected factory failure",
        ):

            SOURCE["recover_with_lock"](
                self.root,
                mutation_processes_quiescent=True,
                transaction_factory=self.factory,
            )

        self.assertEqual(
            Journal.open(
                journal.directory
            ).phase,
            "writing",
        )

        self.assertTrue(self.available())


if __name__ == "__main__":

    unittest.main(verbosity=2)
