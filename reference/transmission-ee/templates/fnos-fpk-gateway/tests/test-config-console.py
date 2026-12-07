#!/usr/bin/env python3

import copy
import json
import runpy
import unittest

from pathlib import Path
from unittest.mock import Mock


MODULE = Path(__file__).resolve().parents[1]
ROOT = MODULE.parents[1]
BIN = ROOT / "package/transmission-ee/app/bin"

CONSOLE = runpy.run_path(
    str(BIN / "config-console.py")
)

ERROR = CONSOLE["ConsoleError"]

EXECUTE = CONSOLE["execute"]

TOKEN = "A" * 43


class ConsoleTests(unittest.TestCase):

    def setUp(self):

        self.request = {
            "operation": "preview",
            "request": {},
            "gateway_request": {
                "migrate": True,
            },
        }

        self.preview = {
            "ok": True,
            "result": {
                "transaction": "write-only",
                "confirmation_required": True,
                "confirmation": TOKEN,
                "core_changed_keys": [],
                "actions": {
                    "write_core": False,
                    "write_gateway": True,
                    "restart_core": False,
                    "restart_gateway": False,
                },
                "gateway": {
                    "source_version": 1,
                    "target_version": 2,
                    "migration_required": True,
                    "changed_fields": [
                        "schema_version",
                        "address_management",
                    ],
                    "origin_changes": {
                        "added": [],
                        "removed": [],
                    },
                    "write_required": True,
                    "restart_required": False,
                },
            },
        }

        self.committed = {
            "ok": True,
            "result": {
                "status": "committed",
                "transaction": "write-only",
            },
        }

        self.invoke = Mock(
            side_effect=[
                self.preview,
                self.committed,
            ]
        )

        self.confirm = Mock(
            return_value="APPLY"
        )

        self.output = Mock()

    def run_console(self):

        return EXECUTE(
            self.request,
            self.invoke,
            self.confirm,
            self.output,
        )

    def test_confirmed_transaction(self):

        self.assertEqual(
            self.run_console(),
            "committed",
        )

        self.assertEqual(
            self.invoke.call_count, 2
        )

        self.confirm.assert_called_once_with()

    def test_cancelled_transaction(self):

        self.confirm.return_value = "cancel"

        self.assertEqual(
            self.run_console(),
            "cancelled",
        )

        self.invoke.assert_called_once()

    def test_empty_confirmation_cancels(self):

        self.confirm.return_value = ""

        self.assertEqual(
            self.run_console(),
            "cancelled",
        )

        self.invoke.assert_called_once()

    def test_lowercase_confirmation_cancels(self):

        self.confirm.return_value = "apply"

        self.assertEqual(
            self.run_console(),
            "cancelled",
        )

        self.invoke.assert_called_once()

    def test_eof_cancels(self):

        self.confirm.side_effect = EOFError

        self.assertEqual(
            self.run_console(),
            "cancelled",
        )

        self.invoke.assert_called_once()

    def test_interrupt_cancels(self):

        self.confirm.side_effect = KeyboardInterrupt

        self.assertEqual(
            self.run_console(),
            "cancelled",
        )

        self.invoke.assert_called_once()

    def test_frozen_request_preserved(self):

        original = copy.deepcopy(
            self.request
        )

        self.run_console()

        actual = self.invoke.call_args_list[1].args[0]

        expected = copy.deepcopy(
            original
        )

        expected["operation"] = "apply"

        expected["confirmation"] = TOKEN

        self.assertEqual(
            actual, expected
        )

        self.assertEqual(
            self.request, original
        )

    def test_external_mutation_does_not_change_apply(self):

        def confirm():

            self.request[
                "gateway_request"
            ]["debug"] = True

            return "APPLY"

        self.confirm.side_effect = confirm

        self.run_console()

        applied = (
            self.invoke.call_args_list[1]
            .args[0]["gateway_request"]
        )

        self.assertEqual(
            applied,
            {"migrate": True},
        )

    def test_noop_requires_no_confirmation(self):

        result = self.preview["result"]

        result["transaction"] = "noop"

        result["confirmation_required"] = False

        result["confirmation"] = None

        for key in result["actions"]:

            result["actions"][key] = False

        self.assertEqual(
            self.run_console(),
            "unchanged",
        )

        self.invoke.assert_called_once()

        self.confirm.assert_not_called()

    def test_presupplied_token_rejected(self):

        self.request["confirmation"] = TOKEN

        with self.assertRaises(ERROR):

            self.run_console()

        self.invoke.assert_not_called()

    def test_direct_apply_rejected(self):

        self.request["operation"] = "apply"

        with self.assertRaises(ERROR):

            self.run_console()

        self.invoke.assert_not_called()

    def test_invalid_token_rejected(self):

        self.preview["result"][
            "confirmation"
        ] = "invalid"

        with self.assertRaises(ERROR):

            self.run_console()

        self.invoke.assert_called_once()

        self.confirm.assert_not_called()

    def test_preview_failure_never_applies(self):

        self.invoke.side_effect = [
            {"ok": False},
        ]

        with self.assertRaises(ERROR):

            self.run_console()

        self.invoke.assert_called_once()

        self.confirm.assert_not_called()

    def test_apply_failure_never_retries(self):

        self.invoke.side_effect = [
            self.preview,
            {"ok": False},
        ]

        with self.assertRaises(ERROR):

            self.run_console()

        self.assertEqual(
            self.invoke.call_count, 2
        )

    def test_apply_timeout_never_retries(self):

        self.invoke.side_effect = [
            self.preview,
            ERROR("Worker timeout"),
        ]

        with self.assertRaises(ERROR):

            self.run_console()

        self.assertEqual(
            self.invoke.call_count, 2
        )

    def test_token_not_displayed(self):

        self.run_console()

        displayed = repr(
            self.output.call_args_list
        )

        self.assertNotIn(
            TOKEN, displayed
        )

    def test_raw_target_not_displayed(self):

        self.preview["result"]["target"] = {
            "rpc-password": "secret-password",
        }

        self.run_console()

        displayed = repr(
            self.output.call_args_list
        )

        self.assertNotIn(
            "secret-password",
            displayed,
        )

    def test_unsafe_terminal_text_rejected(self):

        self.preview["result"][
            "gateway"
        ]["changed_fields"] = [
            "\x1b[31munsafe"
        ]

        with self.assertRaises(ERROR):

            self.run_console()

        self.confirm.assert_not_called()

    def test_nonboolean_action_rejected(self):

        self.preview["result"][
            "actions"
        ]["write_gateway"] = "true"

        with self.assertRaises(ERROR):

            self.run_console()

        self.confirm.assert_not_called()

    def test_invalid_transaction_rejected(self):

        self.preview["result"][
            "transaction"
        ] = "unknown"

        with self.assertRaises(ERROR):

            self.run_console()

        self.confirm.assert_not_called()

    def test_duplicate_json_property_rejected(self):

        with self.assertRaises(ERROR):

            CONSOLE["strict_json"](
                b'{"operation":"preview","operation":"apply"}',
                65536,
            )

    def test_nonfinite_json_rejected(self):

        with self.assertRaises(ERROR):

            CONSOLE["strict_json"](
                b'{"value":NaN}',
                65536,
            )

    def test_oversized_json_rejected(self):

        with self.assertRaises(ERROR):

            CONSOLE["strict_json"](
                b" " * 65537,
                65536,
            )

    def test_environment_isolation(self):

        env = CONSOLE["worker_environment"]({
            "TRIM_APPDEST": "/tmp/app",
            "TRIM_PKGVAR": "/tmp/var",
            "TRIM_DATA_SHARE_PATHS": "/tmp/downloads",
            "PYTHONPATH": "/unsafe",
            "LD_PRELOAD": "/unsafe.so",
            "wizard_rpc_password": "historical",
            "PATH": "/unsafe",
        })

        self.assertNotIn(
            "PYTHONPATH", env
        )

        self.assertNotIn(
            "LD_PRELOAD", env
        )

        self.assertNotIn(
            "wizard_rpc_password", env
        )

        self.assertNotEqual(
            env["PATH"], "/unsafe"
        )

        self.assertEqual(
            env["TRIM_DATA_SHARE_PATHS"],
            "/tmp/downloads",
        )

    def test_missing_runtime_rejected(self):

        with self.assertRaises(ERROR):

            CONSOLE["worker_environment"]({})


class ConsoleAuthorizationIntegrationTests(
    unittest.TestCase
):

    def setUp(self):

        fixtures = runpy.run_path(
            str(
                MODULE / "tests"
                / "test-config-authorized-transaction.py"
            )
        )

        self.fixture = fixtures[
            "AuthorizedTransactionTests"
        ]("test_preview_read_only")

        self.addCleanup(
            self.fixture.doCleanups
        )

        self.fixture.setUp()

        self.tx = self.fixture.tx

        self.coordinator = (
            self.fixture.coordinator
        )

        self.worker = runpy.run_path(
            str(BIN / "config-worker.py")
        )

        self.adapter = runpy.run_path(
            str(BIN / "wizard-input-v3.py")
        )

        self.allowed = self.worker[
            "native_fields"
        ](BIN)

        self.before_core = (
            self.tx.settings.read_bytes()
        )

        self.before_gateway = (
            self.tx.gateway.read_bytes()
        )

    def invoke(self, request):

        return self.worker["dispatch"](
            request,
            self.coordinator,
            self.allowed,
        )

    def request(self):

        return self.adapter["build_preview"]({
            "wizard_v3_gateway_migration":
                "migrate",
            "wizard_v3_gateway_host":
                "invalid-historical-value",
            "wizard_rpc_password":
                "historical-password",
        })

    def test_real_authorization_cancel(self):

        result = EXECUTE(
            self.request(),
            self.invoke,
            lambda: "",
            lambda text: None,
        )

        self.assertEqual(
            result, "cancelled"
        )

        self.assertEqual(
            self.tx.settings.read_bytes(),
            self.before_core,
        )

        self.assertEqual(
            self.tx.gateway.read_bytes(),
            self.before_gateway,
        )

    def test_real_authorization_commit(self):

        result = EXECUTE(
            self.request(),
            self.invoke,
            lambda: "APPLY",
            lambda text: None,
        )

        self.assertEqual(
            result, "committed"
        )

        current = json.loads(
            self.tx.gateway.read_text()
        )

        self.assertEqual(
            current["schema_version"], 2
        )

        self.assertEqual(
            self.tx.settings.read_bytes(),
            self.before_core,
        )

    def test_configuration_changed_during_confirmation(self):

        def confirm():

            self.tx.gateway.write_bytes(
                self.before_gateway + b"\n"
            )

            return "APPLY"

        with self.assertRaises(ValueError):

            EXECUTE(
                self.request(),
                self.invoke,
                confirm,
                lambda text: None,
            )

        self.assertEqual(
            self.tx.gateway.read_bytes(),
            self.before_gateway + b"\n",
        )

        self.assertEqual(
            self.tx.settings.read_bytes(),
            self.before_core,
        )


if __name__ == "__main__":

    unittest.main(verbosity=2)
