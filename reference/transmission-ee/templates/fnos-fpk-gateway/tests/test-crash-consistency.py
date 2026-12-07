#!/usr/bin/env python3

"""Independent-process transaction crash consistency tests.

Only isolated temporary application roots are used.
Production modules are loaded without source modifications.

SIGKILL tests process-crash consistency, not power-loss
durability or storage-controller failure.
"""

import fcntl
import hashlib
import json
import os
import runpy
import select
import signal
import subprocess
import sys
import tempfile
import time
import unittest

from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
BIN = ROOT / "package/transmission-ee/app/bin"

TIMEOUT = 15

ACTIVE_NAME = ".config-transaction-crash-test"
DETACHED_NAME = ".config-cleanup-crash-test"

LIVE_BYTES = b'{"debug":true}\n'
SNAPSHOT_BYTES = b'{"debug":false}\n'

CHECKPOINTS = {
    "before-rename",
    "after-rename",
    "lock-held",
    "after-terminal",
    "after-parent-fsync",
    "after-first-snapshot",
    "before-journal-unlink",
    "after-journal-unlink",
    "after-rmdir",
}


def load_modules():

    journal = runpy.run_path(
        str(BIN / "transaction-journal.py")
    )

    recovery = runpy.run_path(
        str(BIN / "transaction-recovery.py")
    )

    authorized = runpy.run_path(
        str(BIN / "config-authorized-transaction.py")
    )

    return journal, recovery, authorized["lifecycle_lock"]


def validate_test_root(root):

    root = Path(root)

    if root.is_symlink():
        raise RuntimeError("Symlink test root rejected")

    root = root.resolve(strict=True)

    if not root.name.startswith("rc71-crash-case-"):
        raise RuntimeError("Invalid crash test root")

    info = root.stat()

    if info.st_uid != os.geteuid():
        raise RuntimeError("Invalid test root owner")

    if info.st_mode & 0o077:
        raise RuntimeError("Unsafe test root permissions")

    return root


def pause_at(checkpoint):

    print(
        json.dumps({
            "event": "checkpoint",
            "checkpoint": checkpoint,
            "pid": os.getpid(),
        }),
        flush=True,
    )

    # The coordinator must terminate this process.
    # No normal cleanup or finally block is executed.

    while True:
        signal.pause()


def worker(root, operation, checkpoint=None):

    root = validate_test_root(root)

    journal, recovery, lock = load_modules()

    active = root / ACTIVE_NAME
    detached = root / DETACHED_NAME

    if operation == "recover":

        with lock(root):

            result = recovery["cleanup_only"](root)

        print(
            json.dumps({
                "event": "recovered",
                "result": result,
            }),
            flush=True,
        )

        return 0

    if operation not in {"crash", "recover-crash"}:
        raise RuntimeError("Unknown worker operation")

    if checkpoint not in CHECKPOINTS:
        raise RuntimeError("Unknown crash checkpoint")

    real_rename = os.rename
    real_fsync = os.fsync
    real_unlink = Path.unlink
    real_rmdir = Path.rmdir

    rename_completed = False

    def checkpoint_fsync(descriptor):

        result = real_fsync(descriptor)

        if (
            checkpoint == "after-parent-fsync"
            and rename_completed
        ):

            descriptor_path = Path(
                os.readlink(
                    f"/proc/self/fd/{descriptor}"
                )
            )

            if descriptor_path == root:
                pause_at(checkpoint)

        return result

    def checkpoint_unlink(path, *args, **kwargs):

        if (
            path == detached / "journal.json"
            and checkpoint == "before-journal-unlink"
        ):

            pause_at(checkpoint)

        result = real_unlink(
            path, *args, **kwargs
        )

        if (
            path == detached / "gateway.json"
            and checkpoint == "after-first-snapshot"
        ):

            pause_at(checkpoint)

        if (
            path == detached / "journal.json"
            and checkpoint == "after-journal-unlink"
        ):

            pause_at(checkpoint)

        return result

    def checkpoint_rmdir(path, *args, **kwargs):

        result = real_rmdir(
            path, *args, **kwargs
        )

        if (
            path == detached
            and checkpoint == "after-rmdir"
        ):

            pause_at(checkpoint)

        return result

    def checkpoint_rename(source, target, *args, **kwargs):

        nonlocal rename_completed

        matches = (
            Path(source) == active
            and Path(target) == detached
        )

        if matches and checkpoint == "before-rename":
            pause_at(checkpoint)

        result = real_rename(
            source, target, *args, **kwargs
        )

        if matches:
            rename_completed = True

        if matches and checkpoint == "after-rename":
            pause_at(checkpoint)

        return result

    with lock(root):

        if checkpoint == "lock-held":
            pause_at(checkpoint)

        if checkpoint == "after-terminal":

            record = journal["Journal"].open(active)

            assert record.phase == "writing"

            record.transition("starting")
            record.transition("verifying")
            record.transition("committed")

            pause_at(checkpoint)

        os.rename = checkpoint_rename
        os.fsync = checkpoint_fsync
        Path.unlink = checkpoint_unlink
        Path.rmdir = checkpoint_rmdir

        try:

            # Execute the production compatibility entry.
            # The delegated recovery engine performs the
            # actual filesystem operations.

            if operation == "recover-crash":

                recovery["cleanup_only"](root)

            else:

                journal["cleanup_terminal"](active)

        finally:

            os.rename = real_rename
            os.fsync = real_fsync
            Path.unlink = real_unlink
            Path.rmdir = real_rmdir

    raise AssertionError(
        f"Checkpoint was not reached: {checkpoint}"
    )


class CrashConsistencyTests(unittest.TestCase):

    def setUp(self):

        self.temp = tempfile.TemporaryDirectory(
            prefix="rc71-crash-case-"
        )

        self.addCleanup(self.temp.cleanup)

        self.root = validate_test_root(
            Path(self.temp.name)
        )

        self.config = self.root / "config"
        self.config.mkdir(mode=0o700)

        self.live = self.config / "gateway.json"

        self.live.write_bytes(LIVE_BYTES)
        self.live.chmod(0o600)

        self.active = self.root / ACTIVE_NAME
        self.detached = self.root / DETACHED_NAME

        self.journal, self.recovery, self.lock = (
            load_modules()
        )

        self.gateway_expected = LIVE_BYTES

        self.live_digest = hashlib.sha256(
            self.live.read_bytes()
        ).hexdigest()

        self.assertEqual(
            self.live.read_bytes(),
            LIVE_BYTES,
        )

    def create_terminal(self, phase="committed"):

        Journal = self.journal["Journal"]

        with self.lock(self.root):

            self.active.mkdir(mode=0o700)

            journal = Journal.create(
                self.active,
                "gateway-only",
                True,
                True,
                ["gateway.json"],
            )

            snapshot = self.active / "gateway.json"

            snapshot.write_bytes(SNAPSHOT_BYTES)
            snapshot.chmod(0o600)

            with snapshot.open("rb") as handle:
                os.fsync(handle.fileno())

            journal.record_snapshot("gateway.json")

            journal.transition("stopping")
            journal.transition("writing")

            if phase == "committed":

                journal.transition("starting")
                journal.transition("verifying")
                journal.transition("committed")

            elif phase == "rolled_back":

                journal.transition("rolling_back")
                journal.transition("rolled_back")

            elif phase != "writing":

                raise AssertionError(phase)

            self.journal["fsync_directory"](self.active)
            self.journal["fsync_directory"](self.root)

        self.original_journal = (
            self.active / "journal.json"
        ).read_bytes()

        self.assertEqual(
            Journal.open(self.active).phase,
            phase,
        )

    def worker_command(self, operation, *arguments):

        return [
            sys.executable,
            "-I",
            "-B",
            str(Path(__file__).resolve()),
            "--worker",
            str(self.root),
            operation,
            *arguments,
        ]

    def worker_environment(self):

        return {
            "PATH": "/usr/bin:/bin",
            "LANG": "C.UTF-8",
            "LC_ALL": "C",
            "TZ": "UTC",
            "TMPDIR": str(self.root),
        }

    def stop_process(self, process):

        if process.poll() is None:
            process.kill()

        process.wait(timeout=TIMEOUT)

        if process.stdout is not None:
            process.stdout.close()

        if process.stderr is not None:
            process.stderr.close()

    def spawn_crash_worker(
        self,
        checkpoint,
        operation="crash",
    ):

        self.assertIn(
            operation,
            {"crash", "recover-crash"},
        )

        process = subprocess.Popen(
            self.worker_command(
                operation,
                checkpoint,
            ),
            env=self.worker_environment(),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            close_fds=True,
            bufsize=0,
        )

        self.addCleanup(
            self.stop_process,
            process,
        )

        return process

    def read_checkpoint(self, process, expected):

        deadline = time.monotonic() + TIMEOUT
        output = bytearray()

        descriptor = process.stdout.fileno()

        while b"\n" not in output:

            remaining = deadline - time.monotonic()

            if remaining <= 0:

                self.fail(
                    f"Checkpoint timed out: {expected}; "
                    f"output={bytes(output)!r}"
                )

            readable, _, _ = select.select(
                [descriptor],
                [],
                [],
                remaining,
            )

            if not readable:
                continue

            data = os.read(descriptor, 4096)

            if not data:

                process.wait(timeout=TIMEOUT)

                error = process.stderr.read().decode(
                    errors="replace"
                )

                self.fail(
                    f"Worker exited before checkpoint: "
                    f"{expected}; "
                    f"exit={process.returncode}; "
                    f"stderr={error}"
                )

            output.extend(data)

            if len(output) > 65536:
                self.fail("Unexpected checkpoint output")

        line = bytes(output).split(b"\n", 1)[0]

        event = json.loads(line)

        self.assertEqual(
            event,
            {
                "event": "checkpoint",
                "checkpoint": expected,
                "pid": process.pid,
            },
        )

        self.assertIsNone(process.poll())

    def lock_available(self):

        path = self.root / "lifecycle.lock"

        self.assertTrue(path.is_file())
        self.assertFalse(path.is_symlink())

        descriptor = os.open(
            path,
            os.O_RDWR | os.O_NOFOLLOW,
        )

        try:

            try:

                fcntl.flock(
                    descriptor,
                    fcntl.LOCK_EX | fcntl.LOCK_NB,
                )

            except BlockingIOError:

                return False

            fcntl.flock(
                descriptor,
                fcntl.LOCK_UN,
            )

            return True

        finally:

            os.close(descriptor)

    def kill_at(
        self,
        checkpoint,
        operation="crash",
    ):

        process = self.spawn_crash_worker(
            checkpoint,
            operation=operation,
        )

        self.read_checkpoint(
            process,
            checkpoint,
        )

        # Verify the worker owns the actual lock before
        # terminating it.

        self.assertFalse(
            self.lock_available()
        )

        process.kill()

        process.wait(timeout=TIMEOUT)

        self.assertEqual(
            process.returncode,
            -signal.SIGKILL,
        )

        # This worker has no inherited child processes.

        self.assertTrue(
            self.lock_available()
        )

        self.assert_live_unchanged()

    def recover_in_new_process(self):

        result = subprocess.run(
            self.worker_command("recover"),
            env=self.worker_environment(),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            close_fds=True,
            timeout=TIMEOUT,
            check=False,
        )

        self.assertEqual(
            result.returncode,
            0,
            result.stderr.decode(errors="replace"),
        )

        event = json.loads(result.stdout)

        self.assertEqual(
            event["event"],
            "recovered",
        )

        self.assertEqual(
            event["result"]["status"],
            "clean",
        )

        self.assertTrue(
            self.lock_available()
        )

        return event["result"]

    def assert_live_unchanged(self):

        data = self.live.read_bytes()

        self.assertEqual(
            data,
            self.gateway_expected,
        )

        self.assertEqual(
            hashlib.sha256(data).hexdigest(),
            self.live_digest,
        )

        self.assertEqual(
            self.live.stat().st_mode & 0o777,
            0o600,
        )

    def assert_active_terminal(self):

        self.assertTrue(self.active.is_dir())
        self.assertFalse(self.detached.exists())

        journal = self.journal["Journal"].open(
            self.active
        )

        self.assertEqual(
            journal.phase,
            "committed",
        )

        self.assertEqual(
            (self.active / "journal.json").read_bytes(),
            self.original_journal,
        )

        self.assertEqual(
            (self.active / "gateway.json").read_bytes(),
            SNAPSHOT_BYTES,
        )

        self.assertEqual(
            self.recovery["recovery_plan"](
                self.root
            )["status"],
            "cleanup-required",
        )

        self.assert_live_unchanged()

    def assert_detached_terminal(self):

        self.assertFalse(self.active.exists())
        self.assertTrue(self.detached.is_dir())

        record = self.recovery["detached_record"](
            self.detached
        )

        self.assertEqual(
            record["decision"],
            "cleanup-only",
        )

        self.assertEqual(
            record["phase"],
            "committed",
        )

        journal_path = self.detached / "journal.json"
        raw = journal_path.read_bytes()

        self.assertEqual(
            raw,
            self.original_journal,
        )

        document = self.journal["strict_json"](raw)

        self.journal["validate_document"](
            document,
            self.active,
        )

        self.assertEqual(
            document["transaction_id"],
            self.active.name,
        )

        self.assertEqual(
            document["phase"],
            "committed",
        )

        self.assertEqual(
            (self.detached / "gateway.json").read_bytes(),
            SNAPSHOT_BYTES,
        )

        self.assertEqual(
            self.recovery["recovery_plan"](
                self.root
            )["status"],
            "cleanup-required",
        )

        self.assert_live_unchanged()

    def assert_clean(self):

        self.assertFalse(self.active.exists())
        self.assertFalse(self.detached.exists())

        self.assertEqual(
            list(self.root.glob(".config-transaction-*")),
            [],
        )

        self.assertEqual(
            list(self.root.glob(".config-cleanup-*")),
            [],
        )

        self.assertEqual(
            self.recovery["recovery_plan"](
                self.root
            )["status"],
            "clean",
        )

        self.assertEqual(
            self.journal["inspect_pending"](
                self.root
            ),
            [],
        )

        self.assertFalse(
            self.journal["recovery_required"](
                self.root
            )
        )

        self.assert_live_unchanged()

    def test_child_killed_before_rename(self):

        self.create_terminal()

        self.kill_at("before-rename")

        self.assert_active_terminal()

        result = self.recover_in_new_process()

        self.assertEqual(
            result["cleaned"],
            [ACTIVE_NAME],
        )

        self.assert_clean()

    def test_child_killed_after_rename(self):

        self.create_terminal()

        self.kill_at("after-rename")

        self.assert_detached_terminal()

        result = self.recover_in_new_process()

        self.assertEqual(
            result["cleaned"],
            [DETACHED_NAME],
        )

        self.assert_clean()

    def test_crashed_owner_releases_lock(self):

        self.kill_at("lock-held")

        result = self.recover_in_new_process()

        self.assertEqual(
            result["cleaned"],
            [],
        )

        self.assert_clean()

    def test_recovery_is_idempotent_across_processes(self):

        self.create_terminal()

        self.kill_at("after-rename")

        self.assert_detached_terminal()

        first = self.recover_in_new_process()

        self.assertEqual(
            first["cleaned"],
            [DETACHED_NAME],
        )

        self.assert_clean()

        second = self.recover_in_new_process()

        self.assertEqual(
            second["cleaned"],
            [],
        )

        self.assert_clean()


    def create_full_terminal(self, phase="committed"):

        Journal = self.journal["Journal"]

        self.full_phase = phase

        self.core_live = self.config / "settings.json"

        self.expected_snapshots = {
            "gateway.json": SNAPSHOT_BYTES,
            "settings.json": b'{"rpc-port":19091}\n',
        }

        if phase == "committed":

            self.gateway_expected = LIVE_BYTES
            self.core_original = b'{"rpc-port":29091}\n'

        elif phase == "rolled_back":

            self.gateway_expected = SNAPSHOT_BYTES
            self.core_original = self.expected_snapshots[
                "settings.json"
            ]

        else:

            raise AssertionError(phase)

        self.live.write_bytes(self.gateway_expected)
        self.live.chmod(0o600)

        self.core_live.write_bytes(self.core_original)
        self.core_live.chmod(0o600)

        self.live_digest = hashlib.sha256(
            self.gateway_expected
        ).hexdigest()

        for live in (self.live, self.core_live):

            with live.open("rb") as handle:
                os.fsync(handle.fileno())

        self.journal["fsync_directory"](self.config)

        with self.lock(self.root):

            self.active.mkdir(mode=0o700)

            journal = Journal.create(
                self.active,
                "full",
                True,
                True,
                ["gateway.json", "settings.json"],
            )

            journal.transition("stopping")

            for name, data in self.expected_snapshots.items():

                snapshot = self.active / name

                snapshot.write_bytes(data)
                snapshot.chmod(0o600)

                with snapshot.open("rb") as handle:
                    os.fsync(handle.fileno())

                journal.record_snapshot(name)

            journal.transition("writing")

            if phase == "committed":

                journal.transition("starting")
                journal.transition("verifying")
                journal.transition("committed")

            else:

                journal.transition("rolling_back")
                journal.transition("rolled_back")

            self.journal["fsync_directory"](self.active)
            self.journal["fsync_directory"](self.root)

        self.original_journal = (
            self.active / "journal.json"
        ).read_bytes()

        reopened = Journal.open(self.active)

        self.assertEqual(
            reopened.phase,
            phase,
        )

        self.assertEqual(
            set(
                reopened.verify_snapshots(
                    require_complete=True
                )
            ),
            set(self.expected_snapshots),
        )

    def assert_full_live_unchanged(self):

        self.assert_live_unchanged()

        self.assertEqual(
            self.core_live.read_bytes(),
            self.core_original,
        )

        self.assertEqual(
            self.core_live.stat().st_mode & 0o777,
            0o600,
        )

    def assert_full_detached_state(
        self,
        remaining,
        journal_present=True,
    ):

        self.assertFalse(self.active.exists())
        self.assertTrue(self.detached.is_dir())
        self.assertFalse(self.detached.is_symlink())

        expected = set(remaining)

        if journal_present:
            expected.add("journal.json")

        self.assertEqual(
            {child.name for child in self.detached.iterdir()},
            expected,
        )

        record = self.recovery["detached_record"](
            self.detached
        )

        if journal_present:

            self.assertEqual(
                record["decision"],
                "cleanup-only",
            )

            self.assertEqual(
                record["phase"],
                self.full_phase,
            )

            self.assertEqual(
                record["transaction"],
                "full",
            )

            journal_path = self.detached / "journal.json"
            raw = journal_path.read_bytes()

            self.assertEqual(
                raw,
                self.original_journal,
            )

            document = self.journal["strict_json"](raw)

            self.journal["validate_document"](
                document,
                self.active,
            )

            self.assertEqual(
                document["transaction_id"],
                self.active.name,
            )

            self.assertEqual(
                document["phase"],
                self.full_phase,
            )

            self.assertEqual(
                journal_path.stat().st_mode & 0o777,
                0o600,
            )

            for name in remaining:

                snapshot = self.detached / name

                self.assertFalse(snapshot.is_symlink())

                self.assertEqual(
                    snapshot.stat().st_mode & 0o777,
                    0o600,
                )

                data = snapshot.read_bytes()

                self.assertEqual(
                    data,
                    self.expected_snapshots[name],
                )

                registered = document["snapshots"][name]

                self.assertTrue(registered["exists"])

                self.assertEqual(
                    registered["size"],
                    len(data),
                )

                self.assertEqual(
                    registered["sha256"],
                    hashlib.sha256(data).hexdigest(),
                )

        else:

            self.assertEqual(
                record["decision"],
                "remove-empty-cleanup",
            )

            self.assertIsNone(record["phase"])

        self.assertEqual(
            self.recovery["recovery_plan"](
                self.root
            )["status"],
            "cleanup-required",
        )

        self.assert_full_live_unchanged()

    def recover_full_and_verify(self, expected_cleaned):

        result = self.recover_in_new_process()

        self.assertEqual(
            result["cleaned"],
            expected_cleaned,
        )

        self.assert_clean()
        self.assert_full_live_unchanged()

        repeated = self.recover_in_new_process()

        self.assertEqual(
            repeated["cleaned"],
            [],
        )

        self.assert_clean()
        self.assert_full_live_unchanged()

    def test_child_killed_after_terminal_persistence(self):

        self.create_terminal("writing")

        before = self.journal["strict_json"](
            self.original_journal
        )

        self.kill_at("after-terminal")

        self.assertTrue(self.active.is_dir())
        self.assertFalse(self.detached.exists())

        raw = (self.active / "journal.json").read_bytes()

        after = self.journal["strict_json"](raw)

        self.assertEqual(after["phase"], "committed")

        self.assertEqual(
            after["transaction_id"],
            before["transaction_id"],
        )

        self.assertEqual(
            after["snapshots"],
            before["snapshots"],
        )

        self.original_journal = raw

        self.assert_active_terminal()

        result = self.recover_in_new_process()

        self.assertEqual(
            result["cleaned"],
            [ACTIVE_NAME],
        )

        self.assert_clean()

    def test_child_killed_after_parent_fsync(self):

        self.create_full_terminal()

        self.kill_at("after-parent-fsync")

        self.assert_full_detached_state({
            "gateway.json",
            "settings.json",
        })

        self.recover_full_and_verify(
            [DETACHED_NAME]
        )

    def test_child_killed_after_first_snapshot(self):

        self.create_full_terminal()

        self.kill_at("after-first-snapshot")

        self.assert_full_detached_state({
            "settings.json",
        })

        self.recover_full_and_verify(
            [DETACHED_NAME]
        )

    def test_child_killed_before_journal_unlink(self):

        self.create_full_terminal()

        self.kill_at("before-journal-unlink")

        self.assert_full_detached_state(set())

        self.recover_full_and_verify(
            [DETACHED_NAME]
        )

    def test_child_killed_after_journal_unlink(self):

        self.create_full_terminal()

        self.kill_at("after-journal-unlink")

        self.assert_full_detached_state(
            set(),
            journal_present=False,
        )

        self.recover_full_and_verify(
            [DETACHED_NAME]
        )

    def test_child_killed_after_rmdir(self):

        self.create_full_terminal()

        self.kill_at("after-rmdir")

        self.assert_clean()
        self.assert_full_live_unchanged()

        self.recover_full_and_verify([])

    def test_rolled_back_partial_cleanup_crash(self):

        self.create_full_terminal("rolled_back")

        self.kill_at("after-first-snapshot")

        self.assert_full_detached_state({
            "settings.json",
        })

        self.recover_full_and_verify(
            [DETACHED_NAME]
        )

    def test_rolled_back_journal_deleted_crash(self):

        self.create_full_terminal("rolled_back")

        self.kill_at("after-journal-unlink")

        self.assert_full_detached_state(
            set(),
            journal_present=False,
        )

        self.recover_full_and_verify(
            [DETACHED_NAME]
        )


    def kill_recovery_at(self, checkpoint):

        # A new interpreter must independently load
        # the actual recovery module and acquire the
        # lifecycle lock before entering cleanup_only.

        self.kill_at(
            checkpoint,
            operation="recover-crash",
        )

        self.assert_full_live_unchanged()

    def assert_full_active_terminal(self):

        self.assertTrue(self.active.is_dir())
        self.assertFalse(self.active.is_symlink())
        self.assertFalse(self.detached.exists())

        journal = self.journal["Journal"].open(
            self.active
        )

        self.assertEqual(
            journal.phase,
            self.full_phase,
        )

        self.assertEqual(
            (self.active / "journal.json").read_bytes(),
            self.original_journal,
        )

        expected = set(self.expected_snapshots)
        expected.add("journal.json")

        self.assertEqual(
            {child.name for child in self.active.iterdir()},
            expected,
        )

        for name, data in self.expected_snapshots.items():

            snapshot = self.active / name

            self.assertFalse(snapshot.is_symlink())

            self.assertEqual(
                snapshot.read_bytes(),
                data,
            )

            self.assertEqual(
                snapshot.stat().st_mode & 0o777,
                0o600,
            )

        verified = journal.verify_snapshots(
            require_complete=True
        )

        self.assertEqual(
            set(verified),
            set(self.expected_snapshots),
        )

        self.assertEqual(
            self.recovery["recovery_plan"](
                self.root
            )["status"],
            "cleanup-required",
        )

        self.assert_full_live_unchanged()

    def external_lock_probe(self):

        # Run the competing flock acquisition in a
        # completely independent Python interpreter.
        #
        # This process never receives the lock
        # descriptor from the recovery worker.

        code = """
import fcntl
import os
import sys

from pathlib import Path

root = Path(sys.argv[1])

if not root.name.startswith("rc71-crash-case-"):
    raise SystemExit(20)

path = root / "lifecycle.lock"

fd = os.open(
    path,
    os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC,
)

try:

    try:

        fcntl.flock(
            fd,
            fcntl.LOCK_EX | fcntl.LOCK_NB,
        )

    except BlockingIOError:

        print("LOCK_BUSY", flush=True)
        raise SystemExit(10)

    print("LOCK_AVAILABLE", flush=True)

    fcntl.flock(fd, fcntl.LOCK_UN)

finally:

    os.close(fd)
"""

        result = subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                "-c",
                code,
                str(self.root),
            ],
            env=self.worker_environment(),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            close_fds=True,
            timeout=TIMEOUT,
            check=False,
        )

        if result.returncode == 10:

            self.assertEqual(
                result.stdout.strip(),
                b"LOCK_BUSY",
            )

            return False

        self.assertEqual(
            result.returncode,
            0,
            result.stderr.decode(errors="replace"),
        )

        self.assertEqual(
            result.stdout.strip(),
            b"LOCK_AVAILABLE",
        )

        return True

    def test_recovery_crash_active_terminal(self):

        self.create_full_terminal()

        # Original transaction process dies before
        # performing the atomic directory rename.

        self.kill_at("before-rename")

        self.assert_full_active_terminal()

        # Recovery process begins from an active,
        # already-terminal transaction record.

        self.kill_recovery_at("after-rename")

        self.assert_full_detached_state({
            "gateway.json",
            "settings.json",
        })

        self.recover_full_and_verify(
            [DETACHED_NAME]
        )

    def test_recovery_crash_partial_snapshot(self):

        self.create_full_terminal()

        # Original transaction process detaches
        # the record but does not remove snapshots.

        self.kill_at("after-rename")

        self.assert_full_detached_state({
            "gateway.json",
            "settings.json",
        })

        # First recovery process removes exactly
        # one snapshot and is then killed.

        self.kill_recovery_at(
            "after-first-snapshot"
        )

        self.assert_full_detached_state({
            "settings.json",
        })

        self.recover_full_and_verify(
            [DETACHED_NAME]
        )

    def test_recovery_crash_after_journal_unlink(self):

        self.create_full_terminal()

        self.kill_at(
            "after-first-snapshot"
        )

        self.assert_full_detached_state({
            "settings.json",
        })

        # Recovery removes the remaining snapshot
        # and journal, but dies before rmdir.

        self.kill_recovery_at(
            "after-journal-unlink"
        )

        self.assert_full_detached_state(
            set(),
            journal_present=False,
        )

        self.recover_full_and_verify(
            [DETACHED_NAME]
        )

    def test_three_consecutive_cleanup_crashes(self):

        self.create_full_terminal()

        # Process A: detach terminal transaction.

        self.kill_at("after-rename")

        self.assert_full_detached_state({
            "gateway.json",
            "settings.json",
        })

        # Process B: first recovery loses one
        # snapshot before being terminated.

        self.kill_recovery_at(
            "after-first-snapshot"
        )

        self.assert_full_detached_state({
            "settings.json",
        })

        # Process C: second recovery deletes
        # terminal evidence only after all snapshots
        # have been removed.

        self.kill_recovery_at(
            "after-journal-unlink"
        )

        self.assert_full_detached_state(
            set(),
            journal_present=False,
        )

        # Process D finishes the empty directory.
        # Process E independently confirms a no-op.

        self.recover_full_and_verify(
            [DETACHED_NAME]
        )

    def test_rolled_back_repeated_recovery_crashes(self):

        self.create_full_terminal(
            "rolled_back"
        )

        self.kill_at("after-rename")

        self.assert_full_detached_state({
            "gateway.json",
            "settings.json",
        })

        self.kill_recovery_at(
            "after-first-snapshot"
        )

        self.assert_full_detached_state({
            "settings.json",
        })

        self.kill_recovery_at(
            "before-journal-unlink"
        )

        self.assert_full_detached_state(
            set()
        )

        # A terminal rolled-back journal must
        # remain cleanup-only throughout.

        self.assertEqual(
            self.full_phase,
            "rolled_back",
        )

        self.recover_full_and_verify(
            [DETACHED_NAME]
        )

    def test_recovery_crash_external_lock_contention(self):

        self.create_full_terminal()

        self.kill_at("after-rename")

        self.assert_full_detached_state({
            "gateway.json",
            "settings.json",
        })

        self.assertTrue(
            self.external_lock_probe()
        )

        # Pause inside actual cleanup_only after
        # the first snapshot has been deleted.
        # The recovery worker must still hold its
        # lifecycle lock at this point.

        process = self.spawn_crash_worker(
            "after-first-snapshot",
            operation="recover-crash",
        )

        self.read_checkpoint(
            process,
            "after-first-snapshot",
        )

        self.assertIsNone(process.poll())

        self.assertFalse(
            self.lock_available()
        )

        self.assertFalse(
            self.external_lock_probe()
        )

        self.assert_full_detached_state({
            "settings.json",
        })

        # Terminate recovery without normal
        # context-manager or finally execution.

        process.kill()
        process.wait(timeout=TIMEOUT)

        self.assertEqual(
            process.returncode,
            -signal.SIGKILL,
        )

        self.assertTrue(
            self.lock_available()
        )

        self.assertTrue(
            self.external_lock_probe()
        )

        self.assert_full_detached_state({
            "settings.json",
        })

        self.recover_full_and_verify(
            [DETACHED_NAME]
        )

        self.assertTrue(
            self.external_lock_probe()
        )


if __name__ == "__main__":

    if len(sys.argv) > 1 and sys.argv[1] == "--worker":

        raise SystemExit(
            worker(*sys.argv[2:])
        )

    unittest.main()
