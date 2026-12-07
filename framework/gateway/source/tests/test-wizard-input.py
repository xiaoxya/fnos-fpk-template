#!/usr/bin/env python3

import runpy
import unittest

from pathlib import Path


MODULE = Path(__file__).resolve().parents[1]
ROOT = MODULE.parents[1]

PKG = ROOT / "package/transmission-ee"

adapter = runpy.run_path(
    str(PKG / "app/bin/wizard-input.py")
)

adapt = adapter["adapt_environment"]
InputError = adapter["WizardInputError"]


class WizardInputTests(unittest.TestCase):

    def test_empty_environment(self):

        result = adapt({})

        self.assertEqual(
            result["wizard_rpc_password"], ""
        )

        self.assertEqual(
            result["wizard_profile"], "keep"
        )

        self.assertEqual(
            result["wizard_gateway_debug"], "keep"
        )

    def test_historical_install_values_ignored(self):

        result = adapt({
            "wizard_rpc_port": "9091",
            "wizard_peer_port": "51413",
            "wizard_rpc_username": "old-admin",
            "wizard_rpc_password": "old-test-password",
            "wizard_profile": "balanced",
            "wizard_gateway_debug": "enabled",
        })

        self.assertEqual(result["wizard_rpc_port"], "")
        self.assertEqual(result["wizard_peer_port"], "")
        self.assertEqual(result["wizard_rpc_username"], "")
        self.assertEqual(result["wizard_rpc_password"], "")
        self.assertEqual(result["wizard_profile"], "keep")
        self.assertEqual(result["wizard_gateway_debug"], "keep")

    def test_historical_password_gateway_only(self):

        result = adapt({
            "wizard_rpc_password": "historical-password",
            "wizard_profile": "balanced",
            "wizard_v2_gateway_mode": "keep",
            "wizard_v2_gateway_debug": "disabled",
        })

        self.assertEqual(result["wizard_rpc_password"], "")
        self.assertEqual(result["wizard_profile"], "keep")
        self.assertEqual(result["wizard_gateway_debug"], "disabled")

    def test_unapproved_new_password_ignored(self):

        result = adapt({
            "wizard_v2_new_password": "new-test-password",
        })

        self.assertEqual(result["wizard_rpc_password"], "")

    def test_account_keep_ignores_input(self):

        result = adapt({
            "wizard_v2_account_action": "keep",
            "wizard_v2_rpc_username": "new-admin",
            "wizard_v2_new_password": "new-test-password",
        })

        self.assertEqual(result["wizard_rpc_username"], "")
        self.assertEqual(result["wizard_rpc_password"], "")

    def test_explicit_account_modify(self):

        result = adapt({
            "wizard_v2_account_action": "modify",
            "wizard_v2_rpc_username": "new-admin",
            "wizard_v2_new_password": "new-test-password",
        })

        self.assertEqual(
            result["wizard_rpc_username"], "new-admin"
        )

        self.assertEqual(
            result["wizard_rpc_password"], "new-test-password"
        )

    def test_password_whitespace_preserved(self):

        result = adapt({
            "wizard_v2_account_action": "modify",
            "wizard_v2_new_password": " test-password ",
        })

        self.assertEqual(
            result["wizard_rpc_password"],
            " test-password ",
        )

    def test_blank_new_password_preserved(self):

        result = adapt({
            "wizard_v2_account_action": "modify",
            "wizard_v2_new_password": "",
            "wizard_rpc_password": "historical-password",
        })

        self.assertEqual(result["wizard_rpc_password"], "")

    def test_network_keep_ignores_values(self):

        result = adapt({
            "wizard_v2_rpc_port": "19091",
            "wizard_v2_peer_port": "41413",
        })

        self.assertEqual(result["wizard_rpc_port"], "")
        self.assertEqual(result["wizard_peer_port"], "")

    def test_network_modify(self):

        result = adapt({
            "wizard_v2_network_action": "modify",
            "wizard_v2_rpc_port": "19091",
            "wizard_v2_peer_port": "41413",
        })

        self.assertEqual(result["wizard_rpc_port"], "19091")
        self.assertEqual(result["wizard_peer_port"], "41413")

    def test_storage_keep(self):

        result = adapt({
            "wizard_v2_download_dir": "/test/downloads",
            "wizard_v2_incomplete_mode": "disabled",
        })

        self.assertEqual(result["wizard_download_dir"], "")
        self.assertEqual(result["wizard_incomplete_mode"], "keep")

    def test_storage_modify(self):

        result = adapt({
            "wizard_v2_storage_action": "modify",
            "wizard_v2_download_dir": "/test/downloads",
            "wizard_v2_incomplete_mode": "custom",
            "wizard_v2_incomplete_dir": "/test/incomplete",
        })

        self.assertEqual(
            result["wizard_download_dir"], "/test/downloads"
        )

        self.assertEqual(
            result["wizard_incomplete_mode"], "custom"
        )

        self.assertEqual(
            result["wizard_incomplete_dir"], "/test/incomplete"
        )

    def test_performance_keep(self):

        result = adapt({
            "wizard_v2_profile": "high",
            "wizard_v2_cache": "512",
        })

        self.assertEqual(result["wizard_profile"], "keep")
        self.assertEqual(result["wizard_cache"], "")

    def test_performance_modify(self):

        result = adapt({
            "wizard_v2_performance_action": "modify",
            "wizard_v2_profile": "custom",
            "wizard_v2_cache": "256",
            "wizard_v2_global_peers": "500",
        })

        self.assertEqual(result["wizard_profile"], "custom")
        self.assertEqual(result["wizard_cache"], "256")
        self.assertEqual(result["wizard_global_peers"], "500")

    def test_security_keep(self):

        result = adapt({
            "wizard_v2_security": "disabled",
        })

        self.assertEqual(result["wizard_security"], "keep")

    def test_security_modify(self):

        result = adapt({
            "wizard_v2_security_action": "modify",
            "wizard_v2_security": "enabled",
        })

        self.assertEqual(result["wizard_security"], "enabled")

    def test_gateway_debug_only(self):

        result = adapt({
            "wizard_v2_gateway_debug": "enabled",
        })

        self.assertEqual(result["wizard_gateway_debug"], "enabled")
        self.assertEqual(result["wizard_gateway_mode"], "keep")
        self.assertEqual(result["wizard_rpc_password"], "")

    def test_gateway_manual(self):

        result = adapt({
            "wizard_v2_gateway_mode": "manual",
            "wizard_v2_gateway_ip": "192.168.1.10",
            "wizard_v2_gateway_https_port": "5667",
            "wizard_v2_gateway_http": "disabled",
            "wizard_v2_gateway_domain_mode": "append",
            "wizard_v2_gateway_origins": "https://nas.example.test",
        })

        self.assertEqual(result["wizard_gateway_mode"], "manual")
        self.assertEqual(result["wizard_gateway_ip"], "192.168.1.10")
        self.assertEqual(result["wizard_gateway_https_port"], "5667")
        self.assertEqual(result["wizard_gateway_http"], "disabled")
        self.assertEqual(result["wizard_gateway_domain_mode"], "append")

        self.assertEqual(
            result["wizard_gateway_origins"],
            "https://nas.example.test",
        )

    def test_invalid_group_action_rejected(self):

        with self.assertRaises(InputError):

            adapt({
                "wizard_v2_account_action": "invalid",
            })

    def test_invalid_profile_rejected(self):

        with self.assertRaises(InputError):

            adapt({
                "wizard_v2_performance_action": "modify",
                "wizard_v2_profile": "invalid",
            })

    def test_invalid_gateway_option_rejected(self):

        with self.assertRaises(InputError):

            adapt({
                "wizard_v2_gateway_debug": "invalid",
            })

    def test_unknown_v2_field_rejected(self):

        with self.assertRaises(InputError):

            adapt({
                "wizard_v2_unknown_field": "invalid",
            })

    def test_unknown_legacy_field_removed(self):

        result = adapt({
            "wizard_unknown_legacy": "ignored",
        })

        self.assertNotIn("wizard_unknown_legacy", result)

    def test_invalid_input_type_rejected(self):

        with self.assertRaises(InputError):

            adapt({
                "wizard_v2_network_action": 123,
            })

    def test_error_does_not_include_input(self):

        secret = "test-sensitive-value"

        with self.assertRaises(InputError) as ctx:

            adapt({
                "wizard_v2_account_action": secret,
            })

        self.assertNotIn(secret, str(ctx.exception))

    def test_platform_environment_preserved(self):

        source = {
            "TRIM_APPDEST": "/test/app",
            "TRIM_PKGVAR": "/test/var",
            "TRIM_APP_STATUS": "CONFIG",
            "TRIM_TEMP_LOGFILE": "/test/error",
            "PATH": "/usr/bin:/bin",
        }

        result = adapt(source)

        for key, value in source.items():

            self.assertEqual(result[key], value)

    def test_original_environment_not_modified(self):

        source = {
            "wizard_rpc_password": "old-test-password",
            "wizard_v2_gateway_debug": "disabled",
        }

        before = dict(source)

        adapt(source)

        self.assertEqual(source, before)

    def test_v2_fields_removed_from_result(self):

        result = adapt({
            "wizard_v2_gateway_debug": "disabled",
        })

        self.assertFalse(
            any(
                key.startswith("wizard_v2_")
                for key in result
            )
        )

    def test_mapping_covers_all_core_defaults(self):

        mapped = {
            target
            for group in adapter["GROUPS"].values()
            for target in group.values()
        }

        self.assertEqual(
            mapped,
            set(adapter["CORE_DEFAULTS"]),
        )


if __name__ == "__main__":

    unittest.main(verbosity=2)
