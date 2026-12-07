#!/usr/bin/env python3

"""Native lifecycle recovery gate tests.

Real journal records and real lifecycle locks are used.

Service and configuration commands are replaced with
an isolated recording runner. No actual services start.
"""

import ast
import fcntl
import hashlib
import os
import runpy
import subprocess
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[3]
BIN = ROOT / "package/transmission-ee/app/bin"

LIFECYCLE = runpy.run_path(
    str(BIN / "lifecycle-control.py")
)

AUTH = runpy.run_path(
    str(BIN / "config-authorized-transaction.py")
)

JOURNAL = runpy.run_path(
    str(BIN / "transaction-journal.py")
)

RECOVERY = runpy.run_path(
    str(BIN / "transaction-recovery.py")
)

Lifecycle = LIFECYCLE["Lifecycle"]
LifecycleError = LIFECYCLE["LifecycleError"]
Journal = JOURNAL["Journal"]

GATED = (
    "start",
    "restart",
    "configure-legacy",
    "install",
    "upgrade-prepare",
    "upgrade-finish",
)

ORIGINAL = b'{"debug":false}\n'
LIVE = b'{"debug":true}\n'


class LifecycleRecoveryGateTests(unittest.TestCase):

    def setUp(self):

        self.temp = tempfile.TemporaryDirectory(
            prefix="rc71-recovery-gate-"
        )

        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name)
        self.app = ROOT / "package/transmission-ee/app"

        self.config = self.root / "config"
        self.config.mkdir(mode=0o700)

        self.gateway = self.config / "gateway.json"
        self.settings = self.config / "settings.json"

        self.gateway.write_bytes(LIVE)

        self.settings.write_bytes(
            b'{"rpc-port":19091}\n'
        )

        self.gateway.chmod(0o600)
        self.settings.chmod(0o600)

        self.calls = []

        self.controller = Lifecycle(
            self.app,
            self.root,
            {},
            AUTH["lifecycle_lock"],
            runner=self.runner,
        )

    def runner(self, arguments, **options):

        self.calls.append(
            (list(arguments), dict(options))
        )

        return subprocess.CompletedProcess(
            arguments,
            0,
        )

    def make_record(self, phase="committed"):

        directory = (
            self.root / ".config-transaction-gate"
        )

        directory.mkdir(mode=0o700)

        journal = Journal.create(
            directory,
            "gateway-only",
            True,
            True,
            ["gateway.json"],
        )

        if phase == "prepared":
            return journal

        snapshot = directory / "gateway.json"

        snapshot.write_bytes(ORIGINAL)
        snapshot.chmod(0o600)

        journal.record_snapshot("gateway.json")

        journal.transition("stopping")

        if phase == "stopping":
            return journal

        journal.transition("writing")

        if phase == "writing":
            return journal

        if phase == "rolling_back":

            journal.transition("rolling_back")
            return journal

        if phase == "rolled_back":

            journal.transition("rolling_back")
            journal.transition("rolled_back")

            self.gateway.write_bytes(ORIGINAL)

            return journal

        journal.transition("starting")

        if phase == "starting":
            return journal

        journal.transition("verifying")

        if phase == "verifying":
            return journal

        journal.transition("committed")

        return journal

    def file_inventory(self):

        result = {}

        for path in sorted(self.root.rglob("*")):

            relative = str(
                path.relative_to(self.root)
            )

            # Lock acquisition may create the lock file.
            # It is not a configuration mutation.

            if relative == "lifecycle.lock":
                continue

            if path.is_symlink():

                result[relative] = (
                    "symlink",
                    os.readlink(path),
                )

            elif path.is_file():

                result[relative] = (
                    "file",
                    path.stat().st_mode & 0o777,
                    hashlib.sha256(
                        path.read_bytes()
                    ).hexdigest(),
                )

            elif path.is_dir():

                result[relative] = (
                    "directory",
                    path.stat().st_mode & 0o777,
                )

        return result

    def assert_gate_refuses(
        self,
        operation,
        expected_message,
    ):

        before = self.file_inventory()
        calls_before = len(self.calls)

        with self.assertRaisesRegex(
            LifecycleError,
            expected_message,
        ):

            self.controller.execute(operation)

        self.assertEqual(
            len(self.calls),
            calls_before,
        )

        self.assertEqual(
            self.file_inventory(),
            before,
        )

        self.assertIsNone(
            self.controller.mutation_lock_fd
        )

        # A rejected operation must release its lock.

        with AUTH["lifecycle_lock"](
            self.root,
            timeout=0,
        ):

            pass

    def test_clean_start_allowed(self):

        result = self.controller.execute("start")

        self.assertEqual(result, 0)
        self.assertEqual(len(self.calls), 1)

        self.assertEqual(
            self.calls[0][0][-1],
            "start",
        )

    def test_clean_restart_allowed(self):

        self.assertEqual(
            self.controller.execute("restart"),
            0,
        )

        self.assertEqual(
            self.calls[0][0][-1],
            "restart",
        )

    def test_committed_blocks_mutating_operations(self):

        self.make_record("committed")

        self.assertEqual(
            RECOVERY["recovery_plan"](
                self.root
            )["status"],
            "cleanup-required",
        )

        for operation in GATED:

            with self.subTest(operation=operation):

                self.assert_gate_refuses(
                    operation,
                    "Terminal transaction cleanup required",
                )

    def test_rolled_back_blocks_mutating_operations(self):

        self.make_record("rolled_back")

        for operation in GATED:

            with self.subTest(operation=operation):

                self.assert_gate_refuses(
                    operation,
                    "Terminal transaction cleanup required",
                )

    def test_nonterminal_blocks_mutating_operations(self):

        self.make_record("writing")

        self.assertEqual(
            RECOVERY["recovery_plan"](
                self.root
            )["status"],
            "recovery-required",
        )

        for operation in GATED:

            with self.subTest(operation=operation):

                self.assert_gate_refuses(
                    operation,
                    "Configuration transaction recovery required",
                )

    def test_prepared_record_blocks_start(self):

        self.make_record("prepared")

        self.assert_gate_refuses(
            "start",
            "Configuration transaction recovery required",
        )

    def test_rolling_back_record_blocks_restart(self):

        self.make_record("rolling_back")

        self.assert_gate_refuses(
            "restart",
            "Configuration transaction recovery required",
        )

    def test_legacy_record_blocks_lifecycle(self):

        directory = (
            self.root / ".config-transaction-legacy"
        )

        directory.mkdir(mode=0o700)

        self.assertEqual(
            RECOVERY["recovery_plan"](
                self.root
            )["status"],
            "blocked",
        )

        for operation in GATED:

            with self.subTest(operation=operation):

                self.assert_gate_refuses(
                    operation,
                    "Transaction recovery requires manual review",
                )

    def test_corrupt_snapshot_blocks_lifecycle(self):

        journal = self.make_record("writing")

        snapshot = (
            journal.directory / "gateway.json"
        )

        snapshot.write_bytes(b"corrupted")

        self.assert_gate_refuses(
            "start",
            "Transaction recovery requires manual review",
        )

    def test_detached_cleanup_blocks_start(self):

        journal = self.make_record("committed")

        detached = (
            self.root / ".config-cleanup-gate"
        )

        os.rename(
            journal.directory,
            detached,
        )

        self.assert_gate_refuses(
            "start",
            "Terminal transaction cleanup required",
        )

    def test_empty_detached_blocks_start(self):

        detached = (
            self.root / ".config-cleanup-empty"
        )

        detached.mkdir(mode=0o700)

        self.assert_gate_refuses(
            "start",
            "Terminal transaction cleanup required",
        )

    def test_status_remains_available(self):

        self.make_record("writing")

        before = self.file_inventory()

        self.assertEqual(
            self.controller.execute("status"),
            0,
        )

        self.assertEqual(
            self.calls[0][0][-1],
            "status",
        )

        self.assertNotIn(
            "pass_fds",
            self.calls[0][1],
        )

        self.assertEqual(
            self.file_inventory(),
            before,
        )

    def test_stop_remains_available(self):

        self.make_record("writing")

        before = self.file_inventory()

        self.assertEqual(
            self.controller.execute("stop"),
            0,
        )

        self.assertEqual(
            self.calls[0][0][-1],
            "stop",
        )

        self.assertEqual(
            self.file_inventory(),
            before,
        )

    def test_gate_runs_under_actual_lifecycle_lock(self):

        original = (
            self.controller.require_recovery_clear
        )

        observed = []

        def inspect(operation):

            descriptor = (
                self.controller.mutation_lock_fd
            )

            self.assertIsInstance(
                descriptor,
                int,
            )

            self.assertGreaterEqual(
                descriptor,
                3,
            )

            fd = os.open(
                self.root / "lifecycle.lock",
                os.O_RDWR | os.O_CLOEXEC,
            )

            try:

                with self.assertRaises(
                    BlockingIOError
                ):

                    fcntl.flock(
                        fd,
                        fcntl.LOCK_EX
                        | fcntl.LOCK_NB,
                    )

            finally:

                os.close(fd)

            observed.append(operation)

            return original(operation)

        with patch.object(
            self.controller,
            "require_recovery_clear",
            side_effect=inspect,
        ):

            self.controller.execute("start")

        self.assertEqual(
            observed,
            ["start"],
        )

    def test_unknown_plan_status_fails_closed(self):

        original = runpy.run_path

        def load(path, *args, **kwargs):

            if Path(path).name == "transaction-recovery.py":

                return {
                    "recovery_plan":
                        lambda root: {
                            "status": "unknown"
                        },
                }

            return original(
                path,
                *args,
                **kwargs,
            )

        with patch.object(
            runpy,
            "run_path",
            side_effect=load,
        ):

            self.assert_gate_refuses(
                "start",
                "Unknown transaction recovery state",
            )

    def test_recovery_inspection_error_fails_closed(self):

        original = runpy.run_path

        def fail(root):

            raise OSError(
                "Injected recovery inspection error"
            )

        def load(path, *args, **kwargs):

            if Path(path).name == "transaction-recovery.py":

                return {
                    "recovery_plan": fail,
                }

            return original(
                path,
                *args,
                **kwargs,
            )

        before = self.file_inventory()

        with patch.object(
            runpy,
            "run_path",
            side_effect=load,
        ):

            with self.assertRaisesRegex(
                OSError,
                "Injected recovery inspection error",
            ):

                self.controller.execute("start")

        self.assertEqual(self.calls, [])

        self.assertEqual(
            self.file_inventory(),
            before,
        )

        self.assertIsNone(
            self.controller.mutation_lock_fd
        )

        with AUTH["lifecycle_lock"](
            self.root,
            timeout=0,
        ):

            pass

    def test_gate_does_not_enable_automatic_recovery(self):

        path = BIN / "lifecycle-control.py"

        tree = ast.parse(path.read_text())

        methods = [
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef)
            and node.name == "require_recovery_clear"
        ]

        self.assertEqual(len(methods), 1)

        source = ast.unparse(methods[0])

        for forbidden in (
            "recover_with_lock",
            "execute_locked",
            "cleanup_only",
            "recover_active",
            "mutation_processes_quiescent",
        ):

            self.assertNotIn(
                forbidden,
                source,
            )

    def spawn_surviving_mutation(self):

        """Create an isolated mutation descendant.

        The launcher exits while its descendant retains
        the original lifecycle lock open file description.
        """

        import select
        import signal
        import sys
        import time

        child_code = """
import os
import sys

descriptor = int(sys.argv[1])

os.fstat(descriptor)

print("MUTATION_READY", flush=True)

try:
    sys.stdin.buffer.read()
finally:
    os.close(descriptor)

print("MUTATION_EXIT", flush=True)
"""

        launcher_code = """
import os
import subprocess
import sys

descriptor = int(sys.argv[1])
child_code = sys.argv[2]

subprocess.Popen(
    [
        sys.executable,
        "-I",
        "-B",
        "-c",
        child_code,
        str(descriptor),
    ],
    stdin=sys.stdin,
    stdout=sys.stdout,
    stderr=sys.stderr,
    close_fds=True,
    pass_fds=(descriptor,),
)

os._exit(0)
"""

        with AUTH["lifecycle_lock"](
            self.root,
            timeout=0,
        ) as descriptor:

            process = subprocess.Popen(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    "-c",
                    launcher_code,
                    str(descriptor),
                    child_code,
                ],
                env={
                    "PATH": "/usr/bin:/bin",
                    "LC_ALL": "C",
                    "TZ": "UTC",
                },
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                close_fds=True,
                pass_fds=(descriptor,),
                start_new_session=True,
                bufsize=0,
            )

            def cleanup():

                if (
                    process.stdin is not None
                    and not process.stdin.closed
                ):

                    process.stdin.close()

                # Allow the isolated descendant to exit
                # through its normal EOF contract.

                deadline = time.monotonic() + 5

                while time.monotonic() < deadline:

                    try:

                        with AUTH["lifecycle_lock"](
                            self.root,
                            timeout=0,
                        ):

                            break

                    except AUTH["LifecycleLockTimeout"]:

                        time.sleep(0.025)

                else:

                    # Only terminate the isolated test group
                    # if its lock has not been released.

                    try:

                        os.killpg(
                            process.pid,
                            signal.SIGKILL,
                        )

                    except ProcessLookupError:

                        pass

                if process.poll() is None:

                    try:

                        process.wait(timeout=5)

                    except subprocess.TimeoutExpired:

                        process.kill()
                        process.wait(timeout=5)

                for stream in (
                    process.stdin,
                    process.stdout,
                    process.stderr,
                ):

                    if (
                        stream is not None
                        and not stream.closed
                    ):

                        stream.close()

            self.addCleanup(cleanup)

            ready, _, _ = select.select(
                [process.stdout],
                [],
                [],
                10,
            )

            self.assertTrue(
                ready,
                "Mutation descendant did not become ready",
            )

            self.assertEqual(
                process.stdout.readline().strip(),
                b"MUTATION_READY",
            )

            self.assertEqual(
                process.wait(timeout=10),
                0,
            )

        # The lock-owning context and launcher have
        # both exited. Only the surviving descendant
        # retains the original lifecycle lock.

        return process

    def assert_lifecycle_lock_busy(self):

        with self.assertRaises(
            AUTH["LifecycleLockTimeout"]
        ):

            with AUTH["lifecycle_lock"](
                self.root,
                timeout=0,
            ):

                self.fail(
                    "Surviving mutation lost its lock"
                )

    def release_surviving_mutation(self, process):

        import select
        import time

        self.assertFalse(process.stdin.closed)

        process.stdin.close()

        ready, _, _ = select.select(
            [process.stdout],
            [],
            [],
            10,
        )

        self.assertTrue(
            ready,
            "Mutation descendant did not finish",
        )

        self.assertEqual(
            process.stdout.readline().strip(),
            b"MUTATION_EXIT",
        )

        deadline = time.monotonic() + 10

        while True:

            try:

                with AUTH["lifecycle_lock"](
                    self.root,
                    timeout=0,
                ):

                    return

            except AUTH["LifecycleLockTimeout"]:

                if time.monotonic() >= deadline:

                    self.fail(
                        "Mutation descendant retained lock"
                    )

                time.sleep(0.025)

    def test_surviving_mutation_blocks_native_start(self):

        self.make_record("committed")

        before = self.file_inventory()

        self.controller.lock_factory = (
            lambda root: AUTH["lifecycle_lock"](
                root,
                timeout=0,
            )
        )

        process = self.spawn_surviving_mutation()

        self.assert_lifecycle_lock_busy()

        with self.assertRaises(
            AUTH["LifecycleLockTimeout"]
        ):

            self.controller.execute("start")

        self.assertEqual(
            self.calls,
            [],
        )

        self.assertEqual(
            self.file_inventory(),
            before,
        )

        self.assertIsNone(
            self.controller.mutation_lock_fd
        )

        self.release_surviving_mutation(process)

        self.assert_gate_refuses(
            "start",
            "Terminal transaction cleanup required",
        )

        self.assertEqual(
            self.file_inventory(),
            before,
        )

    def test_surviving_mutation_blocks_upgrade_prepare(self):

        self.make_record("writing")

        before = self.file_inventory()

        self.controller.lock_factory = (
            lambda root: AUTH["lifecycle_lock"](
                root,
                timeout=0,
            )
        )

        process = self.spawn_surviving_mutation()

        self.assert_lifecycle_lock_busy()

        with self.assertRaises(
            AUTH["LifecycleLockTimeout"]
        ):

            self.controller.execute(
                "upgrade-prepare"
            )

        self.assertEqual(
            self.calls,
            [],
        )

        self.assertEqual(
            self.file_inventory(),
            before,
        )

        self.assertIsNone(
            self.controller.mutation_lock_fd
        )

        self.release_surviving_mutation(process)

        self.assert_gate_refuses(
            "upgrade-prepare",
            "Configuration transaction recovery required",
        )

        self.assertEqual(
            self.file_inventory(),
            before,
        )


    def controlled_cleanup(self):

        """Exercise the actual terminal cleanup engine.

        This helper exists only in an isolated test
        fixture. Production automatic cleanup remains
        disabled.

        The cleanup engine runs while holding the real
        exclusive lifecycle lock.
        """

        with AUTH["lifecycle_lock"](
            self.root,
            timeout=0,
        ) as descriptor:

            self.assertIsInstance(
                descriptor,
                int,
            )

            self.assertGreaterEqual(
                descriptor,
                3,
            )

            fd = os.open(
                self.root / "lifecycle.lock",
                os.O_RDWR | os.O_CLOEXEC,
            )

            try:

                with self.assertRaises(
                    BlockingIOError
                ):

                    fcntl.flock(
                        fd,
                        fcntl.LOCK_EX
                        | fcntl.LOCK_NB,
                    )

            finally:

                os.close(fd)

            return RECOVERY["cleanup_only"](
                self.root
            )

    def assert_cleanup_complete(self):

        plan = RECOVERY["recovery_plan"](
            self.root
        )

        self.assertEqual(
            plan["status"],
            "clean",
        )

        self.assertEqual(
            list(
                self.root.glob(
                    ".config-transaction-*"
                )
            ),
            [],
        )

        self.assertEqual(
            list(
                self.root.glob(
                    ".config-cleanup-*"
                )
            ),
            [],
        )

        self.assertEqual(
            JOURNAL["inspect_pending"](
                self.root
            ),
            [],
        )

        self.assertFalse(
            JOURNAL["recovery_required"](
                self.root
            )
        )

    def live_configuration_inventory(self):

        return {
            path.name: (
                path.read_bytes(),
                path.stat().st_mode & 0o777,
                hashlib.sha256(
                    path.read_bytes()
                ).hexdigest(),
            )
            for path in (
                self.gateway,
                self.settings,
            )
        }

    def assert_start_after_cleanup(self):

        before = (
            self.live_configuration_inventory()
        )

        self.assertEqual(
            self.controller.execute("start"),
            0,
        )

        self.assertEqual(
            len(self.calls),
            1,
        )

        self.assertEqual(
            self.calls[0][0][-1],
            "start",
        )

        self.assertEqual(
            self.live_configuration_inventory(),
            before,
        )

        self.assert_cleanup_complete()

    def test_controlled_committed_cleanup_allows_start(self):

        journal = self.make_record(
            "committed"
        )

        name = journal.directory.name

        before = (
            self.live_configuration_inventory()
        )

        self.assert_gate_refuses(
            "start",
            "Terminal transaction cleanup required",
        )

        result = self.controlled_cleanup()

        self.assertEqual(
            result["status"],
            "clean",
        )

        self.assertEqual(
            result["cleaned"],
            [name],
        )

        self.assertEqual(
            self.calls,
            [],
        )

        self.assertEqual(
            self.live_configuration_inventory(),
            before,
        )

        self.assert_cleanup_complete()

        # A committed configuration must never
        # be reverted during terminal cleanup.

        self.assertEqual(
            self.gateway.read_bytes(),
            LIVE,
        )

        repeated = self.controlled_cleanup()

        self.assertEqual(
            repeated["cleaned"],
            [],
        )

        self.assert_start_after_cleanup()

    def test_controlled_rolled_back_cleanup_allows_start(self):

        journal = self.make_record(
            "rolled_back"
        )

        name = journal.directory.name

        before = (
            self.live_configuration_inventory()
        )

        self.assertEqual(
            self.gateway.read_bytes(),
            ORIGINAL,
        )

        self.assert_gate_refuses(
            "start",
            "Terminal transaction cleanup required",
        )

        result = self.controlled_cleanup()

        self.assertEqual(
            result["status"],
            "clean",
        )

        self.assertEqual(
            result["cleaned"],
            [name],
        )

        self.assertEqual(
            self.live_configuration_inventory(),
            before,
        )

        self.assertEqual(
            self.gateway.read_bytes(),
            ORIGINAL,
        )

        self.assertEqual(
            self.calls,
            [],
        )

        self.assert_cleanup_complete()
        self.assert_start_after_cleanup()

    def test_controlled_detached_cleanup_allows_start(self):

        journal = self.make_record(
            "committed"
        )

        detached = (
            self.root
            / ".config-cleanup-gate"
        )

        before = (
            self.live_configuration_inventory()
        )

        with AUTH["lifecycle_lock"](
            self.root,
            timeout=0,
        ):

            os.rename(
                journal.directory,
                detached,
            )

            JOURNAL["fsync_directory"](
                self.root
            )

        record = RECOVERY["detached_record"](
            detached
        )

        self.assertEqual(
            record["decision"],
            "cleanup-only",
        )

        self.assertEqual(
            record["phase"],
            "committed",
        )

        self.assert_gate_refuses(
            "start",
            "Terminal transaction cleanup required",
        )

        result = self.controlled_cleanup()

        self.assertEqual(
            result["status"],
            "clean",
        )

        self.assertEqual(
            result["cleaned"],
            [detached.name],
        )

        self.assertEqual(
            self.live_configuration_inventory(),
            before,
        )

        self.assertEqual(
            self.calls,
            [],
        )

        self.assert_cleanup_complete()
        self.assert_start_after_cleanup()

    def test_controlled_cleanup_rejects_nonterminal(self):

        self.make_record("writing")

        before = self.file_inventory()

        self.assertEqual(
            RECOVERY["recovery_plan"](
                self.root
            )["status"],
            "recovery-required",
        )

        with self.assertRaises(
            RECOVERY["RecoveryError"]
        ):

            self.controlled_cleanup()

        self.assertEqual(
            self.file_inventory(),
            before,
        )

        self.assertEqual(
            self.calls,
            [],
        )

        self.assert_gate_refuses(
            "start",
            "Configuration transaction recovery required",
        )

    def test_controlled_cleanup_rejects_corrupt_record(self):

        journal = self.make_record(
            "writing"
        )

        snapshot = (
            journal.directory
            / "gateway.json"
        )

        snapshot.write_bytes(
            b"invalid-snapshot-content"
        )

        before = self.file_inventory()

        self.assertEqual(
            RECOVERY["recovery_plan"](
                self.root
            )["status"],
            "blocked",
        )

        with self.assertRaises(
            RECOVERY["RecoveryError"]
        ):

            self.controlled_cleanup()

        self.assertEqual(
            self.file_inventory(),
            before,
        )

        self.assertEqual(
            self.calls,
            [],
        )

        self.assert_gate_refuses(
            "start",
            "Transaction recovery requires manual review",
        )



if __name__ == "__main__":

    unittest.main()
