#!/usr/bin/env python3

import io
import json
import os
import runpy
import subprocess
import tempfile
import unittest

from pathlib import Path
from unittest.mock import Mock


MODULE = Path(__file__).resolve().parents[1]
ROOT = MODULE.parents[1]

BIN = ROOT / "package/transmission-ee/app/bin"

module = runpy.run_path(
    str(BIN / "config-worker.py")
)

Error = module["WorkerError"]

load_request = module["load_request"]
validate = module["validate_request"]
clean_environment = module["clean_environment"]
validate_runtime = module["validate_runtime"]
dispatch = module["dispatch"]

ALLOWED = module["native_fields"]()


class WorkerTests(unittest.TestCase):

    def setUp(self):

        self.temp = tempfile.TemporaryDirectory()

        self.addCleanup(
            self.temp.cleanup
        )

        self.root = Path(self.temp.name)

        self.source = {
            "operation": "preview",
            "request": {
                "wizard_v2_gateway_debug":
                    "enabled",
            },
        }

        self.coordinator = Mock()

        self.coordinator.preview.return_value = {
            "transaction": "gateway-only",
            "confirmation_required": True,
            "confirmation": "A" * 43,
        }

        self.coordinator.apply.return_value = {
            "status": "committed",
            "transaction": "gateway-only",
        }

    def validate(self, request=None):

        return validate(
            self.source
            if request is None
            else request,
            ALLOWED,
        )

    def test_valid_preview(self):

        result = self.validate()

        self.assertEqual(
            result["operation"],
            "preview",
        )

        self.assertIsNone(
            result["confirmation"]
        )

    def test_valid_apply(self):

        self.source["operation"] = "apply"

        self.source["confirmation"] = (
            "A" * 43
        )

        result = self.validate()

        self.assertEqual(
            len(result["confirmation"]),
            43,
        )

    def test_apply_without_confirmation_allowed_for_noop(self):

        self.source = {
            "operation": "apply",
            "request": {},
        }

        result = self.validate()

        self.assertIsNone(
            result["confirmation"]
        )

    def test_invalid_operation(self):

        self.source["operation"] = "execute"

        with self.assertRaises(Error):

            self.validate()

    def test_unknown_request_property(self):

        self.source["root"] = "/etc"

        with self.assertRaises(Error):

            self.validate()

    def test_unknown_wizard_field(self):

        self.source["request"][
            "wizard_v2_unknown"
        ] = "value"

        with self.assertRaises(Error):

            self.validate()

    def test_legacy_password_rejected(self):

        self.source["request"][
            "wizard_rpc_password"
        ] = "test-password"

        with self.assertRaises(Error):

            self.validate()

    def test_v2_password_rejected(self):

        self.source["request"][
            "wizard_v2_new_password"
        ] = "test-password"

        with self.assertRaises(Error):

            self.validate()

    def test_v2_account_action_rejected(self):

        self.source["request"][
            "wizard_v2_account_action"
        ] = "modify"

        with self.assertRaises(Error):

            self.validate()

    def test_username_rejected(self):

        self.source["request"][
            "wizard_v2_rpc_username"
        ] = "test-user"

        with self.assertRaises(Error):

            self.validate()

    def test_invalid_value_type(self):

        self.source["request"][
            "wizard_v2_gateway_debug"
        ] = True

        with self.assertRaises(Error):

            self.validate()

    def test_nul_value_rejected(self):

        self.source["request"][
            "wizard_v2_gateway_origins"
        ] = "invalid\x00origin"

        with self.assertRaises(Error):

            self.validate()

    def test_oversized_field_rejected(self):

        self.source["request"][
            "wizard_v2_gateway_origins"
        ] = "A" * 8193

        with self.assertRaises(Error):

            self.validate()

    def test_invalid_confirmation_rejected(self):

        self.source["operation"] = "apply"

        self.source["confirmation"] = "invalid"

        with self.assertRaises(Error):

            self.validate()

    def test_preview_confirmation_rejected(self):

        self.source["confirmation"] = (
            "A" * 43
        )

        with self.assertRaises(Error):

            self.validate()

    def test_duplicate_json_keys_rejected(self):

        stream = io.BytesIO(
            b'{"operation":"preview",'
            b'"operation":"apply","request":{}}'
        )

        with self.assertRaises(Error):

            load_request(stream)

    def test_invalid_json_constant_rejected(self):

        stream = io.BytesIO(
            b'{"request":NaN}'
        )

        with self.assertRaises(Error):

            load_request(stream)

    def test_invalid_json_rejected(self):

        with self.assertRaises(Error):

            load_request(
                io.BytesIO(b"invalid")
            )

    def test_oversized_request_rejected(self):

        with self.assertRaises(Error):

            load_request(
                io.BytesIO(b"A" * 65537)
            )

    def test_environment_isolation(self):

        environment = clean_environment(
            {
                "LD_LIBRARY_PATH": "/unsafe/lib",
                "LD_PRELOAD": "/unsafe/library.so",
                "BASH_ENV": "/unsafe/bash",
                "PYTHONPATH": "/unsafe/python",
                "wizard_rpc_password": "test-password",
                "TRIM_PKGVAR": "/unsafe/data",
                "TRIM_DATA_SHARE_PATHS": "/downloads",
            },
            "/test/app",
            "/test/data",
            "/test/home",
        )

        for name in (
            "LD_LIBRARY_PATH",
            "LD_PRELOAD",
            "BASH_ENV",
            "PYTHONPATH",
            "wizard_rpc_password",
        ):

            self.assertNotIn(
                name,
                environment,
            )

        self.assertEqual(
            environment["TRIM_PKGVAR"],
            "/test/data",
        )

        self.assertEqual(
            environment["TRIM_DATA_SHARE_PATHS"],
            "/downloads",
        )

    def test_root_execution_rejected(self):

        with self.assertRaisesRegex(
            Error,
            "root_execution_forbidden",
        ):

            validate_runtime(
                {},
                uid=0,
            )

    def test_missing_runtime_environment(self):

        with self.assertRaises(Error):

            validate_runtime(
                {},
                uid=65534,
            )

    def test_preview_dispatch(self):

        result = dispatch(
            self.source,
            self.coordinator,
            ALLOWED,
        )

        self.assertTrue(
            result["ok"]
        )

        self.coordinator.preview.assert_called_once_with(
            self.source["request"]
        )

        self.coordinator.apply.assert_not_called()

    def test_apply_dispatch(self):

        self.source["operation"] = "apply"

        self.source["confirmation"] = (
            "A" * 43
        )

        result = dispatch(
            self.source,
            self.coordinator,
            ALLOWED,
        )

        self.assertTrue(
            result["ok"]
        )

        self.coordinator.apply.assert_called_once_with(
            self.source["request"],
            "A" * 43,
        )

        self.coordinator.preview.assert_not_called()

    def test_invalid_request_never_dispatched(self):

        self.source["request"][
            "wizard_v2_new_password"
        ] = "test-password"

        with self.assertRaises(Error):

            dispatch(
                self.source,
                self.coordinator,
                ALLOWED,
            )

        self.coordinator.preview.assert_not_called()
        self.coordinator.apply.assert_not_called()

    @unittest.skipUnless(
        os.geteuid() == 0,
        "Requires root rejection test",
    )
    def test_launcher_rejects_root(self):

        result = subprocess.run(
            [str(BIN / "config-worker")],
            input=json.dumps(self.source),
            capture_output=True,
            text=True,
            timeout=10,
        )

        self.assertEqual(
            result.returncode,
            1,
        )

        self.assertEqual(
            json.loads(result.stdout),
            {
                "ok": False,
                "error": "root_execution_forbidden",
            },
        )

    def test_native_field_count(self):

        self.assertEqual(
            len(ALLOWED),
            24,
        )


if __name__ == "__main__":

    unittest.main(verbosity=2)
