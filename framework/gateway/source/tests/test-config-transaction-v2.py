#!/usr/bin/env python3

import json
import os
import shutil
import subprocess
import tempfile
import unittest

from pathlib import Path


MODULE = Path(__file__).resolve().parents[1]
ROOT = MODULE.parents[1]

BIN = (
    ROOT
    / "package/transmission-ee/app/bin"
)


class TransactionV2Tests(unittest.TestCase):

    def setUp(self):

        self.temp = tempfile.TemporaryDirectory()

        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name)

        self.app = self.root / "app"
        self.var = self.root / "var"

        self.bin = self.app / "bin"

        self.bin.mkdir(parents=True)
        self.var.mkdir()

        for name in (
            "wizard-input.py", "mutation-process.py",
            "config-transaction-v2",
            "config-transaction-v2.py",
        ):

            shutil.copy2(
                BIN / name,
                self.bin / name,
            )

        self.error = self.root / "platform-error"

        self.env = {
            "PATH": "/nonexistent",
            "TRIM_APPDEST": str(self.app),
            "TRIM_PKGVAR": str(self.var),
            "TRIM_APP_STATUS": "CONFIG",
            "TRIM_TEMP_LOGFILE": str(self.error),
            "LD_LIBRARY_PATH": "/nonexistent",
            "LD_PRELOAD": "",
        }

        # Replace the real transaction with a harmless
        # test probe. No actual service is controlled.

        probe = self.bin / "config-transaction"

        probe.write_text(
            """#!/bin/bash
exec /usr/bin/python3 - <<'PROBE'
import json
import os
import subprocess
import sys

from pathlib import Path

var = Path(os.environ["TRIM_PKGVAR"])

result = subprocess.run(
    [
        "/usr/bin/flock",
        "--nonblock",
        "--exclusive",
        str(var / "lifecycle.lock"),
        "/usr/bin/true",
    ],
    capture_output=True,
)

(var / "probe-executed").touch()

print(json.dumps({
    "lock_held": result.returncode == 1,
    "path": os.environ.get("PATH"),
    "ld_library_path": "LD_LIBRARY_PATH" in os.environ,
    "ld_preload": "LD_PRELOAD" in os.environ,
    "legacy_password_empty":
        os.environ.get("wizard_rpc_password") == "",
    "expected_test_password":
        os.environ.get("wizard_rpc_password")
        == "test-new-password",
    "username": os.environ.get("wizard_rpc_username"),
    "rpc_port": os.environ.get("wizard_rpc_port"),
    "peer_port": os.environ.get("wizard_peer_port"),
    "profile": os.environ.get("wizard_profile"),
    "gateway_debug": os.environ.get("wizard_gateway_debug"),
    "gateway_mode": os.environ.get("wizard_gateway_mode"),
    "app_status": os.environ.get("TRIM_APP_STATUS"),
    "v2_fields_present": any(
        name.startswith("wizard_v2_")
        for name in os.environ
    ),
}))

sys.exit(int(os.environ.get("PROBE_EXIT_CODE", "0")))
PROBE
"""
        )

        probe.chmod(0o755)

    def execute(self):

        return subprocess.run(
            [
                "/bin/bash",
                str(
                    self.bin
                    / "config-transaction-v2"
                ),
            ],
            cwd=self.root,
            env=self.env,
            capture_output=True,
            text=True,
            timeout=15,
        )

    def successful_result(self):

        result = self.execute()

        self.assertEqual(
            result.returncode,
            0,
            result.stderr,
        )

        return json.loads(result.stdout)

    def test_default_submission(self):

        data = self.successful_result()

        self.assertTrue(
            data["legacy_password_empty"]
        )

        self.assertEqual(
            data["profile"], "keep"
        )

        self.assertEqual(
            data["gateway_mode"], "keep"
        )

    def test_historical_install_parameters_removed(self):

        self.env.update({
            "wizard_rpc_password": "historical-secret",
            "wizard_rpc_username": "old-user",
            "wizard_rpc_port": "9091",
            "wizard_peer_port": "51413",
            "wizard_profile": "balanced",
        })

        data = self.successful_result()

        self.assertTrue(
            data["legacy_password_empty"]
        )

        self.assertEqual(data["username"], "")
        self.assertEqual(data["rpc_port"], "")
        self.assertEqual(data["peer_port"], "")
        self.assertEqual(data["profile"], "keep")

    def test_gateway_debug_with_historical_password(self):

        self.env.update({
            "wizard_rpc_password": "historical-secret",
            "wizard_profile": "balanced",
            "wizard_v2_gateway_mode": "keep",
            "wizard_v2_gateway_debug": "disabled",
        })

        data = self.successful_result()

        self.assertTrue(
            data["legacy_password_empty"]
        )

        self.assertEqual(
            data["gateway_debug"], "disabled"
        )

        self.assertEqual(data["profile"], "keep")

    def test_unapproved_password_not_forwarded(self):

        self.env.update({
            "wizard_v2_account_action": "keep",
            "wizard_v2_new_password": "test-new-password",
        })

        data = self.successful_result()

        self.assertTrue(
            data["legacy_password_empty"]
        )

    def assert_credential_change_blocked(self):

        result = self.execute()

        self.assertNotEqual(result.returncode, 0)

        self.assertFalse(
            (self.var / "probe-executed").exists()
        )

        self.assertTrue(self.error.is_file())

        message = (
            result.stdout
            + result.stderr
            + self.error.read_text()
        )

        self.assertIn(
            "原生配置向导不允许修改",
            message,
        )

        self.assertNotIn(
            "test-new-password",
            message,
        )

        self.assertNotIn(
            "test-sensitive-user",
            message,
        )

    def test_explicit_account_password_blocked(self):

        self.env.update({
            "wizard_v2_account_action": "modify",
            "wizard_v2_new_password": "test-new-password",
        })

        self.assert_credential_change_blocked()

    def test_explicit_account_username_blocked(self):

        self.env.update({
            "wizard_v2_account_action": "modify",
            "wizard_v2_rpc_username": "test-sensitive-user",
        })

        self.assert_credential_change_blocked()

    def test_mixed_account_gateway_change_blocked(self):

        self.env.update({
            "wizard_v2_account_action": "modify",
            "wizard_v2_new_password": "test-new-password",
            "wizard_v2_gateway_debug": "disabled",
        })

        self.assert_credential_change_blocked()

    def test_empty_account_modify_allowed(self):

        self.env.update({
            "wizard_v2_account_action": "modify",
            "wizard_v2_new_password": "",
            "wizard_v2_rpc_username": "",
        })

        data = self.successful_result()

        self.assertTrue(
            data["legacy_password_empty"]
        )

        self.assertEqual(data["username"], "")

    def test_inactive_account_fields_with_gateway(self):

        self.env.update({
            "wizard_v2_account_action": "keep",
            "wizard_v2_rpc_username": "test-sensitive-user",
            "wizard_v2_new_password": "test-new-password",
            "wizard_v2_gateway_debug": "disabled",
        })

        data = self.successful_result()

        self.assertTrue(
            data["legacy_password_empty"]
        )

        self.assertEqual(data["username"], "")

        self.assertEqual(
            data["gateway_debug"],
            "disabled",
        )

    def test_historical_modify_cannot_bypass_guard(self):

        self.env.update({
            "wizard_rpc_password": "historical-secret",
            "wizard_v2_account_action": "modify",
            "wizard_v2_new_password": "test-new-password",
        })

        self.assert_credential_change_blocked()

    def test_network_mapping(self):

        self.env.update({
            "wizard_v2_network_action": "modify",
            "wizard_v2_rpc_port": "19091",
            "wizard_v2_peer_port": "41413",
        })

        data = self.successful_result()

        self.assertEqual(
            data["rpc_port"], "19091"
        )

        self.assertEqual(
            data["peer_port"], "41413"
        )

    def test_v2_fields_not_forwarded(self):

        self.env[
            "wizard_v2_gateway_debug"
        ] = "disabled"

        data = self.successful_result()

        self.assertFalse(
            data["v2_fields_present"]
        )

    def test_lifecycle_lock_held(self):

        data = self.successful_result()

        self.assertTrue(data["lock_held"])

        result = subprocess.run(
            [
                "/usr/bin/flock",
                "--nonblock",
                "--exclusive",
                str(
                    self.var / "lifecycle.lock"
                ),
                "/usr/bin/true",
            ],
            capture_output=True,
            timeout=5,
        )

        self.assertEqual(result.returncode, 0)

    def test_runtime_environment(self):

        data = self.successful_result()

        self.assertEqual(
            data["path"],
            "/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin",
        )

        self.assertFalse(
            data["ld_library_path"]
        )

        self.assertFalse(
            data["ld_preload"]
        )

        self.assertEqual(
            data["app_status"], "CONFIG"
        )

    def test_transaction_exit_code_preserved(self):

        self.env["PROBE_EXIT_CODE"] = "17"

        result = self.execute()

        self.assertEqual(
            result.returncode, 17
        )

    def test_invalid_input_blocks_transaction(self):

        self.env[
            "wizard_v2_gateway_debug"
        ] = "invalid-test-value"

        result = self.execute()

        self.assertNotEqual(
            result.returncode, 0
        )

        self.assertFalse(
            (
                self.var / "probe-executed"
            ).exists()
        )

        self.assertTrue(
            self.error.is_file()
        )

        self.assertNotIn(
            "invalid-test-value",
            result.stderr
            + self.error.read_text(),
        )

    def test_unknown_v2_field_blocks_transaction(self):

        self.env[
            "wizard_v2_unknown"
        ] = "test-value"

        result = self.execute()

        self.assertNotEqual(
            result.returncode, 0
        )

        self.assertFalse(
            (
                self.var / "probe-executed"
            ).exists()
        )

    def test_missing_transaction_launcher(self):

        (
            self.bin / "config-transaction"
        ).unlink()

        result = self.execute()

        self.assertNotEqual(
            result.returncode, 0
        )

        self.assertTrue(
            self.error.is_file()
        )

    def test_missing_platform_environment(self):

        self.env.pop("TRIM_PKGVAR")

        result = self.execute()

        self.assertNotEqual(
            result.returncode, 0
        )

        self.assertFalse(
            (
                self.var / "probe-executed"
            ).exists()
        )


if __name__ == "__main__":

    unittest.main(verbosity=2)
