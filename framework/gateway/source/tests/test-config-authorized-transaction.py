#!/usr/bin/env python3

import copy
import fcntl
import json
import os
import runpy
import unittest

from pathlib import Path
from unittest.mock import Mock


MODULE = Path(__file__).resolve().parents[1]
ROOT = MODULE.parents[1]

BIN = ROOT / "package/transmission-ee/app/bin"

module = runpy.run_path(
    str(BIN / "config-authorized-transaction.py")
)

Coordinator = module["AuthorizedTransaction"]
Error = module["CoordinatorError"]

LockTimeout = module[
    "LifecycleLockTimeout"
]

lifecycle_lock = module[
    "lifecycle_lock"
]

planner_environment = module[
    "planner_environment"
]


class AuthorizedTransactionTests(unittest.TestCase):

    def setUp(self):

        fixtures = runpy.run_path(
            str(
                MODULE
                / "tests/test-frozen-transaction.py"
            )
        )

        self.fixture = fixtures[
            "FrozenTransactionTests"
        ]("test_full_frozen_transaction")

        self.addCleanup(
            self.fixture.doCleanups
        )

        self.fixture.setUp()

        self.tx = self.fixture.tx

        self.root = self.fixture.fixture.var

        self.clock = 1000.0

        self.coordinator = Coordinator(
            self.root,
            BIN,
            platform_environment=(
                self.fixture.fixture.env
            ),
            transaction_factory=(
                lambda root, base: self.tx
            ),
            clock=lambda: self.clock,
            lock_timeout=0.2,
        )

        self.input = {
            "wizard_v2_gateway_debug":
                self.fixture.fixture.opposite_debug()
        }

        self.performance = {
            "wizard_v2_performance_action":
                "modify",
            "wizard_v2_profile":
                "high",
        }

        self.original_core = (
            self.tx.settings.read_bytes()
        )

        self.original_gateway = (
            self.tx.gateway.read_bytes()
        )

        self.original_apply = self.tx.apply_frozen

        self.tx.apply_frozen = Mock(
            wraps=self.original_apply
        )

        # Both authorization and confirmation exceptions
        # are ValueError subclasses.

        self.rejection = ValueError

    def preview(self, source=None):

        return self.coordinator.preview(
            self.input
            if source is None
            else source
        )

    def token(self, source=None):

        return self.preview(
            source
        )["confirmation"]

    def apply(self, token=None, source=None):

        return self.coordinator.apply(
            self.input
            if source is None
            else source,
            token,
        )

    def assert_original_configuration(self):

        self.assertEqual(
            self.tx.settings.read_bytes(),
            self.original_core,
        )

        self.assertEqual(
            self.tx.gateway.read_bytes(),
            self.original_gateway,
        )

    def assert_lock_held(self):

        path = self.root / "lifecycle.lock"

        with path.open("rb") as lock:

            with self.assertRaises(
                BlockingIOError
            ):

                fcntl.flock(
                    lock.fileno(),
                    fcntl.LOCK_EX
                    | fcntl.LOCK_NB,
                )

    def test_preview_read_only(self):

        result = self.preview()

        self.assertEqual(
            result["transaction"],
            "gateway-only",
        )

        self.assertTrue(
            result["confirmation_required"]
        )

        self.assertEqual(
            len(result["confirmation"]),
            43,
        )

        self.assert_original_configuration()

        self.tx.apply_frozen.assert_not_called()

        self.tx.run.assert_not_called()

    def test_noop_without_confirmation(self):

        result = self.apply(
            source={}
        )

        self.assertEqual(
            result["status"],
            "unchanged",
        )

        self.tx.apply_frozen.assert_not_called()

        self.tx.run.assert_not_called()

    def test_missing_confirmation_rejected(self):

        with self.assertRaises(
            self.rejection
        ):

            self.apply()

        self.tx.apply_frozen.assert_not_called()

        self.assert_original_configuration()

    def test_gateway_only_commit(self):

        result = self.apply(
            self.token()
        )

        self.assertEqual(
            result,
            {
                "status": "committed",
                "transaction": "gateway-only",
            },
        )

        self.assertEqual(
            self.tx.settings.read_bytes(),
            self.original_core,
        )

        self.assertNotEqual(
            self.tx.gateway.read_bytes(),
            self.original_gateway,
        )

        self.assertFalse(any(
            action in (
                "core-start",
                "core-stop",
            )
            for _, action in self.fixture.calls
        ))

        self.tx.apply_frozen.assert_called_once()

    def test_full_frozen_commit(self):

        result = self.apply(
            self.token(self.performance),
            self.performance,
        )

        self.assertEqual(
            result["transaction"],
            "full",
        )

        current = json.loads(
            self.tx.settings.read_text()
        )

        self.assertEqual(
            current["cache-size-mb"],
            512,
        )

        self.tx.apply_frozen.assert_called_once()

    def test_apply_lock_held_during_execution(self):

        token = self.token()

        def checked_apply(plan):

            self.assert_lock_held()

            return self.original_apply(plan)

        self.tx.apply_frozen.side_effect = (
            checked_apply
        )

        self.apply(token)

    def test_lock_held_during_preview(self):

        original = (
            self.coordinator.authorization.planner
        )

        def checked_planner(request):

            self.assert_lock_held()

            return original(request)

        self.coordinator.authorization.planner = (
            checked_planner
        )

        self.preview()

    def test_lock_released_after_success(self):

        self.apply(
            self.token()
        )

        with lifecycle_lock(
            self.root,
            timeout=0,
        ):

            pass

    def test_lock_released_after_rejection(self):

        with self.assertRaises(
            self.rejection
        ):

            self.apply()

        with lifecycle_lock(
            self.root,
            timeout=0,
        ):

            pass

    def test_busy_lock_rejected(self):

        with lifecycle_lock(self.root):

            with self.assertRaises(
                LockTimeout
            ):

                self.preview()

        self.tx.apply_frozen.assert_not_called()

    def test_expired_token_rejected(self):

        token = self.token()

        self.clock += 600

        with self.assertRaises(
            self.rejection
        ):

            self.apply(token)

        self.tx.apply_frozen.assert_not_called()

    def test_wrong_token_rejected(self):

        token = self.token()

        wrong = (
            "A" * 43
            if token != "A" * 43
            else "B" * 43
        )

        with self.assertRaises(
            self.rejection
        ):

            self.apply(wrong)

        self.tx.apply_frozen.assert_not_called()

    def test_state_change_rejected(self):

        token = self.token()

        current = json.loads(
            self.tx.settings.read_text()
        )

        current["speed-limit-down"] = 4321

        self.tx.settings.write_text(
            json.dumps(current)
        )

        with self.assertRaises(
            self.rejection
        ):

            self.apply(token)

        self.tx.apply_frozen.assert_not_called()

    def test_request_change_rejected(self):

        token = self.token()

        with self.assertRaises(
            self.rejection
        ):

            self.apply(
                token,
                self.performance,
            )

        self.tx.apply_frozen.assert_not_called()

    def test_credential_change_rejected(self):

        with self.assertRaises(
            self.rejection
        ):

            self.preview({
                "wizard_v2_account_action":
                    "modify",
                "wizard_v2_new_password":
                    "RegressionOnlyPassword123!",
            })

        self.tx.apply_frozen.assert_not_called()

    def test_historical_password_ignored(self):

        source = dict(self.input)

        source.update({
            "wizard_rpc_password":
                "historical-test-password",
            "wizard_rpc_username":
                "historical-test-user",
            "wizard_rpc_port":
                "9091",
        })

        result = self.preview(source)

        self.assertEqual(
            result["transaction"],
            "gateway-only",
        )

        self.apply(
            result["confirmation"],
            source,
        )

        self.assertEqual(
            self.tx.settings.read_bytes(),
            self.original_core,
        )

    def test_failed_transaction_consumes_token(self):

        token = self.token()

        self.fixture.fail_gateway_start = 1

        with self.assertRaises(
            self.fixture.Error
        ):

            self.apply(token)

        self.assert_original_configuration()

        self.assertEqual(
            self.tx.apply_frozen.call_count,
            1,
        )

        with self.assertRaises(
            self.rejection
        ):

            self.apply(token)

        self.assertEqual(
            self.tx.apply_frozen.call_count,
            1,
        )

    def test_runtime_writeback_preserved(self):

        token = self.token(
            self.performance
        )

        self.fixture.flush_settings = {
            "speed-limit-down": 1234,
            "rpc-password":
                "{test-runtime-hash}",
        }

        self.apply(
            token,
            self.performance,
        )

        current = json.loads(
            self.tx.settings.read_text()
        )

        self.assertEqual(
            current["cache-size-mb"],
            512,
        )

        self.assertEqual(
            current["speed-limit-down"],
            1234,
        )

        self.assertEqual(
            current["rpc-password"],
            "{test-runtime-hash}",
        )

    def test_consumed_token_cannot_restore_old_state(self):

        token = self.token()

        self.apply(token)

        # Simulate a subsequent independent change
        # restoring the previous Gateway configuration.

        self.tx.gateway.write_bytes(
            self.original_gateway
        )

        with self.assertRaises(
            self.rejection
        ):

            self.apply(token)

        self.assertEqual(
            self.tx.apply_frozen.call_count,
            1,
        )

    def test_planner_environment_isolation(self):

        authorization = runpy.run_path(
            str(
                BIN
                / "config-authorization.py"
            )
        )

        request = authorization[
            "normalize_request"
        ](self.input)

        platform = dict(
            self.fixture.fixture.env
        )

        platform.update({
            "LD_LIBRARY_PATH": "/unsafe/lib",
            "LD_PRELOAD": "/unsafe/library.so",
            "PYTHONPATH": "/unsafe/python",
            "BASH_ENV": "/unsafe/bash",
            "wizard_rpc_password": "historical",
            "TRIM_PKGVAR": "/unsafe/data",
        })

        environment = planner_environment(
            self.root,
            BIN,
            platform,
            request,
        )

        for key in (
            "LD_LIBRARY_PATH",
            "LD_PRELOAD",
            "PYTHONPATH",
            "BASH_ENV",
        ):

            self.assertNotIn(
                key,
                environment,
            )

        self.assertEqual(
            environment["TRIM_PKGVAR"],
            str(self.root.resolve()),
        )

        self.assertEqual(
            environment["wizard_rpc_password"],
            "",
        )

    def test_symlink_lock_rejected(self):

        path = self.root / "lifecycle.lock"

        path.unlink(missing_ok=True)

        target = self.root / "protected-file"

        target.write_text("unchanged")

        path.symlink_to(target)

        with self.assertRaises(OSError):

            self.preview()

        self.assertEqual(
            target.read_text(),
            "unchanged",
        )

    def test_unsafe_lock_permissions_rejected(self):

        path = self.root / "lifecycle.lock"

        path.touch()
        path.chmod(0o666)

        with self.assertRaises(Error):

            self.preview()

        self.tx.apply_frozen.assert_not_called()


if __name__ == "__main__":

    unittest.main(verbosity=2)
