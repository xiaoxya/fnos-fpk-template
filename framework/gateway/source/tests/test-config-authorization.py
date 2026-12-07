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
ROOT = MODULE.parents[1]

PKG = ROOT / "package/transmission-ee"
BIN = PKG / "app/bin"

module = runpy.run_path(
    str(BIN / "config-authorization.py")
)

Authorization = module[
    "ConfigurationAuthorization"
]

AuthorizationError = module[
    "AuthorizationError"
]

ConfirmationError = module[
    "ConfirmationError"
]

normalize = module["normalize_request"]
plan_digest = module["plan_digest"]


class AuthorizationTests(unittest.TestCase):

    def setUp(self):

        self.temp = tempfile.TemporaryDirectory()

        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name)

        config = self.root / "config"
        config.mkdir(mode=0o700)

        self.settings = config / "settings.json"
        self.gateway = config / "gateway.json"

        self.settings.write_text(
            '{"rpc-port":19091}'
        )

        self.gateway.write_text(
            '{"logging":{"debug":false}}'
        )

        self.clock = 1000.0

        self.kind = "gateway-only"

        self.origin = "https://192.168.1.10:5667"

        self.changed = []

        self.input = {
            "wizard_v2_gateway_debug": "enabled",
        }

        self.auth = Authorization(
            self.root,
            self.planner,
            clock=lambda: self.clock,
        )

    def planner(self, request):

        noop = self.kind == "noop"

        return {
            "transaction": self.kind,
            "core": {
                "changed_keys": list(self.changed),
                "credentials_changed": False,
            },
            "gateway": {
                "target": {
                    "gateway": {
                        "public_origins": [
                            self.origin
                        ],
                    },
                    "logging": {
                        "debug": (
                            request[
                                "wizard_gateway_debug"
                            ] == "enabled"
                        ),
                    },
                },
            },
            "actions": {
                "write_core": False,
                "write_gateway": not noop,
                "restart_core": False,
                "restart_gateway": not noop,
            },
        }

    def preview(self):

        return self.auth.preview(self.input)

    def token(self):

        return self.preview()["confirmation"]

    def test_normalization_filters_install_history(self):

        data = normalize({
            "wizard_rpc_password": "historical-secret",
            "wizard_rpc_username": "historical-user",
            "wizard_v2_gateway_debug": "enabled",
        })

        self.assertNotIn(
            "wizard_rpc_password",
            data,
        )

        self.assertNotIn(
            "wizard_rpc_username",
            data,
        )

        self.assertEqual(
            data["wizard_gateway_debug"],
            "enabled",
        )

    def test_active_credentials_rejected(self):

        with self.assertRaises(AuthorizationError):

            normalize({
                "wizard_v2_account_action": "modify",
                "wizard_v2_new_password":
                    "test-sensitive-password",
            })

    def test_preview_requires_confirmation(self):

        result = self.preview()

        self.assertTrue(
            result["confirmation_required"]
        )

        self.assertEqual(
            len(result["confirmation"]), 43
        )

    def test_preview_does_not_write_settings(self):

        before = self.settings.read_bytes()
        gateway = self.gateway.read_bytes()

        self.preview()

        self.assertEqual(
            self.settings.read_bytes(), before
        )

        self.assertEqual(
            self.gateway.read_bytes(), gateway
        )

    def test_noop_preview_requires_no_token(self):

        self.kind = "noop"

        result = self.preview()

        self.assertFalse(
            result["confirmation_required"]
        )

        self.assertIsNone(
            result["confirmation"]
        )

        self.assertFalse(
            self.auth.store.record.exists()
        )

    def test_noop_authorization(self):

        self.kind = "noop"

        plan = self.auth.authorize(
            self.input
        )

        self.assertEqual(
            plan["transaction"], "noop"
        )

    def test_change_requires_token(self):

        with self.assertRaises(AuthorizationError):

            self.auth.authorize(self.input)

    def test_valid_token_returns_exact_plan(self):

        token = self.token()

        expected = self.planner(
            normalize(self.input)
        )

        result = self.auth.authorize(
            self.input, token
        )

        self.assertEqual(result, expected)

    def test_replay_rejected(self):

        token = self.token()

        self.auth.authorize(
            self.input, token
        )

        with self.assertRaises(ConfirmationError):

            self.auth.authorize(
                self.input, token
            )

    def test_request_change_rejected(self):

        token = self.token()

        with self.assertRaises(ConfirmationError):

            self.auth.authorize({
                "wizard_v2_gateway_debug":
                    "disabled",
            }, token)

    def test_detected_origin_change_rejected(self):

        token = self.token()

        self.origin = (
            "https://192.168.1.20:5667"
        )

        with self.assertRaises(ConfirmationError):

            self.auth.authorize(
                self.input, token
            )

    def test_configuration_state_change_rejected(self):

        token = self.token()

        self.settings.write_text(
            '{"rpc-port":29091}'
        )

        with self.assertRaises(ConfirmationError):

            self.auth.authorize(
                self.input, token
            )

    def test_expiration_rejected(self):

        token = self.token()

        self.clock += 600

        with self.assertRaises(ConfirmationError):

            self.auth.authorize(
                self.input, token
            )

    def test_preview_invalidates_previous_token(self):

        first = self.token()
        second = self.token()

        with self.assertRaises(ConfirmationError):

            self.auth.authorize(
                self.input, first
            )

        self.auth.authorize(
            self.input, second
        )

    def test_credential_change_in_plan_rejected(self):

        self.changed = ["rpc-password"]

        with self.assertRaises(AuthorizationError):

            self.preview()

    def test_invalid_transaction_type_rejected(self):

        self.kind = "unknown"

        with self.assertRaises(AuthorizationError):

            self.preview()

    def test_inconsistent_noop_rejected(self):

        self.kind = "noop"
        self.changed = ["rpc-port"]

        with self.assertRaises(AuthorizationError):

            self.preview()

    def test_configuration_mutation_during_plan(self):

        original = self.planner

        def modifying_planner(request):

            self.settings.write_text(
                '{"rpc-port":29091}'
            )

            return original(request)

        self.auth.planner = modifying_planner

        with self.assertRaises(AuthorizationError):

            self.preview()

    def test_preview_excludes_complete_configuration(self):

        result = self.preview()

        self.assertNotIn("core", result)
        self.assertNotIn("gateway", result)

        self.assertIn("actions", result)
        self.assertIn("plan_digest", result)

    def test_plan_digest_deterministic(self):

        plan = self.planner(
            normalize(self.input)
        )

        self.assertEqual(
            plan_digest(plan),
            plan_digest(copy.deepcopy(plan)),
        )


class RealPlannerAuthorizationTests(unittest.TestCase):

    def setUp(self):

        source = (
            MODULE
            / "tests/test-wizard-planner-v2.py"
        )

        fixture_module = runpy.run_path(
            str(source)
        )

        self.fixture = fixture_module[
            "WizardPlannerV2Tests"
        ]("test_v2_default_submission")

        self.addCleanup(
            self.fixture.doCleanups
        )

        self.fixture.setUp()

        self.root = self.fixture.var

        self.auth = Authorization(
            self.root,
            self.planner,
        )

    def planner(self, request):

        env = dict(self.fixture.env)

        # The actual planner uses legacy field names.

        env.update(request)

        env["wizard_rpc_username"] = ""
        env["wizard_rpc_password"] = ""

        result = subprocess.run(
            [
                sys.executable,
                str(BIN / "config-planner.py"),
                "plan",
            ],
            env=env,
            cwd=self.root,
            capture_output=True,
            text=True,
            timeout=30,
        )

        self.assertEqual(
            result.returncode,
            0,
            result.stderr,
        )

        return json.loads(result.stdout)

    def debug_request(self):

        return {
            "wizard_v2_gateway_debug":
                self.fixture.opposite_debug(),
        }

    def test_real_default_noop(self):

        result = self.auth.preview({})

        self.assertEqual(
            result["transaction"], "noop"
        )

        self.assertIsNone(
            result["confirmation"]
        )

    def test_real_gateway_confirmation(self):

        request = self.debug_request()

        preview = self.auth.preview(request)

        self.assertEqual(
            preview["transaction"],
            "gateway-only",
        )

        self.assertEqual(
            preview["core_changed_keys"], []
        )

        plan = self.auth.authorize(
            request,
            preview["confirmation"],
        )

        self.assertEqual(
            plan["transaction"],
            "gateway-only",
        )

        self.assertFalse(
            plan["actions"]["restart_core"]
        )

    def test_real_historical_password_isolated(self):

        request = self.debug_request()

        request.update({
            "wizard_rpc_password":
                "historical-test-password",
            "wizard_profile": "balanced",
            "wizard_rpc_port": "9091",
        })

        preview = self.auth.preview(
            request
        )

        self.assertEqual(
            preview["transaction"],
            "gateway-only",
        )

        self.assertEqual(
            preview["core_changed_keys"],
            [],
        )

    def test_real_performance_confirmation(self):

        request = {
            "wizard_v2_performance_action":
                "modify",
            "wizard_v2_profile":
                "high",
        }

        preview = self.auth.preview(
            request
        )

        self.assertEqual(
            preview["transaction"], "full"
        )

        plan = self.auth.authorize(
            request,
            preview["confirmation"],
        )

        self.assertTrue(
            plan["actions"]["write_core"]
        )

        self.assertTrue(
            plan["actions"]["restart_core"]
        )

    def test_real_consumed_token_rejected(self):

        request = self.debug_request()

        preview = self.auth.preview(
            request
        )

        token = preview["confirmation"]

        self.auth.authorize(request, token)

        with self.assertRaises(ConfirmationError):

            self.auth.authorize(
                request,
                token,
            )


if __name__ == "__main__":

    unittest.main(verbosity=2)
