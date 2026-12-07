#!/usr/bin/env python3

import hashlib
import os
import runpy
import tempfile
import unittest

from pathlib import Path
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[3]

BIN = ROOT / "package/transmission-ee/app/bin"

TX = runpy.run_path(
    str(BIN / "config-transaction.py")
)

AUTH = runpy.run_path(
    str(BIN / "config-authorized-transaction.py")
)

RECOVERY = runpy.run_path(
    str(BIN / "recovery-executor.py")
)

Transaction = TX["Transaction"]

Journal = RECOVERY["Journal"]

LOCK = AUTH["lifecycle_lock"]


class UnifiedRollbackTests(unittest.TestCase):

    def setUp(self):

        self.temp = tempfile.TemporaryDirectory()

        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name)

        config = self.root / "config"

        config.mkdir(mode=0o700)

        self.tx = Transaction(
            self.root,
            BIN,
        )

        self.old_core = (
            b'{"rpc-port":19091}\n'
        )

        self.old_gateway = (
            b'{"debug":false}\n'
        )

        self.write(
            self.tx.settings,
            self.old_core,
        )

        self.write(
            self.tx.gateway,
            self.old_gateway,
        )

        self.state = {
            "core": True,
            "gateway": True,
        }

        self.calls = []

        self.tx.core_running = Mock(
            side_effect=lambda:
                self.state["core"]
        )

        self.tx.gateway_running = Mock(
            side_effect=lambda:
                self.state["gateway"]
        )

        self.tx.run = Mock(
            side_effect=self.command
        )

    def write(self, path, data):

        path.write_bytes(data)

        path.chmod(0o600)

    def command(self, args, capture=False):

        name = Path(args[0]).name

        action = args[-1]

        self.calls.append(
            (name, action)
        )

        if name == "service-control":

            if action == "core-stop":

                self.state["core"] = False

            elif action == "core-start":

                self.state["core"] = True

        elif name == "gateway-control":

            if action == "stop":

                self.state["gateway"] = False

            elif action == "start":

                self.state["gateway"] = True

        return None

    def begin(self, kind):

        self.tx.kind = kind

        self.tx.core_before = self.state["core"]

        self.tx.gateway_before = (
            self.state["gateway"]
        )

        self.tx.expected_files = (
            [
                "settings.json",
                "gateway.json",
            ]
            if kind == "full"
            else ["gateway.json"]
        )

        self.tx.begin_backup()

    def phase(self):

        return Journal.open(
            self.tx.backup
        ).phase

    def rollback(self):

        with LOCK(self.root) as descriptor:

            self.tx.bind_mutation_lock(
                descriptor
            )

            self.tx.rollback()

            self.assertEqual(
                self.tx.mutation_lock_fd,
                descriptor,
            )

            os.fstat(descriptor)

            self.assertEqual(
                self.phase(),
                "rolled_back",
            )

        self.tx.mutation_lock_fd = None

    def late_gateway(self, kind="gateway-only"):

        self.begin(kind)

        self.tx.snapshot(
            self.tx.gateway
        )

        if kind != "write-only":

            self.tx.journal_phase(
                "stopping"
            )

        self.tx.journal_phase(
            "writing"
        )

        self.write(
            self.tx.gateway,
            b'{"debug":true}\n',
        )

    def test_prepared_does_not_stop_services(self):

        self.begin("full")

        self.tx.snapshot(
            self.tx.gateway
        )

        self.rollback()

        self.assertEqual(
            self.calls,
            [],
        )

        self.assertEqual(
            self.tx.settings.read_bytes(),
            self.old_core,
        )

        self.assertEqual(
            self.tx.gateway.read_bytes(),
            self.old_gateway,
        )

    def test_prepared_incomplete_snapshot_accepted(self):

        self.begin("full")

        self.rollback()

        self.assertEqual(
            self.calls,
            [],
        )

    def test_stopping_preserves_core_writeback(self):

        self.begin("full")

        self.tx.snapshot(
            self.tx.gateway
        )

        self.tx.journal_phase(
            "stopping"
        )

        updated = (
            b'{"rpc-port":19091,"runtime":true}\n'
        )

        self.write(
            self.tx.settings,
            updated,
        )

        self.rollback()

        self.assertEqual(
            self.tx.settings.read_bytes(),
            updated,
        )

        self.assertTrue(
            self.state["core"]
        )

        self.assertTrue(
            self.state["gateway"]
        )

    def test_stopping_with_core_snapshot_preserves_live_file(self):

        self.begin("full")

        self.tx.snapshot(
            self.tx.gateway
        )

        self.tx.journal_phase(
            "stopping"
        )

        self.tx.snapshot(
            self.tx.settings
        )

        updated = (
            b'{"rpc-port":19091,"runtime":true}\n'
        )

        self.write(
            self.tx.settings,
            updated,
        )

        self.rollback()

        self.assertEqual(
            self.tx.settings.read_bytes(),
            updated,
        )

    def test_gateway_only_restores_exact_snapshot(self):

        self.late_gateway()

        self.rollback()

        self.assertEqual(
            self.tx.gateway.read_bytes(),
            self.old_gateway,
        )

        self.assertEqual(
            self.calls,
            [
                ("gateway-control", "stop"),
                ("gateway-control", "start"),
            ],
        )

    def test_write_only_never_restarts_services(self):

        self.late_gateway("write-only")

        self.rollback()

        self.assertEqual(
            self.calls,
            [],
        )

        self.assertEqual(
            self.tx.gateway.read_bytes(),
            self.old_gateway,
        )

    def test_original_stopped_gateway_remains_stopped(self):

        self.state["gateway"] = False

        self.late_gateway()

        self.rollback()

        self.assertEqual(
            self.calls,
            [
                ("gateway-control", "stop"),
            ],
        )

        self.assertFalse(
            self.state["gateway"]
        )

    def test_full_recovery_order(self):

        self.begin("full")

        self.tx.snapshot(
            self.tx.gateway
        )

        self.tx.journal_phase(
            "stopping"
        )

        self.tx.snapshot(
            self.tx.settings
        )

        self.tx.journal_phase(
            "writing"
        )

        self.write(
            self.tx.settings,
            b'{"rpc-port":29091}\n',
        )

        self.write(
            self.tx.gateway,
            b'{"debug":true}\n',
        )

        self.rollback()

        self.assertEqual(
            self.calls,
            [
                ("gateway-control", "stop"),
                ("service-control", "core-stop"),
                ("service-control", "core-start"),
                ("gateway-control", "start"),
            ],
        )

        self.assertEqual(
            self.tx.settings.read_bytes(),
            self.old_core,
        )

        self.assertEqual(
            self.tx.gateway.read_bytes(),
            self.old_gateway,
        )

    def test_corrupt_snapshot_prevents_service_mutation(self):

        self.late_gateway()

        snapshot = (
            self.tx.backup / "gateway.json"
        )

        self.write(
            snapshot,
            b"corrupted\n",
        )

        with LOCK(self.root) as descriptor:

            self.tx.bind_mutation_lock(
                descriptor
            )

            with self.assertRaises(Exception):

                self.tx.rollback()

        self.assertEqual(
            self.calls,
            [],
        )

        self.assertEqual(
            self.phase(),
            "writing",
        )

        self.assertTrue(
            snapshot.exists()
        )

    def test_restored_content_integrity_verified(self):

        self.late_gateway()

        real_restore = self.tx.restore_file

        def corrupt_restore(path, saved):

            real_restore(path, saved)

            self.write(
                path,
                b"incorrect restored content\n",
            )

        self.tx.restore_file = corrupt_restore

        with LOCK(self.root) as descriptor:

            self.tx.bind_mutation_lock(
                descriptor
            )

            with self.assertRaisesRegex(
                Exception,
                "integrity mismatch",
            ):

                self.tx.rollback()

        self.assertEqual(
            self.phase(),
            "rolling_back",
        )

        self.assertNotIn(
            ("gateway-control", "start"),
            self.calls,
        )

        self.assertEqual(
            (
                self.tx.backup / "gateway.json"
            ).read_bytes(),
            self.old_gateway,
        )

    def test_service_start_failure_retains_journal(self):

        self.late_gateway()

        def failing(args, capture=False):

            if args[-1] == "start":

                raise RuntimeError(
                    "Injected start failure"
                )

            return self.command(
                args,
                capture=capture,
            )

        self.tx.run = failing

        with LOCK(self.root) as descriptor:

            self.tx.bind_mutation_lock(
                descriptor
            )

            with self.assertRaisesRegex(
                RuntimeError,
                "Injected start failure",
            ):

                self.tx.rollback()

        self.assertEqual(
            self.phase(),
            "rolling_back",
        )

        self.assertEqual(
            self.tx.gateway.read_bytes(),
            self.old_gateway,
        )

        self.assertTrue(
            (
                self.tx.backup / "gateway.json"
            ).exists()
        )

    def test_durable_sync_precedes_service_restart(self):

        self.late_gateway()

        events = []

        real_sync = (
            self.tx.sync_live_configuration
        )

        def sync():

            events.append("sync")

            real_sync()

        def command(args, capture=False):

            events.append(args[-1])

            return self.command(
                args,
                capture=capture,
            )

        self.tx.sync_live_configuration = sync

        self.tx.run = command

        self.rollback()

        self.assertEqual(
            events,
            [
                "stop",
                "sync",
                "start",
                "sync",
            ],
        )

    def test_terminal_record_cannot_be_rolled_back(self):

        self.late_gateway()

        self.tx.journal_phase(
            "starting"
        )

        self.tx.journal_phase(
            "verifying"
        )

        self.tx.journal_phase(
            "committed"
        )

        with LOCK(self.root) as descriptor:

            self.tx.bind_mutation_lock(
                descriptor
            )

            with self.assertRaisesRegex(
                TX["TransactionError"],
                "Terminal transaction",
            ):

                self.tx.rollback()

        self.assertEqual(
            self.calls,
            [],
        )

        self.assertEqual(
            self.phase(),
            "committed",
        )

    def test_stale_in_memory_journal_rejected(self):

        self.late_gateway()

        journal = Journal.open(
            self.tx.backup
        )

        journal.transition(
            "starting"
        )

        with LOCK(self.root) as descriptor:

            self.tx.bind_mutation_lock(
                descriptor
            )

            with self.assertRaises(
                TX["JournalPersistenceError"]
            ):

                self.tx.rollback()

        self.assertEqual(
            self.calls,
            [],
        )

        self.assertEqual(
            self.phase(),
            "starting",
        )

    def test_closed_descriptor_rejected(self):

        self.late_gateway()

        with LOCK(self.root) as descriptor:

            self.tx.bind_mutation_lock(
                descriptor
            )

        with self.assertRaises(Exception):

            self.tx.rollback()

        self.assertEqual(
            self.calls,
            [],
        )

        self.assertEqual(
            self.phase(),
            "writing",
        )

    def test_terminal_cleanup_after_shared_restore(self):

        self.late_gateway()

        backup = self.tx.backup

        self.rollback()

        self.tx.clean_backup()

        self.assertFalse(
            backup.exists()
        )

        self.assertIsNone(
            self.tx.journal
        )

        self.assertIsNone(
            self.tx.backup
        )

        self.assertEqual(
            self.tx.snapshots,
            {},
        )


if __name__ == "__main__":

    unittest.main(verbosity=2)
