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

WORKER = runpy.run_path(
    str(BIN / "config-worker.py")
)

AUTH = runpy.run_path(
    str(BIN / "config-authorization.py")
)

FIXTURES = runpy.run_path(
    str(
        MODULE
        / "tests/test-config-authorized-transaction.py"
    )
)

ALLOWED = WORKER["native_fields"](BIN)

VALIDATE = WORKER["validate_request"]
DISPATCH = WORKER["dispatch"]

WorkerError = WORKER["WorkerError"]


class StructuredInputTests(unittest.TestCase):

    def document(self, gateway=None):

        return {
            "operation": "preview",
            "request": {},
            "gateway_request": (
                {"migrate": True}
                if gateway is None
                else gateway
            ),
        }

    def test_valid_structured_preview(self):

        result = VALIDATE(
            self.document(),
            ALLOWED,
        )

        self.assertEqual(
            result["gateway_request"],
            {"migrate": True},
        )

    def test_empty_structured_request(self):

        result = VALIDATE(
            self.document({}),
            ALLOWED,
        )

        self.assertEqual(
            result["gateway_request"],
            {},
        )

    def test_invalid_gateway_root_rejected(self):

        for value in (
            None, [], True, "{}", 1
        ):

            document = self.document()
            document["gateway_request"] = value

            with self.subTest(value=value):

                with self.assertRaises(WorkerError):

                    VALIDATE(document, ALLOWED)

    def test_invalid_gateway_field_rejected(self):

        with self.assertRaises(WorkerError):

            VALIDATE(
                self.document({
                    "upstream": {
                        "host": "10.0.0.20"
                    },
                }),
                ALLOWED,
            )

    def test_invalid_port_type_rejected(self):

        for value in (True, "5667", 0, 65536):

            with self.subTest(value=value):

                with self.assertRaises(WorkerError):

                    VALIDATE(
                        self.document({
                            "https_port": value,
                        }),
                        ALLOWED,
                    )

    def test_invalid_boolean_rejected(self):

        with self.assertRaises(WorkerError):

            VALIDATE(
                self.document({
                    "migrate": "true",
                }),
                ALLOWED,
            )

    def test_public_http_origin_rejected(self):

        with self.assertRaises(WorkerError):

            VALIDATE(
                self.document({
                    "custom": {
                        "action": "append",
                        "origins": [
                            "http://example.test"
                        ],
                    },
                }),
                ALLOWED,
            )

    def test_preview_confirmation_rejected(self):

        document = self.document()
        document["confirmation"] = "A" * 43

        with self.assertRaises(WorkerError):

            VALIDATE(document, ALLOWED)

    def test_structured_preview_dispatch(self):

        coordinator = Mock()

        DISPATCH(
            self.document(),
            coordinator,
            ALLOWED,
        )

        coordinator.preview.assert_called_once_with(
            {},
            gateway_request={"migrate": True},
        )

        coordinator.apply.assert_not_called()

    def test_structured_apply_dispatch(self):

        coordinator = Mock()

        document = self.document()
        document["operation"] = "apply"
        document["confirmation"] = "A" * 43

        DISPATCH(
            document,
            coordinator,
            ALLOWED,
        )

        coordinator.apply.assert_called_once_with(
            {},
            "A" * 43,
            gateway_request={"migrate": True},
        )

    def test_legacy_dispatch_unchanged(self):

        coordinator = Mock()

        DISPATCH(
            {
                "operation": "preview",
                "request": {},
            },
            coordinator,
            ALLOWED,
        )

        coordinator.preview.assert_called_once_with({})

    def test_mixed_legacy_gateway_rejected(self):

        with self.assertRaises(
            AUTH["AuthorizationError"]
        ):

            AUTH["normalize_combined_request"](
                {
                    "wizard_v2_gateway_debug":
                        "enabled",
                },
                {"migrate": True},
            )


class StructuredAuthorizationTests(unittest.TestCase):

    def setUp(self):

        self.fixture = FIXTURES[
            "AuthorizedTransactionTests"
        ]("test_preview_read_only")

        self.addCleanup(
            self.fixture.doCleanups
        )

        self.fixture.setUp()

        self.coordinator = self.fixture.coordinator
        self.tx = self.fixture.tx

        self.before_core = (
            self.tx.settings.read_bytes()
        )

        self.before_gateway = (
            self.tx.gateway.read_bytes()
        )

        self.source = json.loads(
            self.before_gateway
        )

    def preview(self, gateway, core=None):

        return self.coordinator.preview(
            core or {},
            gateway_request=gateway,
        )

    def apply(self, gateway, token=None, core=None):

        return self.coordinator.apply(
            core or {},
            token,
            gateway_request=gateway,
        )

    def current(self):

        return json.loads(
            self.tx.gateway.read_text()
        )

    def assert_original(self):

        self.assertEqual(
            self.tx.settings.read_bytes(),
            self.before_core,
        )

        self.assertEqual(
            self.tx.gateway.read_bytes(),
            self.before_gateway,
        )

    def migrate(self):

        request = {"migrate": True}

        result = self.preview(request)

        self.assertEqual(
            result["transaction"],
            "write-only",
        )

        self.apply(
            request,
            result["confirmation"],
        )

        self.assertEqual(
            self.current()["schema_version"],
            2,
        )

        return self.current()

    def test_migration_preview_read_only(self):

        result = self.preview({
            "migrate": True,
        })

        self.assertTrue(
            result["confirmation_required"]
        )

        self.assertEqual(
            result["gateway"]["source_version"],
            1,
        )

        self.assertEqual(
            result["gateway"]["target_version"],
            2,
        )

        self.assertFalse(
            result["gateway"]["restart_required"]
        )

        self.assertNotIn(
            "target",
            result["gateway"],
        )

        self.assert_original()

        self.tx.apply_frozen.assert_not_called()

    def test_migration_without_token_rejected(self):

        with self.assertRaises(ValueError):

            self.apply({"migrate": True})

        self.assert_original()

        self.tx.apply_frozen.assert_not_called()

    def test_migration_with_valid_token(self):

        self.migrate()

        self.assertEqual(
            self.tx.settings.read_bytes(),
            self.before_core,
        )

        self.tx.run.assert_not_called()

    def test_modified_request_rejected(self):

        request = {"migrate": True}

        token = self.preview(
            request
        )["confirmation"]

        changed = {
            "migrate": True,
            "debug": not self.source[
                "logging"
            ]["debug"],
        }

        with self.assertRaises(ValueError):

            self.apply(changed, token)

        self.assert_original()

    def test_token_replay_for_modified_state(self):

        request = {"migrate": True}

        token = self.preview(
            request
        )["confirmation"]

        self.apply(request, token)

        before = self.tx.gateway.read_bytes()

        with self.assertRaises(ValueError):

            self.apply(
                {
                    "debug": not self.current()[
                        "logging"
                    ]["debug"],
                },
                token,
            )

        self.assertEqual(
            self.tx.gateway.read_bytes(),
            before,
        )

    def test_expired_confirmation_rejected(self):

        request = {"migrate": True}

        token = self.preview(
            request
        )["confirmation"]

        self.fixture.clock += 3600

        with self.assertRaises(ValueError):

            self.apply(request, token)

        self.assert_original()

    def test_changed_configuration_rejected(self):

        request = {"migrate": True}

        token = self.preview(
            request
        )["confirmation"]

        self.tx.gateway.write_bytes(
            self.before_gateway + b"\n"
        )

        with self.assertRaises(ValueError):

            self.apply(request, token)

        self.tx.apply_frozen.assert_not_called()

    def test_preview_does_not_disclose_core(self):

        result = self.preview({
            "migrate": True,
        })

        encoded = json.dumps(result)

        self.assertNotIn(
            '"rpc-password"',
            encoded,
        )

        self.assertNotIn(
            '"rpc-username"',
            encoded,
        )

        self.assertNotIn(
            '"target"',
            encoded,
        )

    def test_migrated_noop_without_confirmation(self):

        self.migrate()

        result = self.apply({})

        self.assertEqual(
            result["status"],
            "unchanged",
        )

        self.assertEqual(
            result["transaction"],
            "noop",
        )

    def test_debug_change_after_migration(self):

        current = self.migrate()

        self.tx.run.reset_mock()

        request = {
            "debug": not current[
                "logging"
            ]["debug"],
        }

        preview = self.preview(request)

        self.assertEqual(
            preview["transaction"],
            "gateway-only",
        )

        self.apply(
            request,
            preview["confirmation"],
        )

        self.assertEqual(
            self.current()["logging"]["debug"],
            request["debug"],
        )

        self.assertEqual(
            self.tx.settings.read_bytes(),
            self.before_core,
        )

    def test_combined_core_and_gateway_transaction(self):

        self.migrate()

        request = {
            "debug": not self.current()[
                "logging"
            ]["debug"],
        }

        core = {
            "wizard_v2_performance_action":
                "modify",
            "wizard_v2_profile":
                "high",
        }

        preview = self.preview(
            request,
            core,
        )

        self.assertEqual(
            preview["transaction"],
            "full",
        )

        self.assertTrue(
            preview["actions"]["write_core"]
        )

        self.assertTrue(
            preview["actions"]["write_gateway"]
        )

        self.apply(
            request,
            preview["confirmation"],
            core,
        )

        self.assertEqual(
            self.current()["schema_version"],
            2,
        )

    def test_lifecycle_lock_held_during_apply(self):

        request = {"migrate": True}

        preview = self.preview(request)

        original = self.tx.apply_frozen

        def checked(plan):

            self.fixture.assert_lock_held()

            return original(plan)

        self.tx.apply_frozen = Mock(
            side_effect=checked
        )

        self.apply(
            request,
            preview["confirmation"],
        )

        self.tx.apply_frozen.assert_called_once()

    def test_legacy_token_not_valid_for_structured_request(self):

        token = self.fixture.preview()[
            "confirmation"
        ]

        with self.assertRaises(ValueError):

            self.apply(
                {"migrate": True},
                token,
            )

        self.assert_original()

    def test_gateway_request_is_not_mutated(self):

        request = {
            "migrate": True,
        }

        before = copy.deepcopy(request)

        self.preview(request)

        self.assertEqual(
            request,
            before,
        )

    def test_actual_worker_dispatch_migration(self):

        document = {
            "operation": "preview",
            "request": {},
            "gateway_request": {
                "migrate": True,
            },
        }

        result = DISPATCH(
            document,
            self.coordinator,
            ALLOWED,
        )

        self.assertTrue(result["ok"])

        token = result["result"]["confirmation"]

        document["operation"] = "apply"
        document["confirmation"] = token

        result = DISPATCH(
            document,
            self.coordinator,
            ALLOWED,
        )

        self.assertTrue(result["ok"])

        self.assertEqual(
            self.current()["schema_version"],
            2,
        )


if __name__ == "__main__":

    unittest.main(verbosity=2)
