#!/usr/bin/env python3

import os
import runpy
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[3]

BIN = ROOT / "package/transmission-ee/app/bin"

J = runpy.run_path(
    str(BIN / "transaction-journal.py")
)

R = runpy.run_path(
    str(BIN / "transaction-recovery.py")
)

A = runpy.run_path(
    str(BIN / "config-authorized-transaction.py")
)

Journal = J["Journal"]

LOCK = A["lifecycle_lock"]


class UnifiedCleanupTests(unittest.TestCase):

    def setUp(self):

        self.temp = tempfile.TemporaryDirectory()

        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name)

        self.config = self.root / "config"

        self.config.mkdir(mode=0o700)

        self.live = self.config / "gateway.json"

        self.original = b'{"debug":true}\n'

        self.live.write_bytes(self.original)

        self.live.chmod(0o600)

        self.active = (
            self.root
            / ".config-transaction-cleanup-test"
        )

        self.detached = (
            self.root
            / ".config-cleanup-cleanup-test"
        )

    def create(self, terminal="committed"):

        self.active.mkdir(mode=0o700)

        journal = Journal.create(
            self.active,
            "gateway-only",
            True,
            True,
            ["gateway.json"],
        )

        snapshot = (
            self.active / "gateway.json"
        )

        snapshot.write_bytes(
            b'{"debug":false}\n'
        )

        snapshot.chmod(0o600)

        journal.record_snapshot(
            "gateway.json"
        )

        journal.transition("stopping")
        journal.transition("writing")

        if terminal == "committed":

            journal.transition("starting")
            journal.transition("verifying")
            journal.transition("committed")

        elif terminal == "rolled_back":

            journal.transition("rolling_back")
            journal.transition("rolled_back")

        elif terminal != "writing":

            raise AssertionError(terminal)

        return journal

    def cleanup(self):

        with LOCK(self.root):

            J["cleanup_terminal"](
                self.active
            )

    def retry(self):

        with LOCK(self.root):

            result = R["cleanup_only"](
                self.root
            )

            self.assertEqual(
                result["status"],
                "clean",
            )

    def assert_live_unchanged(self):

        self.assertEqual(
            self.live.read_bytes(),
            self.original,
        )

    def assert_clean(self):

        self.assertFalse(
            self.active.exists()
        )

        self.assertFalse(
            self.detached.exists()
        )

        self.assert_live_unchanged()

    def assert_terminal_evidence(self):

        self.assertTrue(
            self.detached.is_dir()
        )

        self.assertFalse(
            self.active.exists()
        )

        # Detached records retain the original
        # transaction ID after atomic rename.

        record = R["detached_record"](
            self.detached
        )

        self.assertEqual(
            record["name"],
            self.detached.name,
        )

        self.assertEqual(
            record["decision"],
            "cleanup-only",
        )

        self.assertIsNone(
            record["reason"]
        )

        self.assertIn(
            record["phase"],
            {"committed", "rolled_back"},
        )

        self.assertEqual(
            record["transaction"],
            "gateway-only",
        )

        # Independently verify the retained journal.
        # Use the original transaction identity,
        # not the detached cleanup directory name.

        journal_path = (
            self.detached / "journal.json"
        )

        raw = J["read_private_file"](
            journal_path,
            J["MAX_JOURNAL"],
        )

        document = J["strict_json"](raw)

        J["validate_document"](
            document,
            self.active,
        )

        self.assertEqual(
            document["transaction_id"],
            self.active.name,
        )

        self.assertEqual(
            document["phase"],
            record["phase"],
        )

        self.assertEqual(
            document["transaction"],
            record["transaction"],
        )

        self.assertEqual(
            journal_path.stat().st_mode & 0o777,
            0o600,
        )

        # If a snapshot remains, confirm that its
        # contents still match the recorded digest.

        import hashlib

        for name, snapshot in document["snapshots"].items():

            candidate = self.detached / name

            if not candidate.exists():
                continue

            self.assertTrue(snapshot["exists"])

            self.assertFalse(candidate.is_symlink())

            data = candidate.read_bytes()

            self.assertEqual(
                len(data),
                snapshot["size"],
            )

            self.assertEqual(
                hashlib.sha256(data).hexdigest(),
                snapshot["sha256"],
            )

        self.assert_live_unchanged()

    def test_committed_cleanup(self):

        self.create()

        self.cleanup()

        self.assert_clean()

    def test_rolled_back_cleanup(self):

        self.create("rolled_back")

        self.cleanup()

        self.assert_clean()

    def test_nonterminal_cleanup_rejected(self):

        self.create("writing")

        with self.assertRaises(Exception):

            self.cleanup()

        self.assertTrue(
            self.active.exists()
        )

        self.assertFalse(
            self.detached.exists()
        )

        self.assert_live_unchanged()

    def test_cleanup_collision_preserves_both(self):

        self.create()

        self.detached.mkdir(mode=0o700)

        with self.assertRaises(Exception):

            self.cleanup()

        self.assertTrue(
            self.active.exists()
        )

        self.assertTrue(
            self.detached.exists()
        )

        self.assert_live_unchanged()

    def test_rename_failure_preserves_active_record(self):

        self.create()

        with patch.object(
            os,
            "rename",
            side_effect=OSError(
                "Injected rename failure"
            ),
        ):

            with self.assertRaises(OSError):

                self.cleanup()

        self.assertTrue(
            self.active.exists()
        )

        self.assertEqual(
            Journal.open(self.active).phase,
            "committed",
        )

        self.retry()

        self.assert_clean()

    def test_snapshot_unlink_failure_retains_journal(self):

        self.create()

        original = Path.unlink

        def unlink(path, *args, **kwargs):

            if (
                path.parent == self.detached
                and path.name == "gateway.json"
            ):

                raise OSError(
                    "Injected snapshot unlink failure"
                )

            return original(
                path, *args, **kwargs
            )

        with patch.object(
            Path,
            "unlink",
            unlink,
        ):

            with self.assertRaises(OSError):

                self.cleanup()

        self.assert_terminal_evidence()

        self.assertTrue(
            (
                self.detached / "gateway.json"
            ).exists()
        )

        self.assert_live_unchanged()

        self.retry()

        self.assert_clean()

    def test_journal_deleted_last(self):

        self.create()

        original = Path.unlink

        removed = []

        def unlink(path, *args, **kwargs):

            if path.parent == self.detached:

                removed.append(path.name)

                if path.name != "journal.json":

                    self.assertTrue(
                        (
                            self.detached
                            / "journal.json"
                        ).is_file()
                    )

            return original(
                path, *args, **kwargs
            )

        with patch.object(
            Path,
            "unlink",
            unlink,
        ):

            self.cleanup()

        self.assertEqual(
            removed[-1],
            "journal.json",
        )

        self.assertIn(
            "gateway.json",
            removed[:-1],
        )

        self.assert_clean()

    def test_journal_unlink_failure_retry(self):

        self.create()

        original = Path.unlink

        def unlink(path, *args, **kwargs):

            if (
                path.parent == self.detached
                and path.name == "journal.json"
            ):

                raise OSError(
                    "Injected journal unlink failure"
                )

            return original(
                path, *args, **kwargs
            )

        with patch.object(
            Path,
            "unlink",
            unlink,
        ):

            with self.assertRaises(OSError):

                self.cleanup()

        self.assert_terminal_evidence()

        self.assertFalse(
            (
                self.detached / "gateway.json"
            ).exists()
        )

        self.retry()

        self.assert_clean()

    def test_rmdir_failure_leaves_retryable_empty_directory(self):

        self.create()

        original = Path.rmdir

        def rmdir(path):

            if path == self.detached:

                raise OSError(
                    "Injected directory removal failure"
                )

            return original(path)

        with patch.object(
            Path,
            "rmdir",
            rmdir,
        ):

            with self.assertRaises(OSError):

                self.cleanup()

        self.assertTrue(
            self.detached.is_dir()
        )

        self.assertEqual(
            list(self.detached.iterdir()),
            [],
        )

        self.retry()

        self.assert_clean()

    def test_unknown_file_is_not_deleted(self):

        self.create()

        unknown = self.active / "unknown.data"

        unknown.write_bytes(b"preserve me")
        unknown.chmod(0o600)

        with self.assertRaises(Exception):

            self.cleanup()

        remaining = (
            self.active
            if self.active.exists()
            else self.detached
        )

        self.assertEqual(
            (
                remaining / unknown.name
            ).read_bytes(),
            b"preserve me",
        )

        self.assertTrue(
            (
                remaining / "journal.json"
            ).exists()
        )

        self.assert_live_unchanged()

    def test_symlink_is_not_followed(self):

        self.create()

        external = self.root / "protected-file"

        external.write_bytes(
            b"protected"
        )

        (
            self.active / "unexpected-link"
        ).symlink_to(external)

        with self.assertRaises(Exception):

            self.cleanup()

        self.assertEqual(
            external.read_bytes(),
            b"protected",
        )

        self.assert_live_unchanged()

    def test_batch_and_compatibility_paths_agree(self):

        self.create()

        self.cleanup()

        self.assert_clean()

        self.create()

        self.retry()

        self.assert_clean()

    def test_repeated_recovery_cleanup_is_idempotent(self):

        self.create()

        self.cleanup()

        for _ in range(3):

            self.retry()

            self.assert_clean()


if __name__ == "__main__":

    unittest.main(verbosity=2)
