#!/usr/bin/env python3

import copy
import json
import os
import runpy
import socket
import unittest

from pathlib import Path
from unittest.mock import patch


MODULE = Path(__file__).resolve().parents[1]
ROOT = MODULE.parents[1]
BIN = ROOT / "package/transmission-ee/app/bin"

PLANNER = runpy.run_path(
    str(BIN / "config-planner.py")
)

BRIDGE = runpy.run_path(
    str(BIN / "gateway-planner-v2.py")
)

WRITER = runpy.run_path(
    str(BIN / "gateway-frozen-writer.py")
)

FIXTURES = runpy.run_path(
    str(
        MODULE
        / "tests/test-frozen-transaction.py"
    )
)

ERROR = WRITER["ERROR"]


class UnifiedSchemaV2Tests(unittest.TestCase):

    def setUp(self):

        self.fixture = FIXTURES[
            "FrozenTransactionTests"
        ]("test_noop_no_service_calls")

        self.addCleanup(
            self.fixture.doCleanups
        )

        self.fixture.setUp()

        self.tx = self.fixture.tx

        self.root = self.fixture.fixture.var

        self.core_bytes = (
            self.tx.settings.read_bytes()
        )

        self.gateway_bytes = (
            self.tx.gateway.read_bytes()
        )

        self.source = json.loads(
            self.gateway_bytes
        )

        self.env = dict(
            self.fixture.fixture.env
        )

        self.env = {
            key: value
            for key, value in self.env.items()
            if not key.startswith("wizard_")
        }

    def current(self):

        return json.loads(
            self.tx.gateway.read_text()
        )

    def plan(self, request, **core):

        environment = dict(self.env)

        environment.update(core)

        before_core = (
            self.tx.settings.read_bytes()
        )

        before_gateway = (
            self.tx.gateway.read_bytes()
        )

        with patch.dict(
            os.environ,
            environment,
            clear=True,
        ):

            plan = PLANNER["create_plan"](
                self.root,
                gateway_request=request,
            )

        self.assertEqual(
            self.tx.settings.read_bytes(),
            before_core,
        )

        self.assertEqual(
            self.tx.gateway.read_bytes(),
            before_gateway,
        )

        return plan

    def execute(self, plan):

        with patch.dict(
            os.environ,
            self.env,
            clear=True,
        ):

            self.tx.apply_frozen(plan)

        self.assertEqual(
            self.current(),
            plan["gateway"]["target"],
        )

    def migrate(self):

        plan = self.plan({
            "migrate": True,
        })

        self.assertEqual(
            plan["transaction"],
            "write-only",
        )

        self.execute(plan)

        self.fixture.calls.clear()

        self.tx.run.reset_mock()

        return self.current()

    def test_v1_noop(self):

        plan = self.plan({})

        self.assertEqual(
            plan["transaction"], "noop"
        )

        self.assertEqual(
            plan["gateway"]["target"][
                "schema_version"
            ],
            1,
        )

    def test_explicit_migration_plan(self):

        plan = self.plan({
            "migrate": True,
        })

        self.assertEqual(
            plan["transaction"],
            "write-only",
        )

        self.assertFalse(
            plan["actions"]["write_core"]
        )

        self.assertFalse(
            plan["actions"]["restart_gateway"]
        )

        target = plan["gateway"]["target"]

        self.assertEqual(
            target["schema_version"], 2
        )

        self.assertEqual(
            BRIDGE["COMPAT"][
                "runtime_projection"
            ](target),
            self.source,
        )

    def test_migration_real_file_write(self):

        result = self.migrate()

        self.assertEqual(
            result["schema_version"],
            2,
        )

        self.assertEqual(
            self.tx.settings.read_bytes(),
            self.core_bytes,
        )

        self.assertFalse(
            self.fixture.calls
        )

        self.tx.write_frozen_core.assert_not_called()

        self.assertEqual(
            self.tx.gateway.stat().st_mode
            & 0o777,
            0o600,
        )

    def test_implicit_migration_rejected(self):

        with self.assertRaises(ValueError):

            self.plan({"debug": True})

    def test_v2_noop_after_migration(self):

        self.migrate()

        plan = self.plan({})

        self.assertEqual(
            plan["transaction"], "noop"
        )

    def test_v2_debug_plan(self):

        current = self.migrate()

        plan = self.plan({
            "debug": not current["logging"]["debug"],
        })

        self.assertEqual(
            plan["transaction"],
            "gateway-only",
        )

        self.assertEqual(
            plan["gateway"]["changed_fields"],
            ["logging.debug"],
        )

    def test_v2_debug_frozen_commit(self):

        current = self.migrate()

        plan = self.plan({
            "debug": not current["logging"]["debug"],
        })

        self.execute(plan)

        self.assertEqual(
            self.tx.settings.read_bytes(),
            self.core_bytes,
        )

        self.assertEqual(
            self.fixture.calls,
            [
                ("gateway-control", "stop"),
                ("gateway-control", "start"),
            ],
        )

    def test_v2_private_origin(self):

        self.migrate()

        plan = self.plan({
            "custom": {
                "action": "append",
                "origins": [
                    "https://10.0.0.20:8443",
                ],
            },
        })

        self.execute(plan)

        self.assertIn(
            "https://10.0.0.20:8443",
            self.current()[
                "address_management"
            ]["custom_origins"],
        )

    def test_v2_disabled_address_write_only(self):

        self.migrate()

        disabled = self.plan({
            "service": "disable",
        })

        self.execute(disabled)

        self.fixture.calls.clear()
        self.tx.run.reset_mock()

        plan = self.plan({
            "custom": {
                "action": "append",
                "origins": [
                    "https://extra.example.test",
                ],
            },
        })

        self.assertEqual(
            plan["transaction"],
            "write-only",
        )

        self.execute(plan)

        self.tx.run.assert_not_called()

        self.assertFalse(
            self.current()["gateway"]["enabled"]
        )

    def test_rpc_port_preserves_metadata(self):

        current = self.migrate()

        settings = json.loads(
            self.tx.settings.read_text()
        )

        occupied = {
            settings["rpc-port"],
            settings["peer-port"],
        }

        while True:

            with socket.socket() as sock:

                sock.bind(("127.0.0.1", 0))

                port = sock.getsockname()[1]

            if port not in occupied:

                break

        plan = self.plan(
            {},
            wizard_rpc_port=str(port),
        )

        self.assertEqual(
            plan["transaction"], "full"
        )

        self.assertTrue(
            plan["actions"]["write_gateway"]
        )

        target = plan["gateway"]["target"]

        self.assertEqual(
            target["upstream"]["port"],
            port,
        )

        self.assertEqual(
            target["address_management"],
            current["address_management"],
        )

        self.execute(plan)

        self.assertEqual(
            self.current()["schema_version"],
            2,
        )

    def test_core_performance_preserves_metadata(self):

        current = self.migrate()

        plan = self.plan(
            {},
            wizard_profile="high",
        )

        self.assertEqual(
            plan["transaction"], "full"
        )

        self.assertEqual(
            plan["gateway"]["target"],
            current,
        )

        self.assertFalse(
            plan["actions"]["write_gateway"]
        )

    def test_invalid_metadata_rejected(self):

        self.migrate()

        plan = self.plan({})

        plan["gateway"]["target"][
            "address_management"
        ]["unclassified_origins"].clear()

        with self.assertRaises(ValueError):

            self.tx.validate_frozen_plan(plan)

    def test_invalid_upstream_rejected(self):

        self.migrate()

        plan = self.plan({})

        plan["gateway"]["target"][
            "upstream"
        ]["host"] = "10.0.0.20"

        with self.assertRaises(
            (ValueError, RuntimeError)
        ):

            self.tx.validate_frozen_plan(plan)

    def test_legacy_downgrade_rejected(self):

        legacy_plan = self.plan({
            "migrate": True,
        })

        legacy_plan["gateway"]["target"] = (
            copy.deepcopy(self.source)
        )

        self.migrate()

        before = self.tx.gateway.read_bytes()

        with self.assertRaises(RuntimeError):

            self.tx.apply_frozen(
                legacy_plan
            )

        self.assertEqual(
            self.tx.gateway.read_bytes(),
            before,
        )

        self.tx.run.assert_not_called()

    def test_mixed_legacy_request_rejected(self):

        with self.assertRaises(ValueError):

            self.plan(
                {"migrate": True},
                wizard_gateway_debug="enabled",
            )

    def test_gateway_failure_restores_v1_bytes(self):

        plan = self.plan({
            "migrate": True,
            "debug": not self.source["logging"]["debug"],
        })

        self.assertEqual(
            plan["transaction"],
            "gateway-only",
        )

        self.fixture.fail_gateway_start = 1

        with self.assertRaises(
            self.fixture.Error
        ):

            with patch.dict(
                os.environ,
                self.env,
                clear=True,
            ):

                self.tx.apply_frozen(plan)

        self.assertEqual(
            self.tx.gateway.read_bytes(),
            self.gateway_bytes,
        )

        self.assertEqual(
            self.tx.settings.read_bytes(),
            self.core_bytes,
        )

        self.assertTrue(
            self.fixture.gateway_running
        )

    def test_gateway_failure_restores_v2_metadata(self):

        current = self.migrate()

        before = self.tx.gateway.read_bytes()

        plan = self.plan({
            "debug": not current["logging"]["debug"],
        })

        self.fixture.fail_gateway_start = 1

        with self.assertRaises(
            self.fixture.Error
        ):

            with patch.dict(
                os.environ,
                self.env,
                clear=True,
            ):

                self.tx.apply_frozen(plan)

        self.assertEqual(
            self.tx.gateway.read_bytes(),
            before,
        )

        self.assertEqual(
            self.current(), current
        )

    def test_frozen_writer_stale_snapshot(self):

        plan = self.plan({
            "migrate": True,
        })

        with self.assertRaises(ERROR):

            WRITER["apply_frozen"](
                self.tx.gateway,
                plan["gateway"]["target"],
                b"stale",
            )

        self.assertEqual(
            self.tx.gateway.read_bytes(),
            self.gateway_bytes,
        )

    def test_frozen_writer_rejects_symlink(self):

        plan = self.plan({
            "migrate": True,
        })

        path = self.tx.gateway

        other = path.with_name("original.json")

        path.rename(other)

        path.symlink_to(other)

        with self.assertRaises(
            (ValueError, OSError)
        ):

            WRITER["apply_frozen"](
                path,
                plan["gateway"]["target"],
                self.gateway_bytes,
            )

        self.assertEqual(
            other.read_bytes(),
            self.gateway_bytes,
        )

    def test_frozen_writer_rejects_hardlink(self):

        plan = self.plan({
            "migrate": True,
        })

        path = self.tx.gateway

        os.link(
            path,
            path.with_name("hardlink.json"),
        )

        with self.assertRaises(ERROR):

            WRITER["apply_frozen"](
                path,
                plan["gateway"]["target"],
                self.gateway_bytes,
            )

    def test_frozen_writer_rejects_v1_target(self):

        with self.assertRaises(ERROR):

            WRITER["apply_frozen"](
                self.tx.gateway,
                self.source,
                self.gateway_bytes,
            )

    def test_frozen_writer_noop_preserves_inode(self):

        current = self.migrate()

        before = self.tx.gateway.read_bytes()
        info = self.tx.gateway.stat()

        result = WRITER["apply_frozen"](
            self.tx.gateway,
            current,
            before,
        )

        self.assertFalse(result)

        self.assertEqual(
            self.tx.gateway.stat().st_ino,
            info.st_ino,
        )

        self.assertEqual(
            self.tx.gateway.stat().st_mtime_ns,
            info.st_mtime_ns,
        )

    def test_migration_backup_exact(self):

        self.migrate()

        backups = list(
            self.tx.gateway.parent.glob(
                "gateway-backup-*.json"
            )
        )

        self.assertTrue(backups)

        self.assertTrue(
            any(
                path.read_bytes()
                == self.gateway_bytes
                for path in backups
            )
        )

    def test_transaction_recovery_cleanup(self):

        self.migrate()

        self.assertFalse(
            list(
                self.root.glob(
                    ".config-transaction-*"
                )
            )
        )


    def test_successful_transaction_clears_snapshot_state(self):

        self.migrate()

        self.assertIsNone(self.tx.backup)
        self.assertEqual(self.tx.snapshots, {})

    def test_sequential_transactions_use_fresh_snapshots(self):

        self.migrate()

        for _ in range(3):

            before = self.tx.gateway.read_bytes()

            current = self.current()

            plan = self.plan({
                "debug": not current["logging"]["debug"],
            })

            self.execute(plan)

            self.assertNotEqual(
                self.tx.gateway.read_bytes(), before
            )

            self.assertIsNone(self.tx.backup)
            self.assertEqual(self.tx.snapshots, {})

        self.assertEqual(
            self.tx.settings.read_bytes(),
            self.core_bytes,
        )

        self.assertFalse(list(
            self.root.glob(".config-transaction-*")
        ))

    def test_successful_rollback_clears_snapshot_state(self):

        self.migrate()

        current = self.current()
        before = self.tx.gateway.read_bytes()

        request = {
            "debug": not current["logging"]["debug"],
        }

        plan = self.plan(request)

        self.fixture.fail_gateway_start = 1

        with self.assertRaises(self.fixture.Error):

            with patch.dict(
                os.environ, self.env, clear=True
            ):

                self.tx.apply_frozen(plan)

        self.assertEqual(
            self.tx.gateway.read_bytes(), before
        )

        self.assertEqual(
            self.tx.settings.read_bytes(),
            self.core_bytes,
        )

        self.assertIsNone(self.tx.backup)
        self.assertEqual(self.tx.snapshots, {})

        self.execute(self.plan(request))

    def test_unresolved_backup_blocks_reuse(self):

        self.migrate()

        current = self.current()

        plan = self.plan({
            "debug": not current["logging"]["debug"],
        })

        backup = (
            self.root / ".config-transaction-test-recovery"
        )

        backup.mkdir(mode=0o700)

        saved = backup / "gateway.json"
        before = self.tx.gateway.read_bytes()

        saved.write_bytes(before)

        self.tx.backup = backup
        self.tx.snapshots[self.tx.gateway] = saved

        self.tx.run.reset_mock()

        with self.assertRaises(RuntimeError):

            self.tx.apply_frozen(plan)

        self.tx.run.assert_not_called()

        self.assertEqual(
            self.tx.gateway.read_bytes(), before
        )

        self.assertEqual(self.tx.backup, backup)

        self.assertEqual(
            self.tx.snapshots[self.tx.gateway], saved
        )

        self.assertEqual(saved.read_bytes(), before)

    def test_cleanup_failure_preserves_recovery_state(self):

        from unittest.mock import patch

        self.migrate()

        self.tx.kind = "write-only"
        self.tx.core_before = True
        self.tx.gateway_before = True
        self.tx.expected_files = ["gateway.json"]

        self.tx.begin_backup()

        self.tx.snapshot(self.tx.gateway)

        self.tx.journal_phase("writing")
        self.tx.journal_phase("starting")
        self.tx.journal_phase("verifying")
        self.tx.journal_phase("committed")

        backup = self.tx.backup

        journal = backup / "journal.json"

        snapshot = backup / "gateway.json"

        original_journal = journal.read_bytes()
        original_snapshot = snapshot.read_bytes()

        original_live = self.tx.gateway.read_bytes()

        original_snapshots = dict(
            self.tx.snapshots
        )

        # Failure before directory detachment must
        # preserve the complete terminal journal.

        with patch(
            "os.rename",
            side_effect=OSError(
                "Injected detachment failure"
            ),
        ):

            with self.assertRaisesRegex(
                OSError,
                "Injected detachment failure",
            ):

                self.tx.clean_backup()

        self.assertEqual(
            self.tx.backup,
            backup,
        )

        self.assertEqual(
            self.tx.snapshots,
            original_snapshots,
        )

        self.assertTrue(
            backup.is_dir()
        )

        self.assertEqual(
            journal.read_bytes(),
            original_journal,
        )

        self.assertEqual(
            snapshot.read_bytes(),
            original_snapshot,
        )

        reopened = self.tx.journal_module[
            "Journal"
        ].open(backup)

        self.assertEqual(
            reopened.phase,
            "committed",
        )

        self.assertEqual(
            reopened.recovery_decision(),
            "cleanup-only",
        )

        self.assertEqual(
            self.tx.gateway.read_bytes(),
            original_live,
        )

        # Once the injected failure has been removed,
        # a retry can safely finish terminal cleanup.

        self.tx.clean_backup()

        self.assertIsNone(
            self.tx.backup
        )

        self.assertIsNone(
            self.tx.journal
        )

        self.assertEqual(
            self.tx.snapshots,
            {},
        )

        self.assertFalse(
            backup.exists()
        )

        self.assertEqual(
            self.tx.gateway.read_bytes(),
            original_live,
        )

    def test_detached_cleanup_failure_never_requests_rollback(self):

        from unittest.mock import patch

        self.migrate()

        self.tx.kind = "write-only"
        self.tx.core_before = True
        self.tx.gateway_before = True
        self.tx.expected_files = ["gateway.json"]

        self.tx.begin_backup()

        self.tx.snapshot(self.tx.gateway)

        self.tx.journal_phase("writing")
        self.tx.journal_phase("starting")
        self.tx.journal_phase("verifying")
        self.tx.journal_phase("committed")

        backup = self.tx.backup

        detached = self.root / (
            ".config-cleanup-"
            + backup.name.removeprefix(
                ".config-transaction-"
            )
        )

        original_live = self.tx.gateway.read_bytes()

        from pathlib import Path

        snapshot = backup / "gateway.json"
        journal_path = backup / "journal.json"

        original_snapshot = snapshot.read_bytes()
        original_journal = journal_path.read_bytes()

        target = detached / "gateway.json"
        original_unlink = Path.unlink
        injected = []

        def unlink(path, *args, **kwargs):

            if path == target:

                injected.append(path)

                raise OSError(
                    "Injected detached cleanup failure"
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
                "Injected detached cleanup failure",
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

        self.assertEqual(
            json.loads(original_journal)["phase"],
            "committed",
        )

        self.assertFalse(
            backup.exists()
        )

        self.assertTrue(
            detached.is_dir()
        )

        self.assertTrue(
            (detached / "journal.json").is_file()
        )

        self.assertTrue(
            (detached / "gateway.json").is_file()
        )

        self.assertEqual(
            self.tx.journal_module[
                "inspect_pending"
            ](self.root),
            [],
        )

        self.assertFalse(
            self.tx.journal_module[
                "recovery_required"
            ](self.root)
        )

        self.assertEqual(
            self.tx.gateway.read_bytes(),
            original_live,
        )

    def test_legacy_backup_without_journal_is_not_deleted(self):

        self.migrate()

        directory = self.root / (
            ".config-transaction-legacy-cleanup"
        )

        directory.mkdir(mode=0o700)

        snapshot = directory / "gateway.json"

        snapshot.write_bytes(
            self.tx.gateway.read_bytes()
        )

        snapshot.chmod(0o600)

        original = snapshot.read_bytes()

        self.tx.backup = directory

        self.tx.snapshots = {
            self.tx.gateway: snapshot,
        }

        # A legacy recovery directory without a journal
        # must not be interpreted as a committed transaction.

        with self.assertRaises(FileNotFoundError):

            self.tx.clean_backup()

        self.assertTrue(
            directory.is_dir()
        )

        self.assertEqual(
            snapshot.read_bytes(),
            original,
        )

        self.assertEqual(
            self.tx.backup,
            directory,
        )

        entries = self.tx.journal_module[
            "inspect_pending"
        ](self.root)

        self.assertEqual(
            len(entries),
            1,
        )

        self.assertEqual(
            entries[0]["decision"],
            "manual-review",
        )

    def test_stale_snapshot_without_backup_blocks_reuse(self):

        self.migrate()

        current = self.current()

        plan = self.plan({
            "debug": not current["logging"]["debug"],
        })

        self.tx.snapshots[self.tx.gateway] = (
            self.root / "nonexistent-snapshot/gateway.json"
        )

        self.tx.run.reset_mock()

        with self.assertRaises(RuntimeError):

            self.tx.apply_frozen(plan)

        self.tx.run.assert_not_called()

        self.assertEqual(self.current(), current)
        self.assertIsNone(self.tx.backup)


if __name__ == "__main__":

    unittest.main(verbosity=2)
