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

BIN = ROOT / "package/transmission-ee/app/bin"

ENGINE = runpy.run_path(
    str(BIN / "gateway-settings.py")
)

BUILD = ENGINE["build_config"]
PLAN = ENGINE["create_plan"]
STANDARD = ENGINE["to_standard"]

HTTPS = "https://192.168.50.10:5667"
HTTP = "http://192.168.50.10:5666"
DOMAIN = "https://nas.example.test:4443"
EXTRA = "https://extra.example.test"


class GatewayIndependentTests(unittest.TestCase):

    def setUp(self):

        self.old = {
            "enabled": True,
            "allow_http": True,
            "debug": False,
            "public_origins": [
                HTTPS, HTTP, DOMAIN,
            ],
        }

        self.environment = patch.dict(
            os.environ,
            {
                key: value
                for key, value in os.environ.items()
                if not key.startswith("wizard_gateway_")
            },
            clear=True,
        )

        self.environment.start()

        self.addCleanup(
            self.environment.stop
        )

    def configure(self, **values):

        for key, value in values.items():

            os.environ[
                "wizard_gateway_" + key
            ] = value

    def build(self, **values):

        self.configure(**values)

        before = copy.deepcopy(self.old)

        result = BUILD(self.old)

        self.assertEqual(self.old, before)

        return result

    def no_http(self):

        self.old["allow_http"] = False

        self.old["public_origins"] = [
            HTTPS, DOMAIN
        ]

    def plan(self, **values):

        self.configure(**values)

        with tempfile.TemporaryDirectory() as tmp:

            path = Path(tmp) / "gateway.json"

            path.write_text(
                json.dumps(
                    STANDARD(self.old, 19091)
                )
            )

            before = path.read_bytes()

            result = PLAN(path, 19091)

            self.assertEqual(
                path.read_bytes(), before
            )

            return result

    def assert_origins(self, result, expected):

        self.assertCountEqual(
            result["public_origins"],
            expected,
        )

    def test_default_noop(self):

        self.assertEqual(
            self.build(), self.old
        )

    def test_debug_independent(self):

        result = self.build(debug="enabled")

        self.assertTrue(result["debug"])

        self.assert_origins(
            result, self.old["public_origins"]
        )

    def test_http_disable_keep_mode(self):

        result = self.build(http="disabled")

        self.assertFalse(result["allow_http"])

        self.assert_origins(
            result, [HTTPS, DOMAIN]
        )

    def test_http_enable_keep_mode(self):

        self.no_http()

        result = self.build(http="enabled")

        self.assertTrue(result["allow_http"])

        self.assert_origins(
            result, [HTTPS, HTTP, DOMAIN]
        )

    def test_https_port_only(self):

        result = self.build(
            https_port="7667"
        )

        self.assert_origins(result, [
            "https://192.168.50.10:7667",
            HTTP,
            DOMAIN,
        ])

    def test_http_port_only(self):

        result = self.build(
            http_port="7666"
        )

        self.assert_origins(result, [
            HTTPS,
            "http://192.168.50.10:7666",
            DOMAIN,
        ])

    def test_append_domain(self):

        result = self.build(
            domain_mode="append",
            origins=EXTRA,
        )

        self.assert_origins(
            result, [HTTPS, HTTP, DOMAIN, EXTRA]
        )

    def test_replace_domain(self):

        result = self.build(
            domain_mode="replace",
            origins=EXTRA,
        )

        self.assert_origins(
            result, [HTTPS, HTTP, EXTRA]
        )

    def test_clear_domain(self):

        result = self.build(
            domain_mode="clear"
        )

        self.assert_origins(
            result, [HTTPS, HTTP]
        )

    def test_duplicate_append_noop(self):

        result = self.plan(
            domain_mode="append",
            origins=DOMAIN,
        )

        self.assertFalse(result["changed"])
        self.assertFalse(result["write_required"])
        self.assertFalse(result["restart_required"])

    def test_invalid_public_http_rejected(self):

        with self.assertRaises(ValueError):

            self.build(
                domain_mode="append",
                origins="http://example.test",
            )

    def test_origin_path_rejected(self):

        with self.assertRaises(ValueError):

            self.build(
                domain_mode="append",
                origins="https://example.test/path",
            )

    def test_invalid_https_port_rejected(self):

        with self.assertRaises(ValueError):

            self.build(https_port="70000")

    def test_invalid_http_port_rejected(self):

        with self.assertRaises(ValueError):

            self.build(http_port="0")

    def test_manual_address_update(self):

        result = self.build(
            mode="manual",
            ip="192.168.50.20",
        )

        self.assert_origins(result, [
            "https://192.168.50.20:5667",
            "http://192.168.50.20:5666",
            DOMAIN,
        ])

    def test_disable_preserves_addresses(self):

        result = self.build(mode="disable")

        self.assertFalse(result["enabled"])

        self.assert_origins(
            result, self.old["public_origins"]
        )

    def test_enable_preserves_addresses(self):

        self.old["enabled"] = False

        result = self.build(mode="enable")

        self.assertTrue(result["enabled"])

        self.assert_origins(
            result, self.old["public_origins"]
        )

    def test_disabled_domain_write_only(self):

        self.old["enabled"] = False

        result = self.plan(
            domain_mode="append",
            origins=EXTRA,
        )

        self.assertTrue(result["changed"])
        self.assertTrue(result["write_required"])
        self.assertFalse(result["restart_required"])

        self.assertFalse(
            result["target"]["gateway"]["enabled"]
        )

        self.assertIn(
            EXTRA,
            result["target"]["gateway"]["public_origins"],
        )

    def test_debug_and_domain_combined(self):

        result = self.build(
            debug="enabled",
            domain_mode="append",
            origins=EXTRA,
        )

        self.assertTrue(result["debug"])

        self.assertIn(
            EXTRA, result["public_origins"]
        )

    def test_enable_http_and_port(self):

        self.no_http()

        result = self.build(
            http="enabled",
            http_port="7666",
        )

        self.assert_origins(result, [
            HTTPS,
            "http://192.168.50.10:7666",
            DOMAIN,
        ])

    def test_enable_already_enabled_noop(self):

        result = self.plan(mode="enable")

        self.assertFalse(result["changed"])

    def test_disable_already_disabled_noop(self):

        self.old["enabled"] = False

        result = self.plan(mode="disable")

        self.assertFalse(result["changed"])

    def test_residual_domain_input_ignored(self):

        result = self.build(
            domain_mode="keep",
            origins="https://historical.example.test",
        )

        self.assertEqual(result, self.old)

    def test_loopback_manual_rejected(self):

        with self.assertRaises(ValueError):

            self.build(
                mode="manual",
                ip="127.0.0.1",
            )

    def test_disable_with_domain_update(self):

        result = self.build(
            mode="disable",
            domain_mode="append",
            origins=EXTRA,
        )

        self.assertFalse(result["enabled"])

        self.assertIn(
            EXTRA, result["public_origins"]
        )

    def test_enable_with_domain_update(self):

        self.old["enabled"] = False

        result = self.build(
            mode="enable",
            domain_mode="append",
            origins=EXTRA,
        )

        self.assertTrue(result["enabled"])

        self.assertIn(
            EXTRA, result["public_origins"]
        )

    def test_multiple_private_addresses_noop(self):

        self.old["public_origins"].append(
            "https://10.0.0.20:8443"
        )

        self.assertEqual(
            self.build(), self.old
        )

    def test_multiple_private_addresses_append(self):

        extra_ip = "https://10.0.0.20:8443"

        self.old["public_origins"].append(
            extra_ip
        )

        result = self.build(
            domain_mode="append",
            origins=EXTRA,
        )

        self.assertIn(
            extra_ip, result["public_origins"]
        )

        self.assertIn(
            EXTRA, result["public_origins"]
        )

    def test_ambiguous_address_replacement_rejected(self):

        self.old["public_origins"].append(
            "https://10.0.0.20:8443"
        )

        with self.assertRaises(ValueError):

            self.build(
                mode="manual",
                ip="192.168.50.20",
            )

    def test_ambiguous_domain_clear_rejected(self):

        self.old["public_origins"].append(
            "https://10.0.0.20:8443"
        )

        with self.assertRaises(ValueError):

            self.build(domain_mode="clear")

    def test_ambiguous_https_port_rejected(self):

        self.old["public_origins"].append(
            "https://10.0.0.20:8443"
        )

        with self.assertRaises(ValueError):

            self.build(https_port="7667")

    def test_disable_http_with_multiple_addresses(self):

        extra_ip = "https://10.0.0.20:8443"

        self.old["public_origins"].append(
            extra_ip
        )

        result = self.build(http="disabled")

        self.assert_origins(
            result, [HTTPS, DOMAIN, extra_ip]
        )

    def test_private_custom_origin_rejected(self):

        with self.assertRaises(ValueError):

            self.build(
                domain_mode="append",
                origins="https://10.0.0.20:8443",
            )

    def test_disabled_http_port_rejected(self):

        self.no_http()

        with self.assertRaises(ValueError):

            self.build(http_port="7666")

    def test_missing_lan_port_change_rejected(self):

        self.no_http()

        self.old["public_origins"] = [DOMAIN]

        with self.assertRaises(ValueError):

            self.build(https_port="7667")

    def test_missing_lan_http_enable_rejected(self):

        self.no_http()

        self.old["public_origins"] = [DOMAIN]

        with self.assertRaises(ValueError):

            self.build(http="enabled")

    def test_clear_last_enabled_origin_rejected(self):

        self.no_http()

        self.old["public_origins"] = [DOMAIN]

        with self.assertRaises(ValueError):

            self.build(domain_mode="clear")

    def test_disabled_debug_requires_restart(self):

        self.old["enabled"] = False

        result = self.plan(debug="enabled")

        self.assertTrue(result["write_required"])
        self.assertTrue(result["restart_required"])

    def test_enabled_domain_requires_restart(self):

        result = self.plan(
            domain_mode="append",
            origins=EXTRA,
        )

        self.assertTrue(result["write_required"])
        self.assertTrue(result["restart_required"])

    def test_enabled_mode_transition_requires_restart(self):

        result = self.plan(mode="disable")

        self.assertTrue(result["write_required"])
        self.assertTrue(result["restart_required"])

    def test_invalid_input_when_disabling_rejected(self):

        with self.assertRaises(ValueError):

            self.build(
                mode="disable",
                https_port="70000",
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
