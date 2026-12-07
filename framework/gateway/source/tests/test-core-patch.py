#!/usr/bin/env python3

import copy
import json
import runpy
import unittest

from pathlib import Path


MODULE = Path(__file__).resolve().parents[1]
ROOT = MODULE.parents[1]

BIN = ROOT / "package/transmission-ee/app/bin"

module = runpy.run_path(
    str(BIN / "core-patch.py")
)

Error = module["CorePatchError"]
Conflict = module["CorePatchConflict"]

build_patch = module["build_patch"]
merge_patch = module["merge_patch"]
merge_plan = module["merge_plan"]
validate_patch = module["validate_patch"]
validate_plan_patch = module["validate_plan_patch"]


class CorePatchTests(unittest.TestCase):

    def setUp(self):

        self.old = {
            "rpc-port": 19091,
            "peer-port": 41413,
            "rpc-authentication-required": True,
            "rpc-username": "testuser",
            "rpc-password": "{test-password-hash}",
            "cache-size-mb": 128,
            "peer-limit-global": 500,
            "download-queue-enabled": True,
            "speed-limit-down": 100,
        }

        self.new = copy.deepcopy(self.old)
        self.new["cache-size-mb"] = 512

    def patch(self):

        return build_patch(
            self.old,
            self.new,
        )["patch"]

    def plan(self):

        result = build_patch(
            self.old,
            self.new,
        )

        return {
            **result,
            "changed": True,
            "restart_required": True,
            "changed_keys": [
                "cache-size-mb"
            ],
            "credentials_changed": False,
            "rpc_port": 19091,
            "peer_port": 41413,
        }

    def test_no_change(self):

        result = build_patch(
            self.old,
            self.old,
        )

        self.assertEqual(
            result["patch"], {}
        )

        self.assertTrue(
            result["patch_complete"]
        )

    def test_single_field_patch(self):

        result = build_patch(
            self.old,
            self.new,
        )

        self.assertTrue(
            result["patch_complete"]
        )

        self.assertEqual(
            result["patch"],
            {
                "cache-size-mb": {
                    "before_exists": True,
                    "before": 128,
                    "after_exists": True,
                    "after": 512,
                }
            },
        )

    def test_multiple_field_patch(self):

        self.new["peer-limit-global"] = 1000

        patch = self.patch()

        self.assertEqual(
            set(patch),
            {
                "cache-size-mb",
                "peer-limit-global",
            },
        )

    def test_missing_original_field(self):

        self.old.pop("cache-size-mb")

        patch = self.patch()

        self.assertFalse(
            patch["cache-size-mb"]
            ["before_exists"]
        )

        self.assertIsNone(
            patch["cache-size-mb"]["before"]
        )

        merged = merge_patch(
            self.old, patch
        )

        self.assertEqual(
            merged["cache-size-mb"], 512
        )

    def test_field_deletion_rejected(self):

        self.new.pop("cache-size-mb")

        with self.assertRaises(Error):

            build_patch(
                self.old, self.new
            )

    def test_credentials_excluded(self):

        self.new["rpc-password"] = (
            "new-secret-password"
        )

        result = build_patch(
            self.old, self.new
        )

        self.assertFalse(
            result["patch_complete"]
        )

        encoded = json.dumps(result)

        self.assertNotIn(
            "new-secret-password",
            encoded,
        )

        self.assertNotIn(
            "{test-password-hash}",
            encoded,
        )

        self.assertNotIn(
            "rpc-password",
            result["patch"],
        )

    def test_username_excluded(self):

        self.new["rpc-username"] = "newuser"

        result = build_patch(
            self.old, self.new
        )

        self.assertFalse(
            result["patch_complete"]
        )

        self.assertNotIn(
            "newuser",
            json.dumps(result),
        )

    def test_unknown_changed_field_incomplete(self):

        self.new["speed-limit-down"] = 200

        result = build_patch(
            self.old, self.new
        )

        self.assertFalse(
            result["patch_complete"]
        )

        self.assertNotIn(
            "speed-limit-down",
            result["patch"],
        )

    def test_merge_preserves_unrelated_changes(self):

        current = copy.deepcopy(self.old)

        current["speed-limit-down"] = 999

        merged = merge_patch(
            current,
            self.patch(),
        )

        self.assertEqual(
            merged["cache-size-mb"], 512
        )

        self.assertEqual(
            merged["speed-limit-down"], 999
        )

    def test_merge_preserves_password_hash(self):

        current = copy.deepcopy(self.old)

        current["rpc-password"] = (
            "{updated-runtime-hash}"
        )

        merged = merge_patch(
            current,
            self.patch(),
        )

        self.assertEqual(
            merged["rpc-password"],
            "{updated-runtime-hash}",
        )

    def test_conflicting_field_rejected(self):

        current = copy.deepcopy(self.old)

        current["cache-size-mb"] = 256

        with self.assertRaises(Conflict):

            merge_patch(
                current,
                self.patch(),
            )

    def test_conflicting_field_presence_rejected(self):

        current = copy.deepcopy(self.old)

        current.pop("cache-size-mb")

        with self.assertRaises(Conflict):

            merge_patch(
                current,
                self.patch(),
            )

    def test_already_applied_target(self):

        merged = merge_patch(
            self.new,
            self.patch(),
        )

        self.assertEqual(
            merged,
            self.new,
        )

    def test_merge_does_not_mutate_inputs(self):

        original = copy.deepcopy(self.old)
        patch = self.patch()
        saved_patch = copy.deepcopy(patch)

        merge_patch(
            self.old,
            patch,
        )

        self.assertEqual(
            self.old,
            original,
        )

        self.assertEqual(
            patch,
            saved_patch,
        )

    def test_conflict_does_not_partially_merge(self):

        self.new["peer-limit-global"] = 1000

        current = copy.deepcopy(self.old)
        current["peer-limit-global"] = 800

        original = copy.deepcopy(current)

        with self.assertRaises(Conflict):

            merge_patch(
                current,
                self.patch(),
            )

        self.assertEqual(
            current,
            original,
        )

    def test_injected_credential_field_rejected(self):

        patch = self.patch()

        patch["rpc-password"] = {
            "before_exists": True,
            "before": "old-test-password",
            "after_exists": True,
            "after": "new-test-password",
        }

        with self.assertRaises(Error):
            validate_patch(patch)

    def test_boolean_integer_confusion_rejected(self):

        patch = self.patch()

        patch["cache-size-mb"]["after"] = True

        with self.assertRaises(Error):
            validate_patch(patch)

    def test_invalid_presence_flag_rejected(self):

        patch = self.patch()

        patch["cache-size-mb"][
            "before_exists"
        ] = 1

        with self.assertRaises(Error):
            validate_patch(patch)

    def test_redundant_patch_rejected(self):

        patch = self.patch()

        patch["cache-size-mb"]["after"] = 128

        with self.assertRaises(Error):
            validate_patch(patch)

    def test_incomplete_plan_rejected(self):

        plan = self.plan()

        plan["patch_complete"] = False

        with self.assertRaises(Error):
            validate_plan_patch(plan)

    def test_plan_coverage_mismatch_rejected(self):

        plan = self.plan()

        plan["changed_keys"].append(
            "rpc-port"
        )

        with self.assertRaises(Error):
            validate_plan_patch(plan)

    def test_complete_plan_merge(self):

        merged = merge_plan(
            self.old,
            self.plan(),
        )

        self.assertEqual(
            merged["cache-size-mb"],
            512,
        )

        self.assertEqual(
            merged["rpc-port"],
            19091,
        )

    def test_unplanned_rpc_port_change_rejected(self):

        current = copy.deepcopy(self.old)

        current["rpc-port"] = 29091

        with self.assertRaises(Conflict):

            merge_plan(
                current,
                self.plan(),
            )

    def test_unplanned_peer_port_change_rejected(self):

        current = copy.deepcopy(self.old)

        current["peer-port"] = 51413

        with self.assertRaises(Conflict):

            merge_plan(
                current,
                self.plan(),
            )

    def test_authentication_disable_rejected(self):

        current = copy.deepcopy(self.old)

        current[
            "rpc-authentication-required"
        ] = False

        with self.assertRaises(Error):

            merge_plan(
                current,
                self.plan(),
            )


class RealCorePatchTests(unittest.TestCase):

    def setUp(self):

        fixture_module = runpy.run_path(
            str(
                MODULE
                / "tests/test-wizard-planner-v2.py"
            )
        )

        self.fixture = fixture_module[
            "WizardPlannerV2Tests"
        ]("test_v2_default_submission")

        self.addCleanup(
            self.fixture.doCleanups
        )

        self.fixture.setUp()

    def performance_plan(self):

        return self.fixture.execute_plan({
            "wizard_v2_performance_action":
                "modify",
            "wizard_v2_profile": "high",
        })

    def test_real_noop_empty_patch(self):

        plan = self.fixture.execute_plan({})

        self.assertEqual(
            plan["transaction"], "noop"
        )

        self.assertEqual(
            plan["core"]["patch"], {}
        )

        self.assertTrue(
            plan["core"]["patch_complete"]
        )

    def test_real_performance_target_values(self):

        core = self.performance_plan()["core"]

        expected = {
            "cache-size-mb": 512,
            "peer-limit-global": 1000,
            "peer-limit-per-torrent": 150,
            "download-queue-size": 10,
            "upload-slots-per-torrent": 16,
        }

        actual = {
            key: value["after"]
            for key, value in core["patch"].items()
        }

        self.assertEqual(
            actual,
            expected,
        )

        validate_plan_patch(core)

    def test_real_performance_merge(self):

        plan = self.performance_plan()

        current = json.loads(
            self.fixture.settings.read_text()
        )

        current["speed-limit-down"] = 4321

        merged = merge_plan(
            current,
            plan["core"],
        )

        self.assertEqual(
            merged["cache-size-mb"], 512
        )

        self.assertEqual(
            merged["speed-limit-down"], 4321
        )

        self.assertEqual(
            merged["rpc-password"],
            current["rpc-password"],
        )

    def test_real_gateway_only_empty_patch(self):

        plan = self.fixture.execute_plan({
            "wizard_v2_gateway_debug":
                self.fixture.opposite_debug(),
        })

        self.assertEqual(
            plan["transaction"],
            "gateway-only",
        )

        self.assertEqual(
            plan["core"]["patch"], {}
        )

        self.assertTrue(
            plan["core"]["patch_complete"]
        )

    def test_real_credential_patch_incomplete(self):

        plan = self.fixture.execute_plan({
            "wizard_v2_account_action": "modify",
            "wizard_v2_new_password":
                "NewRegressionPassword123!",
        })

        core = plan["core"]

        self.assertTrue(
            core["credentials_changed"]
        )

        self.assertFalse(
            core["patch_complete"]
        )

        self.assertNotIn(
            "rpc-password",
            core["patch"],
        )

        self.assertNotIn(
            "NewRegressionPassword123!",
            json.dumps(core),
        )

        with self.assertRaises(Error):
            validate_plan_patch(core)


if __name__ == "__main__":

    unittest.main(verbosity=2)
