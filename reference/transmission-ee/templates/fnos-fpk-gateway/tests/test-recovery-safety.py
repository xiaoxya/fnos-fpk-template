#!/usr/bin/env python3

import json
import runpy
import tempfile
import unittest

from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]

BIN = ROOT / "package/transmission-ee/app/bin"

R = runpy.run_path(
    str(BIN / "transaction-recovery.py")
)

Journal = R["Journal"]
JournalError = R["JournalError"]
RecoveryError = R["RecoveryError"]


class RecoverySafetyTests(unittest.TestCase):

    def setUp(self):

        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name)

        self.directory = (
            self.root / ".config-transaction-test"
        )

        self.directory.mkdir(mode=0o700)

    def create(self, kind="full"):

        expected = (
            ["settings.json", "gateway.json"]
            if kind == "full"
            else ["gateway.json"]
        )

        return Journal.create(
            self.directory,
            kind,
            True,
            True,
            expected,
        )

    def capture(self, journal, name):

        path = self.directory / name

        path.write_bytes(b'{"test":true}\n')
        path.chmod(0o600)

        journal.record_snapshot(name)

    def late(self, phase="writing"):

        journal = self.create()

        self.capture(journal, "gateway.json")

        journal.transition("stopping")

        self.capture(journal, "settings.json")

        journal.transition("writing")

        if phase in {"starting", "verifying"}:

            journal.transition("starting")

        if phase == "verifying":

            journal.transition("verifying")

        return journal

    def rewrite(self, document):

        path = self.directory / "journal.json"

        path.write_text(json.dumps(document))
        path.chmod(0o600)

    def reopen(self):

        return Journal.open(self.directory)

    def plan(self):

        return R["restoration_plan"](
            self.reopen()
        )

    def test_prepared_rollback_preserves_services(self):

        journal = self.create()

        self.capture(journal, "gateway.json")

        journal.transition("rolling_back")

        plan = self.plan()

        self.assertEqual(
            plan["restore_files"], []
        )

        self.assertFalse(plan["stop_core"])
        self.assertFalse(plan["stop_gateway"])

    def test_stopping_rollback_preserves_writeback(self):

        journal = self.create()

        self.capture(journal, "gateway.json")

        journal.transition("stopping")

        journal.transition("rolling_back")

        plan = self.plan()

        self.assertEqual(
            plan["restore_files"], []
        )

        self.assertTrue(plan["start_core"])
        self.assertTrue(plan["start_gateway"])

    def test_stopping_with_complete_snapshots(self):

        journal = self.create()

        self.capture(journal, "gateway.json")

        journal.transition("stopping")

        self.capture(journal, "settings.json")

        journal.transition("rolling_back")

        self.assertEqual(
            self.plan()["restore_files"], []
        )

    def test_writing_rollback_restores_both_files(self):

        journal = self.late()

        journal.transition("rolling_back")

        self.assertEqual(
            self.plan()["restore_files"],
            ["gateway.json", "settings.json"],
        )

    def test_starting_rollback_source(self):

        journal = self.late("starting")

        journal.transition("rolling_back")

        self.assertEqual(
            self.reopen().state()["rollback_from"],
            "starting",
        )

    def test_verifying_rollback_source(self):

        journal = self.late("verifying")

        journal.transition("rolling_back")

        self.assertEqual(
            self.reopen().state()["rollback_from"],
            "verifying",
        )

    def test_rollback_source_survives_reopen(self):

        journal = self.late()

        journal.transition("rolling_back")

        self.assertEqual(
            self.reopen().state()["rollback_from"],
            "writing",
        )

    def test_source_preserved_in_terminal_state(self):

        journal = self.late()

        journal.transition("rolling_back")

        journal.transition("rolled_back")

        self.assertEqual(
            self.reopen().state()["rollback_from"],
            "writing",
        )

        self.assertEqual(
            self.reopen().recovery_decision(),
            "cleanup-only",
        )

    def test_unknown_historical_rollback_blocked(self):

        journal = self.create()

        journal.transition("rolling_back")

        document = journal.state()

        document.pop("rollback_from")

        self.rewrite(document)

        result = R["preview"](self.root)

        self.assertEqual(
            result["status"],
            "blocked",
        )

        self.assertEqual(
            result["records"][0]["reason"],
            "unknown-rollback-source",
        )

    def test_unknown_source_cannot_restore(self):

        journal = self.create()

        journal.transition("rolling_back")

        document = journal.state()

        document.pop("rollback_from")

        self.rewrite(document)

        with self.assertRaises(RecoveryError):

            self.plan()

    def test_invalid_source_rejected(self):

        journal = self.create()

        journal.transition("rolling_back")

        document = journal.state()

        document["rollback_from"] = "committed"

        self.rewrite(document)

        with self.assertRaises(JournalError):

            self.reopen()

    def test_source_on_prepared_rejected(self):

        journal = self.create()

        document = journal.state()

        document["rollback_from"] = "writing"

        self.rewrite(document)

        with self.assertRaises(JournalError):

            self.reopen()

    def test_incomplete_late_rollback_rejected(self):

        journal = self.late()

        journal.transition("rolling_back")

        document = journal.state()

        del document["snapshots"]["settings.json"]

        self.rewrite(document)

        with self.assertRaises(JournalError):

            self.reopen()

    def test_legacy_prepared_remains_readable(self):

        self.create()

        self.assertEqual(
            self.reopen().phase,
            "prepared",
        )

    def test_legacy_terminal_remains_cleanup_only(self):

        journal = self.late()

        journal.transition("starting")
        journal.transition("verifying")
        journal.transition("committed")

        self.assertEqual(
            self.reopen().recovery_decision(),
            "cleanup-only",
        )

    def test_gateway_only_rollback_preserves_core(self):

        journal = self.create(
            kind="gateway-only"
        )

        self.capture(journal, "gateway.json")

        journal.transition("stopping")
        journal.transition("writing")
        journal.transition("rolling_back")

        plan = self.plan()

        self.assertFalse(plan["stop_core"])

        self.assertEqual(
            plan["restore_files"],
            ["gateway.json"],
        )

    def test_write_only_rollback_preserves_services(self):

        journal = self.create(
            kind="write-only"
        )

        self.capture(journal, "gateway.json")

        journal.transition("writing")
        journal.transition("rolling_back")

        plan = self.plan()

        self.assertFalse(plan["stop_core"])
        self.assertFalse(plan["stop_gateway"])

        self.assertEqual(
            plan["restore_files"],
            ["gateway.json"],
        )


if __name__ == "__main__":

    unittest.main(verbosity=2)
