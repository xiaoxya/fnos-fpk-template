#!/usr/bin/env python3

import copy
import json
import runpy
import subprocess
import sys
import tempfile
import unittest

from pathlib import Path


MODULE = Path(__file__).resolve().parents[1]

SCRIPT = (
    MODULE
    / "scripts/gateway-settings-v2.py"
)

ENGINE = runpy.run_path(str(SCRIPT))

MODEL = ENGINE["MODEL"]

ERROR = ENGINE["ConfigError"]

PLAN = ENGINE["create_plan"]
BUILD = ENGINE["build_config"]

PROJECT = ENGINE["PROJECT"]
MIGRATE = ENGINE["MIGRATE"]

HTTPS = "https://192.168.50.20:8667"
HTTP = "http://192.168.50.20:8666"
DOMAIN = "https://new.example.test"

EXTRA = "https://extra.example.test"
PRIVATE = "https://10.0.0.20:8443"


class GatewaySettingsV2Tests(unittest.TestCase):

    def setUp(self):

        self.v1 = json.loads(
            (
                MODULE
                / "examples/transmission.json"
            ).read_text()
        )

        self.v1["gateway"].update({
            "enabled": True,
            "allow_http": True,
            "public_origins": [
                HTTPS, HTTP, DOMAIN
            ],
        })

        self.v1["logging"]["debug"] = False

        self.v2 = MIGRATE(self.v1)

        self.managed = MODEL["classify_lan"](
            self.v2,
            "192.168.50.20",
            8667,
            8666,
        )

        self.managed = MODEL[
            "classify_custom"
        ](
            self.managed,
            [DOMAIN],
        )

    def plan(self, request, source=None):

        if source is None:

            source = self.managed

        before = copy.deepcopy(source)
        original_request = copy.deepcopy(request)

        result = PLAN(source, request)

        self.assertEqual(source, before)

        self.assertEqual(
            request,
            original_request,
        )

        return result

    def apply(self, request, source=None):

        return self.plan(
            request,
            source,
        )["target"]

    def custom(self, action, origins=None):

        return {
            "custom": {
                "action": action,
                "origins": origins or [],
            },
        }

    def lan(self, host, mode="manual"):

        return {
            "lan": {
                "mode": mode,
                "host": host,
            },
        }

    def test_v1_default_noop(self):

        result = self.plan({}, self.v1)

        self.assertEqual(
            result["transaction"], "noop"
        )

        self.assertEqual(
            result["target_version"], 1
        )

    def test_v2_default_noop(self):

        result = self.plan({})

        self.assertEqual(
            result["transaction"], "noop"
        )

        self.assertEqual(
            result["changed_fields"], []
        )

    def test_explicit_migration_write_only(self):

        result = self.plan(
            {"migrate": True},
            self.v1,
        )

        self.assertEqual(
            result["transaction"], "write-only"
        )

        self.assertTrue(
            result["migration_required"]
        )

        self.assertEqual(
            PROJECT(result["target"]),
            self.v1,
        )

    def test_implicit_migration_rejected(self):

        with self.assertRaises(ERROR):

            self.plan(
                {"debug": True},
                self.v1,
            )

    def test_existing_v2_migration_noop(self):

        self.assertEqual(
            self.plan({
                "migrate": True,
            })["transaction"],
            "noop",
        )

    def test_service_disable_preserves_metadata(self):

        result = self.apply({
            "service": "disable",
        })

        self.assertFalse(
            result["gateway"]["enabled"]
        )

        self.assertEqual(
            result["address_management"],
            self.managed["address_management"],
        )

    def test_lan_update_does_not_enable_service(self):

        disabled = self.apply({
            "service": "disable",
        })

        result = self.plan(
            self.lan("192.168.50.30"),
            disabled,
        )

        self.assertEqual(
            result["transaction"], "write-only"
        )

        self.assertFalse(
            result["target"]["gateway"]["enabled"]
        )

    def test_service_enable_preserves_lan(self):

        disabled = self.apply({
            "service": "disable",
        })

        result = self.apply(
            {"service": "enable"},
            disabled,
        )

        self.assertEqual(
            result["address_management"],
            self.managed["address_management"],
        )

    def test_manual_address_only(self):

        result = self.apply(
            self.lan("192.168.50.30")
        )

        self.assertCountEqual(
            result["gateway"]["public_origins"],
            [
                "https://192.168.50.30:8667",
                "http://192.168.50.30:8666",
                DOMAIN,
            ],
        )

    def test_auto_address_explicit_result(self):

        result = self.apply(
            self.lan(
                "192.168.50.30",
                mode="auto",
            )
        )

        self.assertEqual(
            result["address_management"][
                "lan"
            ]["mode"],
            "auto",
        )

    def test_auto_without_result_rejected(self):

        with self.assertRaises(ERROR):

            self.plan(
                self.lan("", mode="auto")
            )

    def test_https_port_only(self):

        result = self.apply({
            "https_port": 9667,
        })

        self.assertCountEqual(
            result["gateway"]["public_origins"],
            [
                "https://192.168.50.20:9667",
                HTTP,
                DOMAIN,
            ],
        )

    def test_http_port_only(self):

        result = self.apply({
            "http_port": 9666,
        })

        self.assertIn(
            "http://192.168.50.20:9666",
            result["gateway"]["public_origins"],
        )

    def test_http_disable_retains_port(self):

        result = self.apply({
            "allow_http": False,
        })

        self.assertNotIn(
            HTTP,
            result["gateway"]["public_origins"],
        )

        self.assertEqual(
            result["address_management"][
                "lan"
            ]["http_port"],
            8666,
        )

    def test_disabled_http_port_write_only(self):

        disabled = self.apply({
            "allow_http": False,
        })

        result = self.plan(
            {"http_port": 9666},
            disabled,
        )

        self.assertEqual(
            result["transaction"], "write-only"
        )

    def test_http_reenable_restores_saved_port(self):

        document = self.apply({
            "allow_http": False,
            "http_port": 9666,
        })

        result = self.apply(
            {"allow_http": True},
            document,
        )

        self.assertIn(
            "http://192.168.50.20:9666",
            result["gateway"]["public_origins"],
        )

    def test_custom_private_https_append(self):

        result = self.apply(
            self.custom("append", [PRIVATE])
        )

        self.assertIn(
            PRIVATE,
            result["gateway"]["public_origins"],
        )

    def test_custom_duplicate_append_noop(self):

        result = self.plan(
            self.custom("append", [DOMAIN])
        )

        self.assertEqual(
            result["transaction"], "noop"
        )

    def test_custom_replace(self):

        result = self.apply(
            self.custom("replace", [EXTRA])
        )

        self.assertCountEqual(
            result["gateway"]["public_origins"],
            [HTTPS, HTTP, EXTRA],
        )

    def test_custom_clear(self):

        result = self.apply(
            self.custom("clear")
        )

        self.assertCountEqual(
            result["gateway"]["public_origins"],
            [HTTPS, HTTP],
        )

    def test_clear_preserves_unclassified(self):

        document = self.apply(
            self.custom("append", [EXTRA]),
            self.v2,
        )

        result = self.apply(
            self.custom("clear"),
            document,
        )

        self.assertEqual(
            result["gateway"]["public_origins"],
            self.v1["gateway"]["public_origins"],
        )

    def test_classify_lan_write_only(self):

        result = self.plan({
            "classify_lan": {
                "mode": "manual",
                "host": "192.168.50.20",
                "https_port": 8667,
                "http_port": 8666,
            },
        }, self.v2)

        self.assertEqual(
            result["transaction"],
            "write-only",
        )

        self.assertEqual(
            PROJECT(result["target"]),
            self.v1,
        )

    def test_classify_custom_write_only(self):

        result = self.plan({
            "classify_custom": [DOMAIN],
        }, self.v2)

        self.assertEqual(
            result["transaction"],
            "write-only",
        )

        self.assertEqual(
            PROJECT(result["target"]),
            self.v1,
        )

    def test_classification_mixed_change_rejected(self):

        with self.assertRaises(ERROR):

            self.plan({
                "classify_custom": [DOMAIN],
                "debug": True,
            }, self.v2)

    def test_classification_unknown_origin_rejected(self):

        with self.assertRaises(ERROR):

            self.plan({
                "classify_custom": [EXTRA],
            }, self.v2)

    def test_historical_http_retained_when_disabled(self):

        result = self.apply({
            "allow_http": False,
        }, self.v2)

        self.assertIn(
            HTTP,
            result["address_management"][
                "unclassified_origins"
            ],
        )

        self.assertNotIn(
            HTTP,
            result["gateway"]["public_origins"],
        )

    def test_historical_origin_collision_rejected(self):

        with self.assertRaises(ERROR):

            self.plan(
                self.custom(
                    "append", [DOMAIN]
                ),
                self.v2,
            )

    def test_debug_only(self):

        result = self.plan({
            "debug": True,
        })

        self.assertEqual(
            result["changed_fields"],
            ["logging.debug"],
        )

        self.assertEqual(
            result["transaction"],
            "gateway-only",
        )

    def test_setup_debug_restart(self):

        disabled = self.apply({
            "service": "disable",
        })

        result = self.plan(
            {"debug": True},
            disabled,
        )

        self.assertTrue(
            result["restart_required"]
        )

    def test_setup_custom_write_only(self):

        disabled = self.apply({
            "service": "disable",
        })

        result = self.plan(
            self.custom("append", [EXTRA]),
            disabled,
        )

        self.assertEqual(
            result["transaction"],
            "write-only",
        )

    def test_combined_changes(self):

        result = self.apply({
            **self.lan("192.168.50.30"),
            **self.custom("append", [EXTRA]),
            "https_port": 9667,
            "http_port": 9666,
            "debug": True,
        })

        self.assertTrue(
            result["logging"]["debug"]
        )

        self.assertCountEqual(
            result["gateway"]["public_origins"],
            [
                "https://192.168.50.30:9667",
                "http://192.168.50.30:9666",
                DOMAIN,
                EXTRA,
            ],
        )

    def test_invalid_ports_rejected(self):

        for value in (
            0, 65536, True, "8667"
        ):

            with self.subTest(value=value):

                with self.assertRaises(ERROR):

                    self.plan({
                        "https_port": value,
                    })

    def test_invalid_bool_rejected(self):

        with self.assertRaises(ERROR):

            self.plan({"debug": "true"})

    def test_unknown_request_field_rejected(self):

        with self.assertRaises(ERROR):

            self.plan({
                "upstream": {
                    "host": "10.0.0.20",
                },
            })

    def test_invalid_service_action_rejected(self):

        with self.assertRaises(ERROR):

            self.plan({
                "service": "restart",
            })

    def test_public_http_rejected(self):

        with self.assertRaises(ERROR):

            self.plan(
                self.custom(
                    "append",
                    ["http://example.test"],
                )
            )

    def test_invalid_origin_path_rejected(self):

        with self.assertRaises(ERROR):

            self.plan(
                self.custom(
                    "append",
                    ["https://example.test/path"],
                )
            )

    def test_loopback_lan_rejected(self):

        with self.assertRaises(ERROR):

            self.plan(
                self.lan("127.0.0.1")
            )

    def test_ipv6_https_supported(self):

        result = self.apply({
            **self.lan("2001:4860::1"),
            "allow_http": False,
        })

        self.assertIn(
            "https://[2001:4860::1]:8667",
            result["gateway"]["public_origins"],
        )

    def test_ipv6_http_rejected(self):

        with self.assertRaises(ERROR):

            self.plan(
                self.lan("2001:4860::1")
            )

    def test_protected_runtime_fields(self):

        result = self.apply({
            **self.custom("append", [EXTRA]),
            "debug": True,
        })

        for key in (
            "application",
            "upstream",
            "authentication",
        ):

            self.assertEqual(
                result[key],
                self.managed[key],
            )

        for key in ("prefix", "socket"):

            self.assertEqual(
                result["gateway"][key],
                self.managed["gateway"][key],
            )

    def test_origin_diff_correct(self):

        result = self.plan(
            self.custom("replace", [EXTRA])
        )

        self.assertEqual(
            result["origin_changes"],
            {
                "added": [EXTRA],
                "removed": [DOMAIN],
            },
        )

    def test_origin_order_preserved_for_debug(self):

        document = copy.deepcopy(
            self.managed
        )

        document["gateway"][
            "public_origins"
        ].reverse()

        result = self.plan(
            {"debug": True},
            document,
        )

        self.assertEqual(
            result["changed_fields"],
            ["logging.debug"],
        )

    def test_duplicate_json_request_rejected(self):

        with self.assertRaises(ERROR):

            ENGINE["parse_request"](
                b'{"debug":true,"debug":false}'
            )

    def test_oversized_request_rejected(self):

        with self.assertRaises(ERROR):

            ENGINE["parse_request"](
                b" " * 65537
            )

    def test_nonfinite_json_rejected(self):

        with self.assertRaises(ERROR):

            ENGINE["parse_request"](
                b'{"http_port":NaN}'
            )

    def test_cli_preview_is_read_only(self):

        with tempfile.TemporaryDirectory() as tmp:

            path = Path(tmp) / "gateway.json"

            path.write_text(
                json.dumps(self.managed)
            )

            before = path.read_bytes()
            info = path.stat()

            result = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    str(SCRIPT),
                    "plan",
                    str(path),
                ],
                input=json.dumps({
                    "debug": True,
                }),
                capture_output=True,
                text=True,
                timeout=15,
                check=True,
            )

            plan = json.loads(result.stdout)

            self.assertEqual(
                plan["transaction"],
                "gateway-only",
            )

            self.assertEqual(
                path.read_bytes(),
                before,
            )

            self.assertEqual(
                path.stat().st_ino,
                info.st_ino,
            )

            self.assertEqual(
                path.stat().st_mtime_ns,
                info.st_mtime_ns,
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
