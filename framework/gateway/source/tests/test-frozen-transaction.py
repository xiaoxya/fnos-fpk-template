#!/usr/bin/env python3

import copy
import json
import runpy
import socket
import unittest

from pathlib import Path
from unittest.mock import Mock


MODULE = Path(__file__).resolve().parents[1]
ROOT = MODULE.parents[1]

BIN = ROOT / "package/transmission-ee/app/bin"

WRITER = runpy.run_path(
    str(BIN / "core-frozen-writer.py")
)


class FrozenTransactionTests(unittest.TestCase):

    def setUp(self):

        planner_fixture = runpy.run_path(
            str(
                MODULE
                / "tests/test-wizard-planner-v2.py"
            )
        )

        self.fixture = planner_fixture[
            "WizardPlannerV2Tests"
        ]("test_v2_default_submission")

        self.addCleanup(
            self.fixture.doCleanups
        )

        self.fixture.setUp()

        transaction_module = runpy.run_path(
            str(BIN / "config-transaction.py")
        )

        self.Error = transaction_module[
            "TransactionError"
        ]

        self.tx = transaction_module[
            "Transaction"
        ](
            self.fixture.var,
            BIN,
        )

        self.tx.settings.parent.chmod(0o700)

        self.original_core = (
            self.tx.settings.read_bytes()
        )

        self.original_gateway = (
            self.tx.gateway.read_bytes()
        )

        self.calls = []

        self.core_running = True
        self.gateway_running = True

        self.fail_core_start = 0
        self.fail_gateway_start = 0

        self.flush_settings = None

        self.tx.core_running = Mock(
            side_effect=lambda: self.core_running
        )

        self.tx.gateway_running = Mock(
            side_effect=lambda: self.gateway_running
        )

        self.tx.check_gateway = Mock()

        self.tx.run = Mock(
            side_effect=self.mock_run
        )

        self.tx.write_frozen_core = Mock(
            side_effect=self.write_core
        )

        self.tx.planner["create_plan"] = Mock(
            side_effect=AssertionError(
                "Frozen transaction attempted to replan"
            )
        )

    def current(self):

        return json.loads(
            self.tx.settings.read_text()
        )

    def write_current(self, settings):

        self.tx.settings.write_text(
            json.dumps(settings)
        )

        self.tx.settings.chmod(0o600)

    def mock_run(self, command, capture=False):

        name = Path(str(command[0])).name
        action = str(command[-1])

        self.calls.append(
            (name, action)
        )

        if action in ("validate", "apply"):

            raise AssertionError(
                "Frozen transaction called legacy manager"
            )

        if action == "core-stop":

            was_running = self.core_running

            self.core_running = False

            if was_running and self.flush_settings:

                settings = self.current()

                settings.update(
                    self.flush_settings
                )

                self.write_current(settings)

        elif action == "core-start":

            if self.fail_core_start:

                self.fail_core_start -= 1

                raise self.Error(
                    "Injected Core start failure"
                )

            self.core_running = True

        elif name == "gateway-control":

            if action == "stop":

                self.gateway_running = False

            elif action == "start":

                if self.fail_gateway_start:

                    self.fail_gateway_start -= 1

                    raise self.Error(
                        "Injected Gateway start failure"
                    )

                self.gateway_running = True

        return ""

    def write_core(self, plan):

        self.assertFalse(
            self.core_running,
            "Core must be stopped before writing",
        )

        return WRITER["apply_frozen"](
            self.tx.settings,
            plan,
            port_probe=lambda port, udp=False: True,
        )

    def plan(self, kind="full"):

        if kind == "full":

            request = {
                "wizard_v2_performance_action":
                    "modify",
                "wizard_v2_profile":
                    "high",
            }

        elif kind == "gateway-only":

            request = {
                "wizard_v2_gateway_debug":
                    self.fixture.opposite_debug(),
            }

        elif kind == "noop":

            request = {}

        else:

            raise AssertionError(
                "Unsupported test transaction"
            )

        result = self.fixture.execute_plan(
            request
        )

        self.assertEqual(
            result["transaction"], kind
        )

        return result

    def apply(self, plan=None):

        if plan is None:

            plan = self.plan()

        self.tx.apply_frozen(plan)

    def assert_no_service_calls(self):

        self.tx.run.assert_not_called()

        self.tx.write_frozen_core.assert_not_called()

    def assert_original_restored(self):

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

    def test_full_frozen_transaction(self):

        self.apply()

        self.assertEqual(
            self.current()["cache-size-mb"],
            512,
        )

        self.tx.write_frozen_core.assert_called_once()

        self.tx.planner[
            "create_plan"
        ].assert_not_called()

        self.assertTrue(self.core_running)
        self.assertTrue(self.gateway_running)

    def test_noop_no_service_calls(self):

        self.apply(
            self.plan("noop")
        )

        self.assert_no_service_calls()

        self.assertEqual(
            self.tx.settings.read_bytes(),
            self.original_core,
        )

        self.assertEqual(
            self.tx.gateway.read_bytes(),
            self.original_gateway,
        )

    def test_gateway_only_preserves_core(self):

        plan = self.plan("gateway-only")

        self.apply(plan)

        self.tx.write_frozen_core.assert_not_called()

        self.assertFalse(
            any(
                action in (
                    "core-start",
                    "core-stop",
                )
                for _, action in self.calls
            )
        )

        self.assertEqual(
            self.tx.settings.read_bytes(),
            self.original_core,
        )

        actual = json.loads(
            self.tx.gateway.read_text()
        )

        self.assertEqual(
            actual,
            plan["gateway"]["target"],
        )

    def test_write_only_preserves_services(self):

        plan = self.plan("noop")

        plan["transaction"] = "write-only"

        plan["gateway"].update({
            "changed": False,
            "migration_required": True,
            "write_required": True,
            "restart_required": False,
        })

        plan["actions"]["write_gateway"] = True

        self.apply(plan)

        self.assert_no_service_calls()

        self.assertTrue(self.core_running)
        self.assertTrue(self.gateway_running)

    def test_incomplete_patch_rejected(self):

        plan = self.plan()

        plan["core"]["patch_complete"] = False

        with self.assertRaises(ValueError):

            self.apply(plan)

        self.assert_no_service_calls()

    def test_credentials_rejected(self):

        plan = self.plan()

        plan["core"]["credentials_changed"] = True

        with self.assertRaises(ValueError):

            self.apply(plan)

        self.assert_no_service_calls()

    def test_transaction_kind_mismatch(self):

        plan = self.plan()

        plan["transaction"] = "gateway-only"

        with self.assertRaises(self.Error):

            self.apply(plan)

        self.assert_no_service_calls()

    def test_action_mismatch(self):

        plan = self.plan()

        plan["actions"]["restart_core"] = False

        with self.assertRaises(self.Error):

            self.apply(plan)

        self.assert_no_service_calls()

    def test_nonboolean_action_rejected(self):

        plan = self.plan()

        plan["actions"]["write_core"] = 1

        with self.assertRaises(self.Error):

            self.apply(plan)

        self.assert_no_service_calls()

    def test_gateway_rpc_port_mismatch(self):

        plan = self.plan()

        upstream = plan["gateway"]["target"][
            "upstream"
        ]

        upstream["port"] = (
            1024
            if upstream["port"] != 1024
            else 1025
        )

        with self.assertRaises(self.Error):

            self.apply(plan)

        self.assert_no_service_calls()

    def test_gateway_upstream_host_rejected(self):

        plan = self.plan()

        plan["gateway"]["target"][
            "upstream"
        ]["host"] = "192.168.1.20"

        with self.assertRaises(self.Error):

            self.apply(plan)

        self.assert_no_service_calls()

    def test_gateway_authentication_rejected(self):

        plan = self.plan()

        plan["gateway"]["target"][
            "authentication"
        ]["mode"] = "none"

        with self.assertRaises(self.Error):

            self.apply(plan)

        self.assert_no_service_calls()

    def test_runtime_writeback_preserved(self):

        plan = self.plan()

        self.flush_settings = {
            "speed-limit-down": 1234,
            "rpc-password": "{test-runtime-hash}",
        }

        self.apply(plan)

        current = self.current()

        self.assertEqual(
            current["cache-size-mb"], 512
        )

        self.assertEqual(
            current["speed-limit-down"], 1234
        )

        self.assertEqual(
            current["rpc-password"],
            "{test-runtime-hash}",
        )

    def test_writer_failure_rollback(self):

        self.tx.write_frozen_core.side_effect = (
            RuntimeError(
                "Injected writer failure"
            )
        )

        with self.assertRaises(RuntimeError):

            self.apply()

        self.assert_original_restored()

    def test_gateway_failure_rollback(self):

        self.fail_gateway_start = 1

        with self.assertRaises(self.Error):

            self.apply()

        self.assert_original_restored()

    def test_core_failure_rollback(self):

        self.fail_core_start = 1

        with self.assertRaises(self.Error):

            self.apply()

        self.assert_original_restored()

    def test_stopped_services_remain_stopped(self):

        self.core_running = False
        self.gateway_running = False

        self.apply()

        self.assertFalse(self.core_running)
        self.assertFalse(self.gateway_running)

        self.assertFalse(
            any(
                action in ("start", "core-start")
                for _, action in self.calls
            )
        )

    def test_cleanup_failure_does_not_rollback(self):

        self.tx.clean_backup = Mock(
            side_effect=OSError(
                "Injected cleanup failure"
            )
        )

        self.tx.rollback = Mock(
            wraps=self.tx.rollback
        )

        self.apply()

        self.tx.rollback.assert_not_called()

        self.assertEqual(
            self.current()["cache-size-mb"],
            512,
        )

        self.assertTrue(self.core_running)
        self.assertTrue(self.gateway_running)

    def test_original_plan_not_mutated(self):

        plan = self.plan()

        saved = copy.deepcopy(plan)

        self.apply(plan)

        self.assertEqual(
            plan, saved
        )

    def test_stale_core_port_rejected(self):

        plan = self.plan("gateway-only")

        current = self.current()

        current["rpc-port"] = (
            1024
            if current["rpc-port"] != 1024
            else 1025
        )

        self.write_current(current)

        with self.assertRaises(ValueError):

            self.apply(plan)

        self.assert_no_service_calls()

    def test_rpc_port_synchronization(self):

        current = self.current()

        for _ in range(20):

            with socket.socket() as sock:

                sock.bind(("127.0.0.1", 0))

                port = sock.getsockname()[1]

            if port not in (
                current["rpc-port"],
                current["peer-port"],
            ):

                break

        else:

            self.fail("No test port available")

        plan = self.fixture.execute_plan({
            "wizard_v2_network_action":
                "modify",
            "wizard_v2_rpc_port":
                str(port),
        })

        self.assertEqual(
            plan["transaction"], "full"
        )

        self.apply(plan)

        self.assertEqual(
            self.current()["rpc-port"],
            port,
        )

        gateway = json.loads(
            self.tx.gateway.read_text()
        )

        self.assertEqual(
            gateway["upstream"]["port"],
            port,
        )

    def test_conflicting_shutdown_writeback(self):

        plan = self.plan()

        self.flush_settings = {
            "cache-size-mb": 256,
            "speed-limit-down": 4321,
        }

        with self.assertRaises(ValueError):

            self.apply(plan)

        self.assertEqual(
            self.current()["cache-size-mb"],
            256,
        )

        self.assertEqual(
            self.current()["speed-limit-down"],
            4321,
        )

        self.assertTrue(self.core_running)
        self.assertTrue(self.gateway_running)

        self.assertEqual(
            self.tx.gateway.read_bytes(),
            self.original_gateway,
        )


if __name__ == "__main__":

    unittest.main(verbosity=2)
