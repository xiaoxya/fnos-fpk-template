#!/usr/bin/env python3

"""Durable transaction journal integration regression.

Tests the actual Transaction methods without starting
production Transmission or Gateway processes.
"""

import ast
import json
import os
import runpy
import tempfile
import unittest

from pathlib import Path
from unittest.mock import Mock, patch


MODULE = Path(__file__).resolve().parents[1]
ROOT = MODULE.parents[1]

BIN = ROOT / "package/transmission-ee/app/bin"

JOURNAL = runpy.run_path(
    str(BIN / "transaction-journal.py")
)

TX = runpy.run_path(
    str(BIN / "config-transaction.py")
)

Journal = JOURNAL["Journal"]

ERROR = JOURNAL["JournalError"]


class JournalIntegrationTests(unittest.TestCase):

    def setUp(self):

        self.temp = tempfile.TemporaryDirectory(
            prefix="rc71-journal-integration-"
        )

        self.addCleanup(
            self.temp.cleanup
        )

        self.root = Path(self.temp.name)

        self.config = self.root / "config"

        self.config.mkdir(mode=0o700)

        self.settings = (
            self.config / "settings.json"
        )

        self.gateway = (
            self.config / "gateway.json"
        )

        self.settings.write_bytes(
            b'{"rpc-port":19091}\n'
        )

        self.gateway.write_bytes(
            b'{"debug":false}\n'
        )

        self.settings.chmod(0o600)
        self.gateway.chmod(0o600)

        self.tx = TX["Transaction"](
            self.root,
            BIN,
        )

        self.tx.kind = "gateway-only"

        self.tx.core_before = True

        self.tx.gateway_before = True

        self.tx.expected_files = [
            "gateway.json"
        ]

    def begin(self):

        self.tx.begin_backup()

        return self.tx.journal

    def prepare_write(self):

        journal = self.begin()

        self.tx.snapshot(self.gateway)

        self.tx.journal_phase("stopping")

        self.tx.journal_phase("writing")

        return journal

    def terminal(self):

        journal = self.prepare_write()

        self.tx.journal_phase("starting")
        self.tx.journal_phase("verifying")
        self.tx.journal_phase("committed")

        return journal

    def test_begin_persists_prepared(self):

        self.begin()

        reopened = Journal.open(
            self.tx.backup
        )

        self.assertEqual(
            reopened.phase,
            "prepared",
        )

        state = reopened.state()

        self.assertTrue(
            state["core_was_running"]
        )

        self.assertTrue(
            state["gateway_was_running"]
        )

    def test_snapshot_and_legacy_manifest_coexist(self):

        self.begin()

        self.tx.snapshot(self.gateway)

        journal = Journal.open(
            self.tx.backup
        )

        self.assertIn(
            "gateway.json",
            journal.state()["snapshots"],
        )

        manifest = json.loads(
            (
                self.tx.backup
                / "recovery.json"
            ).read_text()
        )

        self.assertEqual(
            manifest["files"]["gateway.json"],
            "gateway.json",
        )

        self.assertEqual(
            journal.verify_snapshots()[
                "gateway.json"
            ].read_bytes(),
            self.gateway.read_bytes(),
        )

    def test_full_snapshot_after_core_stop(self):

        self.tx.kind = "full"

        self.tx.expected_files = [
            "settings.json",
            "gateway.json",
        ]

        self.begin()

        self.tx.snapshot(self.gateway)

        self.tx.journal_phase(
            "stopping"
        )

        # Simulate runtime settings writeback
        # during a graceful Core shutdown.

        updated = (
            b'{"rpc-port":19091,"runtime":true}\n'
        )

        self.settings.write_bytes(
            updated
        )

        self.tx.snapshot(self.settings)

        self.tx.journal_phase(
            "writing"
        )

        journal = Journal.open(
            self.tx.backup
        )

        saved = journal.verify_snapshots(
            require_complete=True
        )

        self.assertEqual(
            saved["settings.json"].read_bytes(),
            updated,
        )

    def test_incomplete_snapshot_blocks_write(self):

        self.begin()

        with self.assertRaises(
            TX["JournalPersistenceError"]
        ):

            self.tx.journal_phase(
                "writing"
            )

        self.assertEqual(
            self.tx.journal.phase,
            "prepared",
        )

    def test_snapshot_hash_mismatch_blocks_write(self):

        self.begin()

        self.tx.snapshot(self.gateway)

        (
            self.tx.backup
            / "gateway.json"
        ).write_bytes(b"tampered")

        with self.assertRaises(
            TX["JournalPersistenceError"]
        ):

            self.tx.journal_phase(
                "writing"
            )

    def test_cleanup_requires_terminal_state(self):

        self.prepare_write()

        directory = self.tx.backup

        journal_path = directory / "journal.json"

        snapshot_path = directory / "gateway.json"

        original_journal = journal_path.read_bytes()

        original_snapshot = snapshot_path.read_bytes()

        # runpy.run_path creates an independent exception
        # class for each execution of the journal module.
        # Catch the exact class used by this Transaction.

        runtime_error = self.tx.journal_module[
            "JournalError"
        ]

        with self.assertRaisesRegex(
            runtime_error,
            "Cannot clean an active transaction",
        ):

            self.tx.clean_backup()

        self.assertTrue(
            directory.is_dir()
        )

        self.assertEqual(
            self.tx.backup,
            directory,
        )

        self.assertEqual(
            Journal.open(directory).phase,
            "writing",
        )

        self.assertEqual(
            journal_path.read_bytes(),
            original_journal,
        )

        self.assertEqual(
            snapshot_path.read_bytes(),
            original_snapshot,
        )

        self.assertEqual(
            Journal.open(directory).verify_snapshots(
                require_complete=True
            )["gateway.json"],
            snapshot_path,
        )

    def test_committed_cleanup(self):

        self.terminal()

        directory = self.tx.backup

        self.tx.clean_backup()

        self.assertFalse(
            directory.exists()
        )

        self.assertIsNone(
            self.tx.backup
        )

        self.assertIsNone(
            self.tx.journal
        )

        self.assertEqual(
            self.tx.snapshots, {}
        )

    def test_rolled_back_cleanup(self):

        self.prepare_write()

        self.tx.journal_phase(
            "rolling_back"
        )

        self.tx.restore_file(
            self.gateway,
            self.tx.snapshots[
                self.gateway
            ],
        )

        self.tx.journal_phase(
            "rolled_back"
        )

        self.tx.clean_backup()

        self.assertIsNone(
            self.tx.backup
        )

    def test_terminal_cleanup_failure_is_detached(self):

        self.terminal()

        directory = self.tx.backup

        detached = self.root / (
            ".config-cleanup-"
            + directory.name.removeprefix(
                ".config-transaction-"
            )
        )

        snapshot = directory / "gateway.json"
        journal_path = directory / "journal.json"

        original_snapshot = snapshot.read_bytes()
        original_journal = journal_path.read_bytes()

        target = detached / "gateway.json"
        original_unlink = Path.unlink
        injected = []

        def unlink(path, *args, **kwargs):

            if path == target:

                injected.append(path)

                raise OSError(
                    "Injected cleanup failure"
                )

            return original_unlink(
                path, *args, **kwargs
            )

        with patch.object(
            Path,
            "unlink",
            unlink,
        ):

            with self.assertRaisesRegex(
                OSError,
                "Injected cleanup failure",
            ):

                self.tx.clean_backup()

        self.assertEqual(
            injected,
            [target],
        )

        self.assertEqual(
            target.read_bytes(),
            original_snapshot,
        )

        self.assertEqual(
            (detached / "journal.json").read_bytes(),
            original_journal,
        )

        self.assertFalse(
            directory.exists()
        )

        self.assertTrue(
            detached.is_dir()
        )

        document = json.loads(
            (
                detached
                / "journal.json"
            ).read_text()
        )

        self.assertEqual(
            document["phase"],
            "committed",
        )

        self.assertEqual(
            JOURNAL["inspect_pending"](
                self.root
            ),
            [],
        )

    def test_detachment_failure_retains_terminal_record(self):

        self.terminal()

        directory = self.tx.backup

        with patch(
            "os.rename",
            side_effect=OSError(
                "Injected rename failure"
            ),
        ):

            with self.assertRaises(
                OSError
            ):

                self.tx.clean_backup()

        self.assertTrue(
            directory.is_dir()
        )

        self.assertEqual(
            Journal.open(directory).phase,
            "committed",
        )

    def test_pending_record_blocks_new_transaction(self):

        self.begin()

        another = TX["Transaction"](
            self.root,
            BIN,
        )

        another.run = Mock()

        another.core_running = Mock()
        another.gateway_running = Mock()

        with self.assertRaises(
            TX["JournalPersistenceError"]
        ):

            another._execute({
                "transaction": "noop",
                "actions": {},
            })

        another.run.assert_not_called()

        another.core_running.assert_not_called()
        another.gateway_running.assert_not_called()

    def test_legacy_record_blocks_new_transaction(self):

        directory = (
            self.root
            / ".config-transaction-legacy"
        )

        directory.mkdir(mode=0o700)

        (
            directory / "recovery.json"
        ).write_text("{}")

        with self.assertRaises(ERROR):

            JOURNAL["assert_no_pending"](
                self.root
            )

    def test_committed_record_blocks_until_cleaned(self):

        self.terminal()

        with self.assertRaises(ERROR):

            JOURNAL["assert_no_pending"](
                self.root
            )

        self.tx.clean_backup()

        JOURNAL["assert_no_pending"](
            self.root
        )

    def test_journal_persistence_failure_retained(self):

        journal = self.begin()

        journal.transition = Mock(
            side_effect=OSError(
                "Injected fsync failure"
            )
        )

        with self.assertRaises(
            TX["JournalPersistenceError"]
        ):

            self.tx.journal_phase(
                "stopping"
            )

        self.assertTrue(
            self.tx.backup.is_dir()
        )

        self.assertEqual(
            Journal.open(
                self.tx.backup
            ).phase,
            "prepared",
        )

    def test_restore_file_preserves_original_bytes(self):

        original = self.gateway.read_bytes()

        self.prepare_write()

        self.gateway.write_bytes(
            b'{"debug":true}\n'
        )

        self.tx.restore_file(
            self.gateway,
            self.tx.snapshots[
                self.gateway
            ],
        )

        self.assertEqual(
            self.gateway.read_bytes(),
            original,
        )

        self.assertEqual(
            self.gateway.stat().st_mode
            & 0o777,
            0o600,
        )

    def test_restore_missing_gateway(self):

        self.gateway.unlink()

        self.begin()

        self.tx.snapshot(self.gateway)

        self.tx.journal_phase(
            "writing"
        )

        self.gateway.write_bytes(b"new")

        self.tx.restore_file(
            self.gateway,
            None,
        )

        self.assertFalse(
            self.gateway.exists()
        )

    def test_live_configuration_sync(self):

        self.tx.sync_live_configuration()

        self.assertTrue(
            self.settings.is_file()
        )

        self.assertTrue(
            self.gateway.is_file()
        )

    def test_live_configuration_symlink_rejected(self):

        self.gateway.unlink()

        self.gateway.symlink_to(
            self.settings
        )

        with self.assertRaises(
            TX["JournalPersistenceError"]
        ):

            self.tx.sync_live_configuration()

    def test_new_transaction_allowed_after_cleanup(self):

        self.terminal()

        self.tx.clean_backup()

        self.begin()

        self.assertEqual(
            self.tx.journal.phase,
            "prepared",
        )

    def test_committed_marker_precedes_cleanup(self):

        source = (
            BIN / "config-transaction.py"
        ).read_text()

        tree = ast.parse(source)

        function = next(
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef)
            and node.name == "_execute"
        )

        text = ast.get_source_segment(
            source,
            function,
        )

        self.assertLess(
            text.index(
                'self.journal_phase("committed")'
            ),
            text.rindex(
                "self.clean_backup()"
            ),
        )


if __name__ == "__main__":

    unittest.main(verbosity=2)
