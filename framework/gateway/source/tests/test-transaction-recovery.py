#!/usr/bin/env python3

import json
import os
import runpy
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch


MODULE = Path(__file__).resolve().parents[1]

ROOT = MODULE.parents[1]

BIN = ROOT / "package/transmission-ee/app/bin"

RECOVERY = runpy.run_path(
    str(BIN / "transaction-recovery.py")
)

Journal = RECOVERY["Journal"]

ERROR = RECOVERY["RecoveryError"]

JOURNAL = RECOVERY["JOURNAL"]


class RecoveryTests(unittest.TestCase):

    def setUp(self):

        self.temp = tempfile.TemporaryDirectory(
            prefix="rc71-recovery-"
        )

        self.addCleanup(
            self.temp.cleanup
        )

        self.root = Path(
            self.temp.name
        )

        self.live = self.root / "config"

        self.live.mkdir(mode=0o700)

        self.settings = self.live / "settings.json"

        self.gateway = self.live / "gateway.json"

        self.settings.write_bytes(
            b'{"rpc-port":19091}\n'
        )

        self.gateway.write_bytes(
            b'{"debug":false}\n'
        )

        self.settings.chmod(0o600)
        self.gateway.chmod(0o600)

    def create(
        self,
        name="test",
        kind="gateway-only",
        core=True,
        gateway=True,
        expected=None,
    ):

        directory = self.root / (
            ".config-transaction-" + name
        )

        directory.mkdir(mode=0o700)

        if expected is None:

            expected = (
                [
                    "settings.json",
                    "gateway.json",
                ]
                if kind == "full"
                else ["gateway.json"]
            )

        return Journal.create(
            directory,
            kind,
            core,
            gateway,
            expected,
        )

    def capture(
        self,
        journal,
        name="gateway.json",
    ):

        target = journal.directory / name

        target.write_bytes(
            (self.live / name).read_bytes()
        )

        target.chmod(0o600)

        journal.record_snapshot(name)

        return target

    def writing(self, **kwargs):

        journal = self.create(**kwargs)

        self.capture(journal)

        if journal.state()["transaction"] in {
            "full",
            "gateway-only",
        }:

            journal.transition("stopping")

        if journal.state()["transaction"] == "full":

            self.capture(
                journal,
                "settings.json",
            )

        journal.transition("writing")

        return journal

    def committed(self, **kwargs):

        journal = self.writing(**kwargs)

        journal.transition("starting")

        journal.transition("verifying")

        journal.transition("committed")

        return journal

    def detached(self, journal):

        directory = journal.directory

        target = self.root / (
            ".config-cleanup-"
            + directory.name.removeprefix(
                ".config-transaction-"
            )
        )

        directory.rename(target)

        return target

    def preview(self):

        return RECOVERY["preview"](
            self.root
        )

    def cleanup(self):

        return RECOVERY["cleanup_only"](
            self.root
        )

    def test_clean_root(self):

        result = self.preview()

        self.assertEqual(
            result["status"],
            "clean",
        )

        self.assertEqual(
            result["records"], []
        )

    def test_prepared_has_no_live_mutations(self):

        self.create()

        result = self.preview()

        self.assertEqual(
            result["status"],
            "recovery-required",
        )

        plan = result["restoration"]

        self.assertFalse(plan["stop_core"])

        self.assertFalse(plan["stop_gateway"])

        self.assertEqual(
            plan["restore_files"], []
        )

    def test_prepared_snapshot_not_restored(self):

        journal = self.create()

        self.capture(journal)

        self.assertEqual(
            self.preview()[
                "restoration"
            ]["restore_files"],
            [],
        )

    def test_full_stopping_preserves_writeback(self):

        journal = self.create(
            kind="full"
        )

        self.capture(journal)

        journal.transition("stopping")

        plan = self.preview()["restoration"]

        self.assertTrue(plan["stop_core"])
        self.assertTrue(plan["stop_gateway"])

        self.assertEqual(
            plan["restore_files"], []
        )

    def test_full_writing_restores_both_files(self):

        self.writing(kind="full")

        plan = self.preview()["restoration"]

        self.assertEqual(
            plan["restore_files"],
            [
                "gateway.json",
                "settings.json",
            ],
        )

        self.assertTrue(plan["start_core"])
        self.assertTrue(plan["start_gateway"])

    def test_gateway_only_preserves_core(self):

        self.writing()

        plan = self.preview()["restoration"]

        self.assertFalse(plan["stop_core"])

        self.assertTrue(plan["preserve_core"])

        self.assertTrue(plan["stop_gateway"])

        self.assertEqual(
            plan["restore_files"],
            ["gateway.json"],
        )

    def test_write_only_preserves_both_services(self):

        self.writing(kind="write-only")

        plan = self.preview()["restoration"]

        self.assertTrue(plan["preserve_core"])

        self.assertTrue(plan["preserve_gateway"])

        self.assertFalse(plan["stop_core"])

        self.assertFalse(plan["stop_gateway"])

        self.assertEqual(
            plan["restore_files"],
            ["gateway.json"],
        )

    def test_original_stopped_states_preserved(self):

        self.writing(
            kind="full",
            core=False,
            gateway=False,
        )

        plan = self.preview()["restoration"]

        self.assertFalse(plan["start_core"])

        self.assertFalse(plan["start_gateway"])

    def test_starting_recovery(self):

        journal = self.writing()

        journal.transition("starting")

        result = self.preview()

        self.assertEqual(
            result["restoration"][
                "restore_files"
            ],
            ["gateway.json"],
        )

    def test_verifying_recovery(self):

        journal = self.writing()

        journal.transition("starting")

        journal.transition("verifying")

        self.assertEqual(
            self.preview()["status"],
            "recovery-required",
        )

    def test_rolling_back_recovery(self):

        journal = self.writing()

        journal.transition("rolling_back")

        self.assertEqual(
            self.preview()["restoration"][
                "restore_files"
            ],
            ["gateway.json"],
        )

    def test_missing_gateway_snapshot(self):

        journal = self.create()

        journal.record_snapshot(
            "gateway.json",
            exists=False,
        )

        journal.transition("writing")

        plan = self.preview()["restoration"]

        self.assertEqual(
            plan["restore_files"],
            ["gateway.json"],
        )

    def test_committed_cleanup_only(self):

        journal = self.committed()

        result = self.preview()

        self.assertEqual(
            result["status"],
            "cleanup-required",
        )

        self.assertIsNone(
            result["restoration"]
        )

        self.assertEqual(
            result["cleanup"],
            [journal.directory.name],
        )

    def test_rolled_back_cleanup_only(self):

        journal = self.writing()

        journal.transition("rolling_back")

        journal.transition("rolled_back")

        self.assertEqual(
            self.preview()["status"],
            "cleanup-required",
        )

    def test_multiple_active_transactions_blocked(self):

        self.create("first")

        self.create("second")

        result = self.preview()

        self.assertEqual(
            result["status"], "blocked"
        )

        self.assertEqual(
            result["reason"],
            "multiple-incomplete-transactions",
        )

    def test_legacy_directory_blocked(self):

        path = self.root / (
            ".config-transaction-legacy"
        )

        path.mkdir(mode=0o700)

        (path / "recovery.json").write_text("{}")

        self.assertEqual(
            self.preview()["status"],
            "blocked",
        )

    def test_corrupted_snapshot_blocks_recovery(self):

        journal = self.writing()

        (
            journal.directory
            / "gateway.json"
        ).write_bytes(b"corrupt")

        self.assertEqual(
            self.preview()["status"],
            "blocked",
        )

    def test_symlink_record_rejected(self):

        path = self.root / (
            ".config-transaction-link"
        )

        path.symlink_to(self.live)

        self.assertEqual(
            self.preview()["status"],
            "blocked",
        )

    def test_insecure_record_permissions(self):

        journal = self.create()

        journal.directory.chmod(0o755)

        self.assertEqual(
            self.preview()["status"],
            "blocked",
        )

    def test_preview_does_not_modify_files(self):

        journal = self.writing()

        path = journal.directory / "journal.json"

        before = path.read_bytes()

        snapshot = self.gateway.read_bytes()

        self.preview()

        self.assertEqual(
            path.read_bytes(), before
        )

        self.assertEqual(
            self.gateway.read_bytes(),
            snapshot,
        )

    def test_cleanup_terminal_transaction(self):

        journal = self.committed()

        result = self.cleanup()

        self.assertEqual(
            result["status"], "clean"
        )

        self.assertFalse(
            journal.directory.exists()
        )

    def test_cleanup_does_not_restore_live_configuration(self):

        self.committed()

        updated = b'{"debug":true}\n'

        self.gateway.write_bytes(updated)

        self.cleanup()

        self.assertEqual(
            self.gateway.read_bytes(),
            updated,
        )

    def test_cleanup_is_idempotent(self):

        self.committed()

        self.cleanup()

        result = self.cleanup()

        self.assertEqual(
            result["cleaned"], []
        )

    def test_cleanup_active_transaction_refused(self):

        journal = self.writing()

        with self.assertRaises(ERROR):

            self.cleanup()

        self.assertTrue(
            journal.directory.exists()
        )

    def test_cleanup_blocked_if_any_manual_record(self):

        journal = self.committed()

        legacy = self.root / (
            ".config-transaction-legacy"
        )

        legacy.mkdir(mode=0o700)

        with self.assertRaises(ERROR):

            self.cleanup()

        self.assertTrue(
            journal.directory.exists()
        )

        self.assertTrue(
            legacy.exists()
        )

    def test_detached_terminal_record(self):

        path = self.detached(
            self.committed()
        )

        result = self.preview()

        self.assertEqual(
            result["status"],
            "cleanup-required",
        )

        self.assertIn(
            path.name,
            result["cleanup"],
        )

        self.cleanup()

        self.assertFalse(
            path.exists()
        )

    def test_detached_active_record_blocked(self):

        path = self.detached(
            self.writing()
        )

        self.assertEqual(
            self.preview()["status"],
            "blocked",
        )

        self.assertTrue(path.exists())

    def test_detached_missing_journal_preserved(self):

        path = self.detached(
            self.committed()
        )

        (path / "journal.json").unlink()

        result = self.preview()

        self.assertEqual(
            result["status"],
            "blocked",
        )

        self.assertTrue(
            (path / "gateway.json").exists()
        )

    def test_empty_detached_directory_removed(self):

        path = self.root / (
            ".config-cleanup-empty"
        )

        path.mkdir(mode=0o700)

        self.cleanup()

        self.assertFalse(
            path.exists()
        )

    def test_detached_symlink_rejected(self):

        path = self.detached(
            self.committed()
        )

        (path / "unexpected").symlink_to(
            self.settings
        )

        self.assertEqual(
            self.preview()["status"],
            "blocked",
        )

    def test_detached_hardlink_rejected(self):

        path = self.detached(
            self.committed()
        )

        os.link(
            path / "gateway.json",
            self.root / "outside",
        )

        self.assertEqual(
            self.preview()["status"],
            "blocked",
        )

    def test_detached_unknown_file_rejected(self):

        path = self.detached(
            self.committed()
        )

        item = path / "unexpected"

        item.write_bytes(b"unknown")

        item.chmod(0o600)

        self.assertEqual(
            self.preview()["status"],
            "blocked",
        )

    def test_cleanup_failure_keeps_terminal_evidence(self):

        path = self.detached(
            self.committed()
        )

        original = Path.unlink

        def injected(target, *args, **kwargs):

            if target.name == "gateway.json":

                raise OSError(
                    "Injected cleanup failure"
                )

            return original(
                target,
                *args,
                **kwargs,
            )

        with patch.object(
            Path,
            "unlink",
            injected,
        ):

            with self.assertRaises(OSError):

                self.cleanup()

        self.assertTrue(
            (path / "journal.json").is_file()
        )

        self.assertEqual(
            self.preview()["status"],
            "cleanup-required",
        )

        self.cleanup()

        self.assertFalse(
            path.exists()
        )

    def test_cleanup_collision_rejected(self):

        journal = self.committed()

        path = self.root / (
            ".config-cleanup-test"
        )

        path.mkdir(mode=0o700)

        # Direct terminal cleanup must not overwrite
        # an existing detached record.

        with patch(
            "os.rename",
            side_effect=OSError(
                "Injected rename failure"
            ),
        ):

            with self.assertRaises(
                (ERROR, OSError)
            ):

                self.cleanup()

        self.assertTrue(
            journal.directory.exists()
        )

    def test_preview_excludes_snapshot_contents(self):

        journal = self.create()

        secret = b"test-secret-not-for-output"

        path = journal.directory / "gateway.json"

        path.write_bytes(secret)

        path.chmod(0o600)

        journal.record_snapshot("gateway.json")

        serialized = json.dumps(
            self.preview()
        )

        self.assertNotIn(
            secret.decode(),
            serialized,
        )


if __name__ == "__main__":

    unittest.main(verbosity=2)
