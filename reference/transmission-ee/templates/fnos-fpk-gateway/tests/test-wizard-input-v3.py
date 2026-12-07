#!/usr/bin/env python3

import copy
import json
import os
import runpy
import subprocess
import sys
import unittest

from pathlib import Path
from unittest.mock import Mock


MODULE = Path(__file__).resolve().parents[1]
ROOT = MODULE.parents[1]

BIN = ROOT / "package/transmission-ee/app/bin"

SCRIPT = BIN / "wizard-input-v3.py"

ADAPTER = runpy.run_path(str(SCRIPT))

BUILD = ADAPTER["build_gateway_request"]
PREVIEW = ADAPTER["build_preview"]

ERROR = ADAPTER["WizardInputError"]

PREFIX = ADAPTER["PREFIX"]


class WizardV3InputTests(unittest.TestCase):

    def source(self, **values):

        return {
            PREFIX + name: value
            for name, value in values.items()
        }

    def build(self, **values):

        source = self.source(**values)

        original = copy.deepcopy(source)

        result = BUILD(source)

        self.assertEqual(
            source,
            original,
        )

        return result

    def test_default_noop(self):

        self.assertEqual(
            BUILD({}),
            {},
        )

    def test_all_default_actions(self):

        source = self.source(
            **ADAPTER["DEFAULTS"]
        )

        self.assertEqual(
            BUILD(source),
            {},
        )

    def test_inactive_historical_values_ignored(self):

        result = self.build(
            host="invalid-address",
            https_port="99999",
            http_port="invalid-port",
            custom_origins="http://invalid.test",
        )

        self.assertEqual(result, {})

    def test_explicit_migration(self):

        self.assertEqual(
            self.build(migration="migrate"),
            {"migrate": True},
        )

    def test_service_enable(self):

        self.assertEqual(
            self.build(service="enable"),
            {"service": "enable"},
        )

    def test_service_disable(self):

        self.assertEqual(
            self.build(service="disable"),
            {"service": "disable"},
        )

    def test_manual_address(self):

        result = self.build(
            address_action="manual",
            host="192.168.100.9",
        )

        self.assertEqual(
            result,
            {
                "lan": {
                    "mode": "manual",
                    "host": "192.168.100.9",
                }
            },
        )

    def test_manual_address_empty(self):

        with self.assertRaises(ERROR):

            self.build(
                address_action="manual",
                host="",
            )

    def test_manual_loopback_rejected(self):

        with self.assertRaises(ERROR):

            self.build(
                address_action="manual",
                host="127.0.0.1",
            )

    def test_auto_uses_trusted_discovery(self):

        discover = Mock(
            return_value="192.168.100.9"
        )

        result = BUILD(
            self.source(
                address_action="auto",
                host="192.168.50.99",
            ),
            discover=discover,
        )

        discover.assert_called_once_with()

        self.assertEqual(
            result["lan"],
            {
                "mode": "auto",
                "host": "192.168.100.9",
            },
        )

    def test_keep_never_discovers(self):

        discover = Mock()

        self.assertEqual(
            BUILD(
                self.source(
                    address_action="keep",
                    host="192.168.50.99",
                ),
                discover=discover,
            ),
            {},
        )

        discover.assert_not_called()

    def test_auto_without_discovery_rejected(self):

        with self.assertRaises(ERROR):

            self.build(
                address_action="auto",
                host="192.168.100.9",
            )

    def test_auto_empty_discovery_rejected(self):

        with self.assertRaises(ERROR):

            BUILD(
                self.source(
                    address_action="auto",
                ),
                discover=lambda: "",
            )

    def test_auto_discovery_failure(self):

        def fail():

            raise OSError("Injected discovery failure")

        with self.assertRaises(ERROR):

            BUILD(
                self.source(
                    address_action="auto",
                ),
                discover=fail,
            )

    def test_https_port_independent(self):

        self.assertEqual(
            self.build(
                https_action="modify",
                https_port="7667",
                http_port="99999",
            ),
            {"https_port": 7667},
        )

    def test_http_port_independent(self):

        self.assertEqual(
            self.build(
                http_port_action="modify",
                http_port="7666",
            ),
            {"http_port": 7666},
        )

    def test_http_disabled_port_memory_request(self):

        self.assertEqual(
            self.build(
                http_policy="disable",
                http_port_action="modify",
                http_port="9666",
            ),
            {
                "allow_http": False,
                "http_port": 9666,
            },
        )

    def test_invalid_port_rejected(self):

        for value in (
            "",
            "0",
            "65536",
            "-1",
            "1.5",
            "abc",
            "８０",
        ):

            with self.subTest(value=value):

                with self.assertRaises(ERROR):

                    self.build(
                        https_action="modify",
                        https_port=value,
                    )

    def test_http_policy_enable(self):

        self.assertEqual(
            self.build(http_policy="enable"),
            {"allow_http": True},
        )

    def test_http_policy_disable(self):

        self.assertEqual(
            self.build(http_policy="disable"),
            {"allow_http": False},
        )

    def test_custom_append(self):

        result = self.build(
            custom_action="append",
            custom_origins=(
                "https://nas.example.test:4443\n"
                "https://10.0.0.20:8443"
            ),
        )

        self.assertEqual(
            result["custom"],
            {
                "action": "append",
                "origins": [
                    "https://nas.example.test:4443",
                    "https://10.0.0.20:8443",
                ],
            },
        )

    def test_custom_replace(self):

        result = self.build(
            custom_action="replace",
            custom_origins=(
                "https://one.example.test,"
                "https://two.example.test"
            ),
        )

        self.assertEqual(
            result["custom"]["action"],
            "replace",
        )

        self.assertEqual(
            len(result["custom"]["origins"]),
            2,
        )

    def test_custom_clear_ignores_history(self):

        self.assertEqual(
            self.build(
                custom_action="clear",
                custom_origins="invalid-history",
            ),
            {
                "custom": {
                    "action": "clear",
                    "origins": [],
                },
            },
        )

    def test_custom_empty_append_rejected(self):

        with self.assertRaises(ERROR):

            self.build(
                custom_action="append",
                custom_origins=" , \n ",
            )

    def test_custom_public_http_rejected(self):

        with self.assertRaises(ERROR):

            self.build(
                custom_action="append",
                custom_origins="http://example.test",
            )

    def test_custom_path_rejected(self):

        with self.assertRaises(ERROR):

            self.build(
                custom_action="append",
                custom_origins="https://example.test/path",
            )

    def test_debug_enable(self):

        self.assertEqual(
            self.build(debug="enable"),
            {"debug": True},
        )

    def test_debug_disable(self):

        self.assertEqual(
            self.build(debug="disable"),
            {"debug": False},
        )

    def test_unknown_v3_field_rejected(self):

        with self.assertRaises(ERROR):

            BUILD({
                PREFIX + "upstream_host":
                    "10.0.0.20",
            })

    def test_invalid_action_rejected(self):

        with self.assertRaises(ERROR):

            self.build(service="restart")

    def test_active_nul_value_rejected(self):

        with self.assertRaises(ERROR):

            self.build(
                address_action="manual",
                host="192.168.100.9\x00",
            )

    def test_oversized_active_value_rejected(self):

        with self.assertRaises(ERROR):

            self.build(
                custom_action="append",
                custom_origins="A" * 8193,
            )

    def test_legacy_gateway_action_rejected(self):

        source = self.source(
            migration="migrate",
        )

        source[
            "wizard_v2_gateway_debug"
        ] = "enabled"

        with self.assertRaises(ERROR):

            BUILD(source)

    def test_preview_preserves_core_request(self):

        source = self.source(
            migration="migrate",
        )

        source.update({
            "wizard_v2_performance_action":
                "modify",
            "wizard_v2_profile":
                "high",
        })

        result = PREVIEW(source)

        self.assertEqual(
            result["operation"],
            "preview",
        )

        self.assertEqual(
            result["gateway_request"],
            {"migrate": True},
        )

        self.assertEqual(
            result["request"],
            {
                "wizard_v2_performance_action":
                    "modify",
                "wizard_v2_profile":
                    "high",
            },
        )

    def test_install_history_not_forwarded(self):

        source = self.source(
            migration="migrate",
        )

        source.update({
            "wizard_rpc_username": "old-user",
            "wizard_rpc_password": "old-password",
            "wizard_rpc_port": "9999",
            "wizard_download_dir": "/old/path",
        })

        result = PREVIEW(source)

        self.assertEqual(
            result["request"],
            {},
        )

        self.assertNotIn(
            "old-password",
            json.dumps(result),
        )

    def test_preview_never_contains_confirmation(self):

        result = PREVIEW(
            self.source(
                migration="migrate",
                debug="enable",
            )
        )

        self.assertNotIn(
            "confirmation",
            result,
        )

        self.assertEqual(
            result["operation"],
            "preview",
        )

    def test_combined_gateway_actions(self):

        result = self.build(
            migration="migrate",
            service="disable",
            address_action="manual",
            host="192.168.100.9",
            https_action="modify",
            https_port="7667",
            http_port_action="modify",
            http_port="7666",
            http_policy="disable",
            custom_action="clear",
            debug="enable",
        )

        self.assertEqual(
            result,
            {
                "migrate": True,
                "service": "disable",
                "lan": {
                    "mode": "manual",
                    "host": "192.168.100.9",
                },
                "https_port": 7667,
                "http_port": 7666,
                "allow_http": False,
                "custom": {
                    "action": "clear",
                    "origins": [],
                },
                "debug": True,
            },
        )

    def test_standalone_preview_cli(self):

        result = subprocess.run(
            [
                sys.executable,
                "-I",
                str(SCRIPT),
                "preview",
            ],
            env={
                "PATH": "/usr/bin:/bin",
                PREFIX + "migration": "migrate",
                PREFIX + "debug": "enable",
            },
            capture_output=True,
            text=True,
            timeout=15,
            check=True,
        )

        self.assertEqual(
            json.loads(result.stdout),
            {
                "operation": "preview",
                "request": {},
                "gateway_request": {
                    "migrate": True,
                    "debug": True,
                },
            },
        )

    def test_apply_cli_not_supported(self):

        result = subprocess.run(
            [
                sys.executable,
                "-I",
                str(SCRIPT),
                "apply",
            ],
            capture_output=True,
            text=True,
            timeout=15,
        )

        self.assertNotEqual(
            result.returncode,
            0,
        )

        self.assertFalse(
            result.stdout.strip()
        )


if __name__ == "__main__":

    unittest.main(verbosity=2)
