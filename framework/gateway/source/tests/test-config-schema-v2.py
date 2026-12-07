#!/usr/bin/env python3

import copy
import json
import runpy
import unittest

from pathlib import Path


MODULE = Path(__file__).resolve().parents[1]

MODEL = runpy.run_path(
    str(MODULE / "scripts/config-schema-v2.py")
)

ERROR = MODEL["ConfigError"]

MIGRATE = MODEL["migrate_v1"]
VALIDATE = MODEL["validate_config"]
PROJECT = MODEL["runtime_projection"]
REBUILD = MODEL["rebuild_origins"]

CLASSIFY_LAN = MODEL["classify_lan"]
CLASSIFY_CUSTOM = MODEL["classify_custom"]

RESTART = MODEL["restart_required"]

HTTPS = "https://192.168.50.20:8667"
HTTP = "http://192.168.50.20:8666"
DOMAIN = "https://new.example.test"
PRIVATE = "https://10.0.0.20:8443"


class SchemaV2Tests(unittest.TestCase):

    def setUp(self):

        self.old = json.loads(
            (
                MODULE
                / "examples/transmission.json"
            ).read_text()
        )

        self.old["gateway"].update({
            "enabled": True,
            "allow_http": True,
            "public_origins": [
                HTTPS,
                HTTP,
                DOMAIN,
            ],
        })

        self.document = MIGRATE(self.old)

    def classified(self):

        result = CLASSIFY_LAN(
            self.document,
            "192.168.50.20",
            8667,
            8666,
        )

        return CLASSIFY_CUSTOM(
            result, [DOMAIN]
        )

    def test_migration_runtime_exact(self):

        self.assertEqual(
            PROJECT(self.document),
            self.old,
        )

    def test_migration_all_historical(self):

        self.assertEqual(
            self.document[
                "address_management"
            ]["unclassified_origins"],
            self.old["gateway"]["public_origins"],
        )

    def test_migration_does_not_modify_input(self):

        original = copy.deepcopy(self.old)

        MIGRATE(self.old)

        self.assertEqual(
            self.old, original
        )

    def test_migration_preserves_disabled_state(self):

        self.old["gateway"]["enabled"] = False

        result = MIGRATE(self.old)

        self.assertFalse(
            result["gateway"]["enabled"]
        )

        self.assertEqual(
            PROJECT(result), self.old
        )

    def test_migration_preserves_debug(self):

        self.old["logging"]["debug"] = True

        result = MIGRATE(self.old)

        self.assertTrue(
            result["logging"]["debug"]
        )

    def test_multiple_private_addresses_preserved(self):

        self.old["gateway"]["public_origins"].append(
            PRIVATE
        )

        result = MIGRATE(self.old)

        self.assertEqual(
            PROJECT(result), self.old
        )

    def test_classify_lan_without_runtime_changes(self):

        result = CLASSIFY_LAN(
            self.document,
            "192.168.50.20",
            8667,
            8666,
        )

        self.assertEqual(
            PROJECT(result), self.old
        )

        self.assertFalse(
            RESTART(self.document, result)
        )

    def test_classify_custom_without_runtime_changes(self):

        result = CLASSIFY_CUSTOM(
            self.document,
            [DOMAIN],
        )

        self.assertEqual(
            PROJECT(result), self.old
        )

        self.assertFalse(
            RESTART(self.document, result)
        )

    def test_classification_preserves_other_private_ip(self):

        self.old["gateway"]["public_origins"].append(
            PRIVATE
        )

        source = MIGRATE(self.old)

        result = CLASSIFY_LAN(
            source,
            "192.168.50.20",
            8667,
            8666,
        )

        self.assertIn(
            PRIVATE,
            result[
                "address_management"
            ]["unclassified_origins"],
        )

    def test_nonexistent_lan_classification_rejected(self):

        with self.assertRaises(ERROR):

            CLASSIFY_LAN(
                self.document,
                "192.168.50.99",
                8667,
                8666,
            )

    def test_nonexistent_custom_classification_rejected(self):

        with self.assertRaises(ERROR):

            CLASSIFY_CUSTOM(
                self.document,
                ["https://missing.example.test"],
            )

    def test_private_custom_https_supported(self):

        result = self.classified()

        result["address_management"][
            "custom_origins"
        ].append(PRIVATE)

        result = REBUILD(result)

        self.assertIn(
            PRIVATE,
            result["gateway"]["public_origins"],
        )

    def test_clear_custom_preserves_managed_lan(self):

        result = self.classified()

        result["address_management"][
            "custom_origins"
        ] = []

        result = REBUILD(result)

        self.assertCountEqual(
            result["gateway"]["public_origins"],
            [HTTPS, HTTP],
        )

    def test_clear_custom_preserves_historical(self):

        result = CLASSIFY_CUSTOM(
            self.document,
            [DOMAIN],
        )

        result["address_management"][
            "custom_origins"
        ] = []

        result = REBUILD(result)

        self.assertCountEqual(
            result["gateway"]["public_origins"],
            [HTTPS, HTTP],
        )

    def test_http_disable_preserves_port(self):

        result = self.classified()

        result["gateway"]["allow_http"] = False

        result = REBUILD(result)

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

    def test_http_reenable_restores_port(self):

        result = self.classified()

        result["gateway"]["allow_http"] = False
        result = REBUILD(result)

        result["gateway"]["allow_http"] = True
        result = REBUILD(result)

        self.assertIn(
            HTTP,
            result["gateway"]["public_origins"],
        )

    def test_inactive_historical_http_preserved(self):

        result = copy.deepcopy(self.document)

        result["gateway"]["allow_http"] = False

        result = REBUILD(result)

        self.assertNotIn(
            HTTP,
            result["gateway"]["public_origins"],
        )

        self.assertIn(
            HTTP,
            result["address_management"][
                "unclassified_origins"
            ],
        )

    def test_independent_lan_address_change(self):

        result = self.classified()

        result["gateway"]["enabled"] = False

        result["address_management"][
            "lan"
        ]["host"] = "192.168.50.30"

        result = REBUILD(result)

        self.assertFalse(
            result["gateway"]["enabled"]
        )

        self.assertIn(
            "https://192.168.50.30:8667",
            result["gateway"]["public_origins"],
        )

        self.assertIn(
            DOMAIN,
            result["gateway"]["public_origins"],
        )

    def test_origin_metadata_mismatch_rejected(self):

        result = copy.deepcopy(self.document)

        result["gateway"]["public_origins"] = [
            DOMAIN
        ]

        with self.assertRaises(ERROR):

            VALIDATE(result)

    def test_unknown_metadata_field_rejected(self):

        result = copy.deepcopy(self.document)

        result["address_management"][
            "unknown"
        ] = True

        with self.assertRaises(ERROR):

            VALIDATE(result)

    def test_invalid_schema_version_rejected(self):

        result = copy.deepcopy(self.document)

        result["schema_version"] = True

        with self.assertRaises(ERROR):

            VALIDATE(result)

    def test_invalid_management_port_rejected(self):

        for value in (0, 65536, True, "8667"):

            with self.subTest(value=value):

                result = self.classified()

                result["address_management"][
                    "lan"
                ]["https_port"] = value

                with self.assertRaises(ERROR):

                    REBUILD(result)

    def test_loopback_management_address_rejected(self):

        result = self.classified()

        result["address_management"][
            "lan"
        ]["host"] = "127.0.0.1"

        with self.assertRaises(ERROR):

            REBUILD(result)

    def test_unconfigured_host_rejected(self):

        result = copy.deepcopy(self.document)

        result["address_management"][
            "lan"
        ]["host"] = "192.168.50.20"

        with self.assertRaises(ERROR):

            VALIDATE(result)

    def test_ipv6_https_supported(self):

        result = self.classified()

        result["gateway"]["allow_http"] = False

        result["address_management"][
            "lan"
        ]["host"] = "2001:4860::1"

        result = REBUILD(result)

        self.assertIn(
            "https://[2001:4860::1]:8667",
            result["gateway"]["public_origins"],
        )

    def test_ipv6_http_rejected(self):

        result = self.classified()

        result["address_management"][
            "lan"
        ]["host"] = "2001:4860::1"

        with self.assertRaises(ERROR):

            REBUILD(result)

    def test_public_ipv4_http_rejected(self):

        result = self.classified()

        result["address_management"][
            "lan"
        ]["host"] = "8.8.8.8"

        with self.assertRaises(ERROR):

            REBUILD(result)

    def test_public_http_custom_origin_rejected(self):

        result = self.classified()

        result["address_management"][
            "custom_origins"
        ].append(
            "http://example.test"
        )

        with self.assertRaises(ERROR):

            REBUILD(result)

    def test_duplicate_source_rejected(self):

        result = self.classified()

        result["address_management"][
            "unclassified_origins"
        ].append(DOMAIN)

        with self.assertRaises(ERROR):

            REBUILD(result)

    def test_managed_origin_collision_rejected(self):

        result = self.classified()

        result["address_management"][
            "custom_origins"
        ].append(HTTPS)

        with self.assertRaises(ERROR):

            REBUILD(result)

    def test_origin_limit_rejected(self):

        result = self.classified()

        result["address_management"][
            "custom_origins"
        ].extend(
            f"https://host{i}.example.test"
            for i in range(32)
        )

        with self.assertRaises(ERROR):

            REBUILD(result)

    def test_setup_address_update_no_restart(self):

        before = self.classified()

        before["gateway"]["enabled"] = False

        after = copy.deepcopy(before)

        after["address_management"][
            "custom_origins"
        ].append(
            "https://extra.example.test"
        )

        after = REBUILD(after)

        self.assertFalse(
            RESTART(before, after)
        )

    def test_setup_debug_requires_restart(self):

        before = self.classified()

        before["gateway"]["enabled"] = False

        after = copy.deepcopy(before)

        after["logging"]["debug"] = (
            not before["logging"]["debug"]
        )

        self.assertTrue(
            RESTART(before, after)
        )

    def test_proxy_origin_change_requires_restart(self):

        before = self.classified()

        after = copy.deepcopy(before)

        after["address_management"][
            "custom_origins"
        ].append(PRIVATE)

        after = REBUILD(after)

        self.assertTrue(
            RESTART(before, after)
        )

    def test_proxy_origin_order_no_restart(self):

        before = self.classified()

        after = copy.deepcopy(before)

        after["gateway"][
            "public_origins"
        ].reverse()

        self.assertFalse(
            RESTART(before, after)
        )

    def test_mode_change_requires_restart(self):

        before = self.classified()

        after = copy.deepcopy(before)

        after["gateway"]["enabled"] = False

        self.assertTrue(
            RESTART(before, after)
        )

    def test_inactive_http_port_no_restart(self):

        before = self.classified()

        before["gateway"]["allow_http"] = False

        before = REBUILD(before)

        after = copy.deepcopy(before)

        after["address_management"][
            "lan"
        ]["http_port"] = 9666

        after = REBUILD(after)

        self.assertFalse(
            RESTART(before, after)
        )

    def test_json_schema_version(self):

        schema = json.loads(
            (
                MODULE
                / "schemas/gateway-v2.schema.json"
            ).read_text()
        )

        self.assertEqual(
            schema["properties"][
                "schema_version"
            ]["const"],
            2,
        )

        self.assertIn(
            "address_management",
            schema["required"],
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
