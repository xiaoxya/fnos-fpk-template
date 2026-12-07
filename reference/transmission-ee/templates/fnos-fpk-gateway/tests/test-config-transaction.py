#!/usr/bin/env python3

import json
import runpy
import tempfile
import unittest

from pathlib import Path
from unittest.mock import Mock

MODULE = Path(__file__).resolve().parents[1]
ROOT = MODULE.parents[1]

BIN = ROOT / "package/transmission-ee/app/bin"

module = runpy.run_path(
    str(BIN / "config-transaction.py")
)

Transaction = module["Transaction"]
TransactionError = module["TransactionError"]


class TransactionTests(unittest.TestCase):

    def setUp(self):

        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name)

        config = self.root / "config"
        config.mkdir()

        self.tx = Transaction(
            self.root, BIN
        )

        self.old_core = {
            "rpc-port": 9091,
            "rpc-authentication-required": True,
            "rpc-password": "test-original-password",
        }

        self.tx.settings.write_text(
            json.dumps(self.old_core)
        )

        self.old_gateway = {
            "enabled": True,
            "allow_http": False,
            "public_origins": [
                "https://nas.example.test",
            ],
            "debug": False,
        }

        self.tx.gateway.write_text(
            json.dumps(self.old_gateway)
        )

        self.original_core = (
            self.tx.settings.read_bytes()
        )

        self.original_gateway = (
            self.tx.gateway.read_bytes()
        )

        self.calls = []

        self.core_running = True
        self.gateway_running = True

        self.fail_gateway_start = 0
        self.fail_core_start = 0

        self.tx.run = Mock(
            side_effect=self.mock_run
        )

        self.tx.core_running = Mock(
            side_effect=lambda: self.core_running
        )

        self.tx.gateway_running = Mock(
            side_effect=lambda: self.gateway_running
        )

        self.tx.check_gateway = Mock()

    def mock_run(self, command, capture=False):

        args = [
            str(value) for value in command
        ]

        name = Path(args[0]).name

        action = args[-1]

        self.calls.append(
            (name, action)
        )

        if action == "core-stop":

            self.core_running = False

        elif action == "core-start":

            if self.fail_core_start:

                self.fail_core_start -= 1

                raise TransactionError(
                    "Injected core failure"
                )

            self.core_running = True

        elif name == "gateway-control":

            if action == "stop":

                self.gateway_running = False

            elif action == "start":

                if self.fail_gateway_start:

                    self.fail_gateway_start -= 1

                    raise TransactionError(
                        "Injected gateway failure"
                    )

                self.gateway_running = True

        elif action == "apply":

            new = dict(self.old_core)

            new["rpc-port"] = 19091

            self.tx.settings.write_text(
                json.dumps(new)
            )

        return ""

    def set_plan(self, kind):

        cfg = dict(self.old_gateway)

        cfg["debug"] = True

        target = self.tx.gateway_manager[
            "to_standard"
        ](
            cfg,
            19091 if kind == "full" else 9091,
        )

        data = {
            "transaction": kind,
            "core": {
                "rpc_port": (
                    19091
                    if kind == "full"
                    else 9091
                ),
            },
            "gateway": {
                "target": target,
            },
            "actions": {
                "write_core": kind == "full",
                "write_gateway": kind != "noop",
                "restart_core": kind == "full",
                "restart_gateway": kind in (
                    "full", "gateway-only"
                ),
            },
        }

        self.tx.planner["create_plan"] = (
            Mock(return_value=data)
        )

    def assert_no_recovery_directory(self):

        self.assertFalse(
            list(self.root.glob(
                ".config-transaction-*"
            ))
        )

    def test_noop(self):

        self.set_plan("noop")

        self.tx.apply()

        self.assertEqual(self.calls, [])

        self.assertEqual(
            self.tx.settings.read_bytes(),
            self.original_core,
        )

        self.assertEqual(
            self.tx.gateway.read_bytes(),
            self.original_gateway,
        )

    def test_write_only(self):

        self.set_plan("write-only")

        self.tx.apply()

        self.assertEqual(self.calls, [])

        self.assertEqual(
            self.tx.settings.read_bytes(),
            self.original_core,
        )

        self.assertEqual(
            json.loads(
                self.tx.gateway.read_text()
            )["schema_version"], 1
        )

    def test_gateway_only(self):

        self.set_plan("gateway-only")

        self.tx.apply()

        self.assertTrue(self.core_running)

        self.assertEqual(
            self.calls,
            [
                ("gateway-control", "stop"),
                ("gateway-control", "start"),
            ],
        )

        self.assertEqual(
            self.tx.settings.read_bytes(),
            self.original_core,
        )

        self.assert_no_recovery_directory()

    def test_gateway_failure_rollback(self):

        self.set_plan("gateway-only")

        self.fail_gateway_start = 1

        with self.assertRaises(TransactionError):

            self.tx.apply()

        self.assertTrue(self.core_running)
        self.assertTrue(self.gateway_running)

        self.assertEqual(
            self.tx.gateway.read_bytes(),
            self.original_gateway,
        )

        self.assertEqual(
            self.tx.settings.read_bytes(),
            self.original_core,
        )

        self.assert_no_recovery_directory()

    def test_full_success(self):

        self.set_plan("full")

        self.tx.apply()

        self.assertTrue(self.core_running)
        self.assertTrue(self.gateway_running)

        self.assertEqual(
            json.loads(
                self.tx.settings.read_text()
            )["rpc-port"],
            19091,
        )

        self.assertEqual(
            json.loads(
                self.tx.gateway.read_text()
            )["upstream"]["port"],
            19091,
        )

    def test_core_failure_rollback(self):

        self.set_plan("full")

        self.fail_core_start = 1

        with self.assertRaises(TransactionError):

            self.tx.apply()

        self.assertTrue(self.core_running)
        self.assertTrue(self.gateway_running)

        self.assertEqual(
            self.tx.settings.read_bytes(),
            self.original_core,
        )

        self.assertEqual(
            self.tx.gateway.read_bytes(),
            self.original_gateway,
        )

    def test_full_gateway_failure_rollback(self):

        self.set_plan("full")

        self.fail_gateway_start = 1

        with self.assertRaises(TransactionError):

            self.tx.apply()

        self.assertEqual(
            self.tx.settings.read_bytes(),
            self.original_core,
        )

        self.assertEqual(
            self.tx.gateway.read_bytes(),
            self.original_gateway,
        )

        self.assertTrue(self.core_running)
        self.assertTrue(self.gateway_running)

    def test_stopped_services_not_started(self):

        self.set_plan("full")

        self.core_running = False
        self.gateway_running = False

        self.tx.apply()

        self.assertFalse(self.core_running)
        self.assertFalse(self.gateway_running)

        self.assertFalse(any(
            action in ("start", "core-start")
            for _, action in self.calls
        ))

    def test_gateway_recovery_from_degraded_state(self):

        self.set_plan("gateway-only")

        self.gateway_running = False

        self.tx.apply()

        self.assertTrue(self.core_running)
        self.assertTrue(self.gateway_running)

    def test_rollback_failure_retains_backup(self):

        self.set_plan("gateway-only")

        self.fail_gateway_start = 2

        with self.assertRaises(TransactionError):

            self.tx.apply()

        backups = list(
            self.root.glob(
                ".config-transaction-*"
            )
        )

        self.assertEqual(len(backups), 1)

        self.assertTrue(
            (backups[0] / "gateway.json").exists()
        )

        self.assertTrue(
            (backups[0] / "recovery.json").exists()
        )

    def test_gateway_missing_rollback(self):

        self.tx.gateway.unlink()

        self.set_plan("gateway-only")

        self.fail_gateway_start = 1

        with self.assertRaises(TransactionError):

            self.tx.apply()

        self.assertFalse(
            self.tx.gateway.exists()
        )

    def test_health_failure_rollback(self):

        self.set_plan("gateway-only")

        self.tx.check_gateway.side_effect = (
            TransactionError(
                "Injected health failure"
            )
        )

        with self.assertRaises(TransactionError):

            self.tx.apply()

        self.assertEqual(
            self.tx.gateway.read_bytes(),
            self.original_gateway,
        )

        self.assertTrue(self.core_running)


if __name__ == "__main__":

    unittest.main(verbosity=2)
