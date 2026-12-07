#!/usr/bin/env python3

import copy
import json
import runpy
import socket
import subprocess
import sys
import unittest

from pathlib import Path


MODULE = Path(__file__).resolve().parents[1]
ROOT = MODULE.parents[1]

BIN = ROOT / "package/transmission-ee/app/bin"

WRITER = runpy.run_path(
    str(BIN / "core-frozen-writer.py")
)

PERFORMANCE = {
    "cache-size-mb",
    "peer-limit-global",
    "peer-limit-per-torrent",
    "download-queue-size",
    "upload-slots-per-torrent",
}


class CoreIncrementalTests(unittest.TestCase):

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

        self.settings = self.fixture.settings

        self.settings.parent.chmod(0o700)

        self.baseline = json.loads(
            self.settings.read_text()
        )

        self.baseline["rpc-password"] = (
            "{incremental-test-hash}"
        )

        self.write(self.baseline)

    def write(self, document):

        self.settings.write_text(
            json.dumps(
                document,
                indent=4,
            ) + "\n"
        )

        self.settings.chmod(0o600)

    def change(self, **fields):

        current = json.loads(
            self.settings.read_text()
        )

        current.update(fields)

        self.write(current)

    def remove(self, key):

        current = json.loads(
            self.settings.read_text()
        )

        current.pop(key, None)

        self.write(current)

    def plan(self, request=None):

        before = self.settings.read_bytes()

        result = self.fixture.execute_plan(
            request or {}
        )

        self.assertEqual(
            self.settings.read_bytes(),
            before,
        )

        return result

    def debug(self):

        return {
            "wizard_v2_gateway_debug":
                self.fixture.opposite_debug(),
        }

    def performance(self):

        return {
            "wizard_v2_performance_action": "modify",
            "wizard_v2_profile": "high",
        }

    def assert_core_unchanged(self, request=None):

        plan = self.plan(request)

        self.assertEqual(
            plan["core"]["changed_keys"],
            [],
        )

        self.assertTrue(
            plan["core"]["patch_complete"]
        )

        self.assertEqual(
            plan["core"]["patch"], {}
        )

        return plan

    def apply_frozen(self, request):

        plan = self.plan(request)

        result = WRITER["apply_frozen"](
            self.settings,
            plan["core"],
            port_probe=lambda port, udp=False: True,
        )

        self.assertTrue(result["written"])

        return json.loads(
            self.settings.read_text()
        )

    def test_baseline_noop(self):

        plan = self.assert_core_unchanged()

        self.assertEqual(
            plan["transaction"], "noop"
        )

    def test_loopback_preserved(self):

        self.change(
            **{"rpc-bind-address": "127.0.0.1"}
        )

        self.assert_core_unchanged()

    def test_gateway_loopback_preserved(self):

        self.change(
            **{"rpc-bind-address": "127.0.0.1"}
        )

        plan = self.assert_core_unchanged(
            self.debug()
        )

        self.assertEqual(
            plan["transaction"], "gateway-only"
        )

    def test_disabled_queue_preserved(self):

        self.change(
            **{"download-queue-enabled": False}
        )

        self.assert_core_unchanged()

    def test_gateway_disabled_queue_preserved(self):

        self.change(
            **{"download-queue-enabled": False}
        )

        self.assert_core_unchanged(self.debug())

    def test_rpc_whitelist_preserved(self):

        self.change(
            **{
                "rpc-whitelist-enabled": True,
                "rpc-whitelist": "127.0.0.1",
            }
        )

        self.assert_core_unchanged()

    def test_disabled_security_preserved(self):

        self.change(
            **{"anti-brute-force-enabled": False}
        )

        self.assert_core_unchanged()

    def test_custom_threshold_preserved(self):

        self.change(
            **{"anti-brute-force-threshold": 25}
        )

        self.assert_core_unchanged()

    def test_port_forwarding_preserved(self):

        self.change(
            **{"port-forwarding-enabled": True}
        )

        self.assert_core_unchanged(self.debug())

    def test_message_level_preserved(self):

        self.change(
            **{"message-level": 1}
        )

        self.assert_core_unchanged(self.debug())

    def test_missing_message_level_not_added(self):

        self.remove("message-level")

        self.assert_core_unchanged()

    def test_missing_host_whitelist_not_added(self):

        self.remove("rpc-host-whitelist")

        self.assert_core_unchanged(self.debug())

    def test_missing_forwarding_not_added(self):

        self.remove("port-forwarding-enabled")

        self.assert_core_unchanged()

    def test_missing_download_mount_gateway_only(self):

        missing = (
            self.fixture.var
            / "unavailable-downloads"
        )

        self.change(
            **{"download-dir": str(missing)}
        )

        plan = self.assert_core_unchanged(
            self.debug()
        )

        self.assertEqual(
            plan["transaction"], "gateway-only"
        )

    def test_missing_incomplete_directory_preserved(self):

        missing = (
            self.fixture.var
            / "unavailable-incomplete"
        )

        self.change(
            **{
                "incomplete-dir-enabled": True,
                "incomplete-dir": str(missing),
            }
        )

        self.assert_core_unchanged(self.debug())

        self.assertFalse(missing.exists())

    def test_performance_preserves_queue_switch(self):

        self.change(
            **{"download-queue-enabled": False}
        )

        plan = self.plan(self.performance())

        self.assertEqual(
            set(plan["core"]["changed_keys"]),
            PERFORMANCE,
        )

        result = self.apply_frozen(
            self.performance()
        )

        self.assertIs(
            result["download-queue-enabled"],
            False,
        )

    def test_performance_preserves_loopback(self):

        self.change(
            **{"rpc-bind-address": "127.0.0.1"}
        )

        plan = self.plan(self.performance())

        self.assertEqual(
            set(plan["core"]["changed_keys"]),
            PERFORMANCE,
        )

        result = self.apply_frozen(
            self.performance()
        )

        self.assertEqual(
            result["rpc-bind-address"],
            "127.0.0.1",
        )

    def test_random_peer_port_preserved(self):

        self.change(
            **{"peer-port-random-on-start": True}
        )

        self.assert_core_unchanged()

        result = self.apply_frozen(
            self.performance()
        )

        self.assertIs(
            result["peer-port-random-on-start"],
            True,
        )

    def test_explicit_security_disable(self):

        plan = self.plan({
            "wizard_v2_security_action": "modify",
            "wizard_v2_security": "disabled",
        })

        self.assertEqual(
            plan["core"]["changed_keys"],
            ["anti-brute-force-enabled"],
        )

    def test_existing_credentials_preserved(self):

        self.change(
            **{
                "rpc-username": "existing-admin",
                "rpc-password": "{runtime-hash}",
            }
        )

        self.assert_core_unchanged(self.debug())

        result = self.apply_frozen(
            self.performance()
        )

        self.assertEqual(
            result["rpc-username"],
            "existing-admin",
        )

        self.assertEqual(
            result["rpc-password"],
            "{runtime-hash}",
        )

    def test_frozen_performance_unavailable_storage(self):

        missing = (
            self.fixture.var
            / "not-mounted"
        )

        self.change(
            **{"download-dir": str(missing)}
        )

        result = self.apply_frozen(
            self.performance()
        )

        self.assertEqual(
            result["cache-size-mb"], 512
        )

        self.assertFalse(missing.exists())

    def test_frozen_performance_no_directory_creation(self):

        missing = (
            self.fixture.var
            / "missing-incomplete"
        )

        self.change(
            **{
                "incomplete-dir-enabled": True,
                "incomplete-dir": str(missing),
            }
        )

        self.apply_frozen(self.performance())

        self.assertFalse(missing.exists())

    def test_custom_single_performance_field(self):

        plan = self.plan({
            "wizard_v2_performance_action": "modify",
            "wizard_v2_profile": "custom",
            "wizard_v2_cache": "256",
        })

        self.assertEqual(
            plan["core"]["changed_keys"],
            ["cache-size-mb"],
        )

    def test_missing_optional_fields_preserved_on_write(self):

        for key in (
            "message-level",
            "rpc-host-whitelist",
            "port-forwarding-enabled",
        ):
            self.remove(key)

        result = self.apply_frozen(
            self.performance()
        )

        for key in (
            "message-level",
            "rpc-host-whitelist",
            "port-forwarding-enabled",
        ):
            self.assertNotIn(key, result)

    def test_explicit_peer_port_disables_random_mode(self):

        self.change(
            **{"peer-port-random-on-start": True}
        )

        port = self.baseline["peer-port"]

        plan = self.plan({
            "wizard_v2_network_action": "modify",
            "wizard_v2_peer_port": str(port),
        })

        self.assertEqual(
            plan["core"]["changed_keys"],
            ["peer-port-random-on-start"],
        )

    def test_enable_security_preserves_threshold(self):

        self.change(
            **{
                "anti-brute-force-enabled": False,
                "anti-brute-force-threshold": 25,
            }
        )

        plan = self.plan({
            "wizard_v2_security_action": "modify",
            "wizard_v2_security": "enabled",
        })

        self.assertEqual(
            plan["core"]["changed_keys"],
            ["anti-brute-force-enabled"],
        )

    def test_missing_security_defaults_not_added(self):

        self.remove("anti-brute-force-enabled")
        self.remove("anti-brute-force-threshold")

        self.assert_core_unchanged()

    def test_type_sensitive_comparison(self):

        same = WRITER["same_configuration"]

        self.assertFalse(
            same({"value": True}, {"value": 1})
        )

        self.assertFalse(
            same({"value": False}, {"value": 0})
        )

        self.assertTrue(
            same(
                {"a": 1, "b": 2},
                {"b": 2, "a": 1},
            )
        )

    def test_authentication_disabled_rejected(self):

        self.change(
            **{"rpc-authentication-required": False}
        )

        before = self.settings.read_bytes()

        result = subprocess.run(
            [
                sys.executable,
                str(BIN / "manage-config.py"),
                "plan",
            ],
            env=self.fixture.env,
            capture_output=True,
        )

        self.assertNotEqual(
            result.returncode, 0
        )

        self.assertEqual(
            self.settings.read_bytes(), before
        )

    def test_explicit_invalid_storage_rejected(self):

        before = self.settings.read_bytes()

        env = dict(self.fixture.env)

        env["wizard_download_dir"] = str(
            self.fixture.var / "not-mounted"
        )

        result = subprocess.run(
            [
                sys.executable,
                str(BIN / "manage-config.py"),
                "plan",
            ],
            env=env,
            capture_output=True,
        )

        self.assertNotEqual(
            result.returncode, 0
        )

        self.assertEqual(
            self.settings.read_bytes(), before
        )

    def test_legacy_noop_does_not_rewrite(self):

        before = self.settings.read_bytes()

        inode = self.settings.stat().st_ino
        mtime = self.settings.stat().st_mtime_ns

        result = subprocess.run(
            [
                sys.executable,
                str(BIN / "manage-config.py"),
                "apply",
            ],
            env=self.fixture.env,
            capture_output=True,
        )

        self.assertEqual(
            result.returncode, 0
        )

        self.assertEqual(
            self.settings.read_bytes(), before
        )

        self.assertEqual(
            self.settings.stat().st_ino, inode
        )

        self.assertEqual(
            self.settings.stat().st_mtime_ns, mtime
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
