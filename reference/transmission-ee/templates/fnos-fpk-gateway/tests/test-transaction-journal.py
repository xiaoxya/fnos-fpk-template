#!/usr/bin/env python3

import copy
import json
import os
import runpy
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch


MODULE = Path(__file__).resolve().parents[1]

ROOT = MODULE.parents[1]

SOURCE = runpy.run_path(
    str(
        ROOT
        / "package/transmission-ee/app/bin"
        / "transaction-journal.py"
    )
)

Journal = SOURCE["Journal"]

ERROR = SOURCE["JournalError"]


class JournalTests(unittest.TestCase):

    def setUp(self):

        self.temp = tempfile.TemporaryDirectory(
            prefix="rc71-journal-"
        )

        self.addCleanup(
            self.temp.cleanup
        )

        self.root = Path(
            self.temp.name
        )

        self.directory = (
            self.root
            / ".config-transaction-test"
        )

        self.directory.mkdir(
            mode=0o700
        )

    def create(
        self,
        kind="gateway-only",
        core=True,
        gateway=True,
        expected=None,
    ):

        return Journal.create(
            self.directory,
            kind,
            core,
            gateway,
            (
                ["gateway.json"]
                if expected is None
                else expected
            ),
        )

    def snapshot(
        self,
        name="gateway.json",
        content=b'{"debug":false}\n',
    ):

        path = self.directory / name

        path.write_bytes(content)

        path.chmod(0o600)

        return path

    def complete(self):

        journal = self.create()

        self.snapshot()

        journal.record_snapshot(
            "gateway.json"
        )

        journal.transition("stopping")
        journal.transition("writing")
        journal.transition("starting")
        journal.transition("verifying")
        journal.transition("committed")

        return journal

    def rewrite(self, document):

        path = (
            self.directory
            / "journal.json"
        )

        path.write_text(
            json.dumps(document)
        )

        path.chmod(0o600)

    def test_create_prepared(self):

        journal = self.create()

        self.assertEqual(
            journal.phase,
            "prepared",
        )

        self.assertEqual(
            journal.state()["sequence"],
            0,
        )

    def test_original_service_states(self):

        journal = self.create(
            core=True,
            gateway=False,
        )

        reopened = Journal.open(
            self.directory
        )

        self.assertTrue(
            reopened.state()[
                "core_was_running"
            ]
        )

        self.assertFalse(
            reopened.state()[
                "gateway_was_running"
            ]
        )

        self.assertEqual(
            journal.state(),
            reopened.state(),
        )

    def test_private_journal_permissions(self):

        self.create()

        self.assertEqual(
            (
                self.directory
                / "journal.json"
            ).stat().st_mode & 0o777,
            0o600,
        )

    def test_nonempty_directory_rejected(self):

        self.snapshot()

        with self.assertRaises(ERROR):

            self.create()

    def test_full_requires_core_snapshot(self):

        with self.assertRaises(ERROR):

            self.create(kind="full")

    def test_gateway_cannot_snapshot_core(self):

        with self.assertRaises(ERROR):

            self.create(
                expected=["settings.json"]
            )

    def test_duplicate_expected_files_rejected(self):

        with self.assertRaises(ERROR):

            self.create(
                expected=[
                    "gateway.json",
                    "gateway.json",
                ]
            )

    def test_snapshot_hash_recorded(self):

        journal = self.create()

        path = self.snapshot()

        journal.record_snapshot(
            "gateway.json"
        )

        record = journal.state()[
            "snapshots"
        ]["gateway.json"]

        self.assertEqual(
            record["sha256"],
            SOURCE["digest"](
                path.read_bytes()
            ),
        )

    def test_missing_gateway_supported(self):

        journal = self.create()

        journal.record_snapshot(
            "gateway.json",
            exists=False,
        )

        journal.transition("writing")

        self.assertEqual(
            journal.verify_snapshots(True),
            {"gateway.json": None},
        )

    def test_missing_core_rejected(self):

        journal = self.create(
            kind="full",
            expected=["settings.json"],
        )

        with self.assertRaises(ERROR):

            journal.record_snapshot(
                "settings.json",
                exists=False,
            )

    def test_snapshot_not_registered_twice(self):

        journal = self.create()

        self.snapshot()

        journal.record_snapshot(
            "gateway.json"
        )

        with self.assertRaises(ERROR):

            journal.record_snapshot(
                "gateway.json"
            )

    def test_snapshot_tampering_rejected(self):

        journal = self.create()

        path = self.snapshot()

        journal.record_snapshot(
            "gateway.json"
        )

        path.write_bytes(
            b'{"debug":true}\n'
        )

        with self.assertRaises(ERROR):

            journal.verify_snapshots()

    def test_snapshot_symlink_rejected(self):

        journal = self.create()

        outside = self.root / "outside"

        outside.write_bytes(b"data")
        outside.chmod(0o600)

        (self.directory / "gateway.json").symlink_to(
            outside
        )

        with self.assertRaises(
            (ERROR, OSError)
        ):

            journal.record_snapshot(
                "gateway.json"
            )

    def test_snapshot_hardlink_rejected(self):

        journal = self.create()

        path = self.snapshot()

        os.link(
            path,
            self.root / "outside",
        )

        with self.assertRaises(ERROR):

            journal.record_snapshot(
                "gateway.json"
            )

    def test_unsafe_snapshot_permissions(self):

        journal = self.create()

        self.snapshot().chmod(0o644)

        with self.assertRaises(ERROR):

            journal.record_snapshot(
                "gateway.json"
            )

    def test_snapshot_required_before_write(self):

        journal = self.create()

        with self.assertRaises(ERROR):

            journal.transition("writing")

        self.assertEqual(
            journal.phase,
            "prepared",
        )

    def test_full_snapshot_after_stop(self):

        journal = self.create(
            kind="full",
            expected=[
                "settings.json",
                "gateway.json",
            ],
        )

        self.snapshot()

        journal.record_snapshot(
            "gateway.json"
        )

        journal.transition("stopping")

        self.snapshot(
            "settings.json",
            b'{"rpc-port":19091}\n',
        )

        journal.record_snapshot(
            "settings.json"
        )

        journal.transition("writing")

        self.assertEqual(
            set(
                journal.verify_snapshots(
                    True
                )
            ),
            {
                "settings.json",
                "gateway.json",
            },
        )

    def test_committed_is_cleanup_only(self):

        journal = self.complete()

        self.assertEqual(
            journal.recovery_decision(),
            "cleanup-only",
        )

    def test_committed_cannot_rollback(self):

        journal = self.complete()

        with self.assertRaises(ERROR):

            journal.transition(
                "rolling_back"
            )

    def test_committed_snapshot_cleanup_allowed(self):

        journal = self.complete()

        (
            self.directory
            / "gateway.json"
        ).unlink()

        self.assertEqual(
            journal.recovery_decision(),
            "cleanup-only",
        )

    def test_partial_rollback_supported(self):

        journal = self.create(
            kind="full",
            expected=["settings.json"],
        )

        journal.transition("stopping")

        journal.transition("rolling_back")

        journal.transition("rolled_back")

        self.assertEqual(
            journal.recovery_decision(),
            "cleanup-only",
        )

    def test_invalid_phase_jump(self):

        journal = self.create()

        with self.assertRaises(ERROR):

            journal.transition("committed")

    def test_phase_sequence_persisted(self):

        journal = self.create()

        journal.transition("stopping")

        reopened = Journal.open(
            self.directory
        )

        self.assertEqual(
            reopened.phase,
            "stopping",
        )

        self.assertEqual(
            reopened.state()["sequence"],
            1,
        )

    def test_snapshot_registration_closed(self):

        journal = self.create()

        self.snapshot()

        journal.record_snapshot(
            "gateway.json"
        )

        journal.transition("writing")

        with self.assertRaises(ERROR):

            journal.record_snapshot(
                "gateway.json"
            )

    def test_stale_instance_rejected(self):

        first = self.create()

        second = Journal.open(
            self.directory
        )

        first.transition("stopping")

        with self.assertRaises(ERROR):

            second.transition(
                "rolling_back"
            )

    def test_state_is_independent_copy(self):

        journal = self.create()

        external = journal.state()

        external["phase"] = "committed"

        self.assertEqual(
            journal.phase,
            "prepared",
        )

    def test_unknown_schema_rejected(self):

        journal = self.create()

        document = journal.state()

        document["schema_version"] = 99

        self.rewrite(document)

        with self.assertRaises(ERROR):

            Journal.open(self.directory)

    def test_unknown_field_rejected(self):

        journal = self.create()

        document = journal.state()

        document["unexpected"] = True

        self.rewrite(document)

        with self.assertRaises(ERROR):

            Journal.open(self.directory)

    def test_invalid_transaction_identity(self):

        journal = self.create()

        document = journal.state()

        document["transaction_id"] = (
            ".config-transaction-other"
        )

        self.rewrite(document)

        with self.assertRaises(ERROR):

            Journal.open(self.directory)

    def test_boolean_schema_rejected(self):

        journal = self.create()

        document = journal.state()

        document["schema_version"] = True

        self.rewrite(document)

        with self.assertRaises(ERROR):

            Journal.open(self.directory)

    def test_duplicate_json_property(self):

        with self.assertRaises(ERROR):

            SOURCE["strict_json"](
                b'{"phase":"prepared","phase":"committed"}'
            )

    def test_nonfinite_json_rejected(self):

        with self.assertRaises(ERROR):

            SOURCE["strict_json"](
                b'{"number":NaN}'
            )

    def test_symlink_journal_rejected(self):

        self.create()

        path = (
            self.directory
            / "journal.json"
        )

        outside = self.root / "external.json"

        path.rename(outside)
        path.symlink_to(outside)

        with self.assertRaises(
            (ERROR, OSError)
        ):

            Journal.open(self.directory)

    def test_unsafe_directory_permissions(self):

        self.directory.chmod(0o755)

        with self.assertRaises(ERROR):

            self.create()

    def test_inspect_active_transaction(self):

        self.create()

        entries = SOURCE[
            "inspect_pending"
        ](self.root)

        self.assertEqual(
            len(entries),
            1,
        )

        self.assertEqual(
            entries[0]["decision"],
            "recovery-required",
        )

    def test_inspect_legacy_record(self):

        path = (
            self.directory
            / "recovery.json"
        )

        path.write_text("{}")
        path.chmod(0o600)

        entries = SOURCE[
            "inspect_pending"
        ](self.root)

        self.assertEqual(
            entries[0]["decision"],
            "manual-review",
        )

    def test_inspect_terminal_transaction(self):

        self.complete()

        entries = SOURCE[
            "inspect_pending"
        ](self.root)

        self.assertEqual(
            entries[0]["decision"],
            "cleanup-only",
        )

        self.assertFalse(
            SOURCE["recovery_required"](
                self.root
            )
        )

    def test_inspect_corrupted_snapshot(self):

        journal = self.create()

        path = self.snapshot()

        journal.record_snapshot(
            "gateway.json"
        )

        path.write_bytes(b"corrupt")

        entries = SOURCE[
            "inspect_pending"
        ](self.root)

        self.assertEqual(
            entries[0]["decision"],
            "manual-review",
        )

    def test_atomic_write_no_temporary_files(self):

        self.create()

        self.assertEqual(
            {
                item.name
                for item in
                self.directory.iterdir()
            },
            {"journal.json"},
        )

    def test_atomic_rename_failure_preserves_journal(self):

        journal = self.create()

        path = (
            self.directory
            / "journal.json"
        )

        before = path.read_bytes()

        with patch(
            "os.replace",
            side_effect=OSError(
                "simulated rename failure"
            ),
        ):

            with self.assertRaises(OSError):

                journal.transition(
                    "stopping"
                )

        self.assertEqual(
            path.read_bytes(),
            before,
        )

        self.assertEqual(
            journal.phase,
            "prepared",
        )

        self.assertFalse(
            list(
                self.directory.glob(
                    ".journal-*.tmp"
                )
            )
        )

    def test_journal_contains_no_snapshot_contents(self):

        journal = self.create()

        secret = b"private-test-secret-value"

        self.snapshot(
            content=secret
        )

        journal.record_snapshot(
            "gateway.json"
        )

        self.assertNotIn(
            secret,
            (
                self.directory
                / "journal.json"
            ).read_bytes(),
        )


if __name__ == "__main__":

    unittest.main(verbosity=2)
