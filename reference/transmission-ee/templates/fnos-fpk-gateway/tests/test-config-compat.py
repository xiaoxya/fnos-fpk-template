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

SCRIPT = MODULE / "scripts/config-compat.py"

COMPAT = runpy.run_path(str(SCRIPT))

ERROR = COMPAT["ConfigError"]

VALIDATE = COMPAT["validate_config"]
LOAD = COMPAT["load_config"]
PROJECT = COMPAT["runtime_projection"]
MIGRATE = COMPAT["migration_preview"]
PLAN = COMPAT["migration_plan"]
MODE = COMPAT["runtime_mode"]
RESTART = COMPAT["restart_required"]

V2 = COMPAT["V2"]

HTTPS = "https://192.168.50.20:8667"
HTTP = "http://192.168.50.20:8666"
DOMAIN = "https://nas.example.test:4443"


class SchemaCompatibilityTests(unittest.TestCase):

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

        self.v2 = MIGRATE(self.v1)

    def classify(self):

        document = V2["classify_lan"](
            self.v2,
            "192.168.50.20",
            8667,
            8666,
        )

        return V2["classify_custom"](
            document,
            [DOMAIN],
        )

    def test_validate_v1(self):

        self.assertEqual(
            VALIDATE(self.v1),
            self.v1,
        )

    def test_validate_v2(self):

        self.assertEqual(
            VALIDATE(self.v2),
            self.v2,
        )

    def test_unknown_version_rejected(self):

        for version in (
            None, True, False, 0, 3, "2", 2.0
        ):

            with self.subTest(version=version):

                document = copy.deepcopy(
                    self.v1
                )

                document[
                    "schema_version"
                ] = version

                with self.assertRaises(ERROR):

                    VALIDATE(document)

    def test_missing_version_rejected(self):

        document = copy.deepcopy(self.v1)

        document.pop("schema_version")

        with self.assertRaises(ERROR):

            VALIDATE(document)

    def test_invalid_root_rejected(self):

        for value in (
            None, [], "", 1
        ):

            with self.assertRaises(ERROR):

                VALIDATE(value)

    def test_v1_projection_exact(self):

        self.assertEqual(
            PROJECT(self.v1),
            self.v1,
        )

    def test_v2_projection_exact(self):

        self.assertEqual(
            PROJECT(self.v2),
            self.v1,
        )

    def test_classified_projection_exact(self):

        self.assertEqual(
            PROJECT(self.classify()),
            self.v1,
        )

    def test_projection_does_not_mutate_metadata(self):

        original = copy.deepcopy(self.v2)

        PROJECT(self.v2)

        self.assertEqual(
            original, self.v2
        )

    def test_projection_returns_independent_copy(self):

        result = PROJECT(self.v1)

        result["gateway"]["enabled"] = False

        self.assertTrue(
            self.v1["gateway"]["enabled"]
        )

    def test_invalid_v2_metadata_rejected(self):

        document = copy.deepcopy(self.v2)

        document["address_management"][
            "unclassified_origins"
        ].clear()

        with self.assertRaises(ERROR):

            PROJECT(document)

    def test_invalid_v2_upstream_rejected(self):

        document = copy.deepcopy(self.v2)

        document["upstream"]["host"] = (
            "192.168.1.100"
        )

        with self.assertRaises(ERROR):

            VALIDATE(document)

    def test_invalid_v2_authentication_rejected(self):

        document = copy.deepcopy(self.v2)

        document["authentication"]["mode"] = "none"

        with self.assertRaises(ERROR):

            VALIDATE(document)

    def test_cross_version_migration_no_restart(self):

        self.assertFalse(
            RESTART(self.v1, self.v2)
        )

    def test_reverse_projection_no_restart(self):

        self.assertFalse(
            RESTART(self.v2, self.v1)
        )

    def test_metadata_classification_no_restart(self):

        self.assertFalse(
            RESTART(
                self.v2,
                self.classify(),
            )
        )

    def test_migration_is_write_only(self):

        result = PLAN(self.v1)

        self.assertEqual(
            result["transaction"],
            "write-only",
        )

        self.assertTrue(
            result["migration_required"]
        )

        self.assertTrue(
            result["write_required"]
        )

        self.assertFalse(
            result["restart_required"]
        )

        self.assertEqual(
            PROJECT(result["target"]),
            self.v1,
        )

    def test_existing_v2_migration_noop(self):

        result = PLAN(self.v2)

        self.assertEqual(
            result["transaction"], "noop"
        )

        self.assertFalse(
            result["write_required"]
        )

        self.assertEqual(
            result["target"], self.v2
        )

    def test_migration_preserves_metadata(self):

        document = self.classify()

        self.assertEqual(
            MIGRATE(document),
            document,
        )

    def test_proxy_origin_order_no_restart(self):

        document = copy.deepcopy(self.v2)

        document["gateway"][
            "public_origins"
        ].reverse()

        self.assertFalse(
            RESTART(self.v1, document)
        )

    def test_proxy_debug_restart(self):

        document = copy.deepcopy(self.v2)

        document["logging"]["debug"] = (
            not self.v1["logging"]["debug"]
        )

        self.assertTrue(
            RESTART(self.v1, document)
        )

    def test_proxy_upstream_restart(self):

        document = copy.deepcopy(self.v2)

        port = document["upstream"]["port"]

        document["upstream"]["port"] = (
            19092 if port != 19092 else 19093
        )

        self.assertTrue(
            RESTART(self.v1, document)
        )

    def test_proxy_address_change_restart(self):

        document = self.classify()

        document["address_management"][
            "custom_origins"
        ].append(
            "https://extra.example.test"
        )

        document = V2["rebuild_origins"](
            document
        )

        self.assertTrue(
            RESTART(self.v1, document)
        )

    def test_setup_address_change_no_restart(self):

        before = self.classify()

        before["gateway"]["enabled"] = False

        after = copy.deepcopy(before)

        after["address_management"][
            "custom_origins"
        ].append(
            "https://extra.example.test"
        )

        after = V2["rebuild_origins"](after)

        self.assertFalse(
            RESTART(before, after)
        )

    def test_setup_debug_restart(self):

        before = copy.deepcopy(self.v2)

        before["gateway"]["enabled"] = False

        after = copy.deepcopy(before)

        after["logging"]["debug"] = (
            not before["logging"]["debug"]
        )

        self.assertTrue(
            RESTART(before, after)
        )

    def test_setup_title_change_restart(self):

        before = copy.deepcopy(self.v2)

        before["gateway"]["enabled"] = False

        after = copy.deepcopy(before)

        after["application"]["title"] = (
            "Updated Gateway"
        )

        self.assertTrue(
            RESTART(before, after)
        )

    def test_mode_transition_restart(self):

        document = copy.deepcopy(self.v2)

        document["gateway"]["enabled"] = False

        self.assertTrue(
            RESTART(self.v1, document)
        )

    def test_runtime_modes(self):

        self.assertEqual(
            MODE(self.v1), "proxy"
        )

        self.assertEqual(
            MODE(self.v2), "proxy"
        )

        document = copy.deepcopy(self.v2)

        document["gateway"]["enabled"] = False

        self.assertEqual(
            MODE(document), "setup"
        )

    def test_read_both_versions(self):

        with tempfile.TemporaryDirectory() as tmp:

            path = Path(tmp) / "gateway.json"

            for document in (self.v1, self.v2):

                path.write_text(
                    json.dumps(document)
                )

                before = path.read_bytes()

                self.assertEqual(
                    LOAD(path),
                    document,
                )

                self.assertEqual(
                    path.read_bytes(),
                    before,
                )

    def test_duplicate_json_keys_rejected(self):

        with tempfile.TemporaryDirectory() as tmp:

            path = Path(tmp) / "gateway.json"

            path.write_text(
                '{"schema_version":1,'
                '"schema_version":2}'
            )

            with self.assertRaises(ValueError):

                LOAD(path)

    def test_cli_read_only_migration_plan(self):

        with tempfile.TemporaryDirectory() as tmp:

            path = Path(tmp) / "gateway.json"

            path.write_text(
                json.dumps(self.v1)
            )

            before = path.read_bytes()
            inode = path.stat().st_ino
            mtime = path.stat().st_mtime_ns

            result = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    "migration-plan",
                    str(path),
                ],
                capture_output=True,
                text=True,
                timeout=10,
                check=True,
            )

            plan = json.loads(result.stdout)

            self.assertEqual(
                plan["transaction"],
                "write-only",
            )

            self.assertEqual(
                path.read_bytes(), before
            )

            self.assertEqual(
                path.stat().st_ino, inode
            )

            self.assertEqual(
                path.stat().st_mtime_ns, mtime
            )


    def test_shared_config_error_identity(self):

        self.assertIs(
            COMPAT["V1"],
            COMPAT["V2"]["V1"],
        )

        self.assertIs(
            ERROR,
            COMPAT["V1"]["ConfigError"],
        )

        self.assertIs(
            ERROR,
            COMPAT["V2"]["ConfigError"],
        )

    def test_shared_v1_validator_identity(self):

        self.assertIs(
            COMPAT["V1"]["validate_config"],
            COMPAT["V2"]["validate_v1"],
        )

        self.assertIs(
            COMPAT["V1"]["canonical_origin"],
            COMPAT["V2"]["canonical_origin"],
        )

    def test_v1_and_v2_raise_same_exception_class(self):

        for document in (self.v1, self.v2):

            with self.subTest(
                version=document["schema_version"]
            ):

                invalid = copy.deepcopy(document)

                invalid["authentication"]["mode"] = "none"

                with self.assertRaises(ERROR) as caught:

                    VALIDATE(invalid)

                self.assertIs(
                    type(caught.exception),
                    ERROR,
                )


if __name__ == "__main__":
    unittest.main(verbosity=2)
