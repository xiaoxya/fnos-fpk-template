#!/usr/bin/env python3

"""Verify V2 input against the actual configuration planner."""

import json
import runpy
import subprocess
import sys
import unittest

from pathlib import Path


MODULE = Path(__file__).resolve().parents[1]
ROOT = MODULE.parents[1]

PKG = ROOT / "package/transmission-ee"
BIN = PKG / "app/bin"

ADAPTER = runpy.run_path(
    str(BIN / "wizard-input.py")
)

adapt = ADAPTER["adapt_environment"]

V2_WIZARD = (
    MODULE
    / "templates/transmission-wizard-config-v2.json"
)

ORIGINAL_TEST = (
    MODULE
    / "tests/test-config-planner.py"
)

FIXTURE = runpy.run_path(str(ORIGINAL_TEST))

def create_planner_fixture():
    return FIXTURE["PlannerTests"]("test_noop")


def wizard_defaults():

    document = json.loads(
        V2_WIZARD.read_text()
    )

    return {
        item["field"]: item["initValue"]
        for step in document
        for item in step["items"]
    }


def historical_values():

    return {
        "wizard_rpc_port": "9091",
        "wizard_peer_port": "51413",
        "wizard_rpc_username": "historical-user",
        "wizard_rpc_password": "historical-password",
        "wizard_profile": "balanced",
        "wizard_cache": "1024",
        "wizard_global_peers": "900",
        "wizard_download_dir": "/historical/path",
        "wizard_gateway_debug": "enabled",
    }


class WizardPlannerV2Tests(unittest.TestCase):

    def setUp(self):

        # Reuse the established planner fixture.
        #
        # The fixture is responsible for constructing
        # valid temporary settings and Gateway data.

        self.fixture = create_planner_fixture()

        self.addCleanup(
            self.fixture.doCleanups
        )

        self.fixture.setUp()

        env = getattr(
            self.fixture, "env", None
        )

        if not isinstance(env, dict):

            self.fail(
                "Planner fixture environment "
                "requires compatibility review"
            )

        fixture_root = Path(
            self.fixture.root
        ).resolve()

        temporary_root = Path(
            self.fixture.temp.name
        ).resolve()

        self.assertEqual(
            fixture_root,
            temporary_root,
            "Unexpected fixture root",
        )

        self.env = {
            key: value
            for key, value in env.items()
            if not key.startswith("wizard_")
            and not key.startswith("TRIM_")
            and key not in (
                "LD_LIBRARY_PATH",
                "LD_PRELOAD",
                "BASH_ENV",
                "ENV",
                "PYTHONPATH",
                "PYTHONHOME",
            )
        }

        self.env.update({
            "TRIM_APPDEST": str(
                (PKG / "app").resolve()
            ),
            "TRIM_PKGVAR": str(fixture_root),
            "TRIM_DATA_SHARE_PATHS": str(
                self.fixture.downloads.resolve()
            ),
            "TRIM_APP_STATUS": "CONFIG",
            "PATH": (
                "/usr/local/bin:/usr/bin:"
                "/bin:/usr/sbin:/sbin"
            ),
        })

        self.var = fixture_root

        self.settings = (
            self.var / "config/settings.json"
        )

        self.gateway = (
            self.var / "config/gateway.json"
        )

        self.assertTrue(
            self.settings.is_file()
        )

        self.assertTrue(
            self.gateway.is_file()
        )


        self.assertEqual(
            self.settings.resolve(),
            self.fixture.settings.resolve(),
        )

        self.assertEqual(
            self.gateway.resolve(),
            self.fixture.gateway_path.resolve(),
        )

        self.assertTrue(
            self.fixture.downloads.is_dir()
        )

    def snapshot(self):

        return {
            str(path.relative_to(self.var)):
                path.read_bytes()
            for path in self.var.rglob("*")
            if path.is_file()
            and not path.is_symlink()
        }

    def current_debug(self):

        data = json.loads(
            self.gateway.read_text()
        )

        return data["logging"]["debug"]

    def opposite_debug(self):

        return (
            "disabled"
            if self.current_debug()
            else "enabled"
        )

    def execute_plan(
        self,
        values=None,
        legacy=False,
        expect_success=True,
    ):

        before = self.snapshot()

        environment = dict(self.env)

        if not legacy:

            environment.update(
                wizard_defaults()
            )

        if values:

            environment.update(values)

        if not legacy:

            environment = adapt(environment)

        result = subprocess.run(
            [
                sys.executable,
                str(BIN / "config-planner.py"),
                "plan",
            ],
            env=environment,
            cwd=self.var,
            capture_output=True,
            text=True,
            timeout=30,
        )

        # Planning must not modify persistent data
        # or create transaction backup files.

        self.assertEqual(
            before,
            self.snapshot(),
            "Planner modified fixture data",
        )

        if not expect_success:

            self.assertNotEqual(
                result.returncode, 0
            )

            return result

        self.assertEqual(
            result.returncode,
            0,
            result.stderr,
        )

        return json.loads(result.stdout)

    def assert_no_core_change(self, plan):

        self.assertEqual(
            plan["core"]["changed_keys"],
            [],
        )

        self.assertFalse(
            plan["actions"]["write_core"]
        )

        self.assertFalse(
            plan["actions"]["restart_core"]
        )

    def assert_noop(self, plan):

        self.assertEqual(
            plan["transaction"],
            "noop",
        )

        self.assert_no_core_change(plan)

        self.assertFalse(
            plan["actions"]["write_gateway"]
        )

        self.assertFalse(
            plan["actions"]["restart_gateway"]
        )

    def assert_gateway_only(self, plan):

        self.assertEqual(
            plan["transaction"],
            "gateway-only",
        )

        self.assert_no_core_change(plan)

        self.assertTrue(
            plan["actions"]["write_gateway"]
        )

        self.assertTrue(
            plan["actions"]["restart_gateway"]
        )

    def test_v2_default_submission(self):

        self.assert_noop(
            self.execute_plan()
        )

    def test_historical_install_values(self):

        self.assert_noop(
            self.execute_plan(
                historical_values()
            )
        )

    def test_legacy_password_reproduces_full(self):

        plan = self.execute_plan(
            {
                "wizard_rpc_password":
                    "historical-password",
            },
            legacy=True,
        )

        self.assertEqual(
            plan["transaction"], "full"
        )

        self.assertIn(
            "rpc-password",
            plan["core"]["changed_keys"],
        )

    def test_historical_password_gateway_only(self):

        values = historical_values()

        values["wizard_v2_gateway_debug"] = (
            self.opposite_debug()
        )

        self.assert_gateway_only(
            self.execute_plan(values)
        )

    def test_account_keep_with_residual_password(self):

        self.assert_noop(
            self.execute_plan({
                "wizard_v2_account_action": "keep",
                "wizard_v2_new_password":
                    "historical-v2-password",
                "wizard_v2_rpc_username":
                    "historical-v2-user",
            })
        )

    def test_network_keep_with_residual_ports(self):

        self.assert_noop(
            self.execute_plan({
                "wizard_v2_network_action": "keep",
                "wizard_v2_rpc_port": "invalid-port",
                "wizard_v2_peer_port": "invalid-port",
            })
        )

    def test_storage_keep_with_residual_path(self):

        self.assert_noop(
            self.execute_plan({
                "wizard_v2_storage_action": "keep",
                "wizard_v2_download_dir":
                    "/nonexistent/historical/path",
                "wizard_v2_incomplete_mode":
                    "custom",
                "wizard_v2_incomplete_dir":
                    "/nonexistent/incomplete",
            })
        )

    def test_performance_keep_with_residual_values(self):

        self.assert_noop(
            self.execute_plan({
                "wizard_v2_performance_action":
                    "keep",
                "wizard_v2_profile": "high",
                "wizard_v2_cache": "invalid",
                "wizard_v2_global_peers": "invalid",
            })
        )

    def test_security_keep_with_residual_values(self):

        self.assert_noop(
            self.execute_plan({
                "wizard_v2_security_action": "keep",
                "wizard_v2_security": "disabled",
            })
        )

    def test_gateway_debug_independent(self):

        self.assert_gateway_only(
            self.execute_plan({
                "wizard_v2_gateway_mode": "keep",
                "wizard_v2_gateway_debug":
                    self.opposite_debug(),
            })
        )

    def test_explicit_password_change(self):

        plan = self.execute_plan({
            "wizard_v2_account_action": "modify",
            "wizard_v2_new_password":
                "test-new-password",
        })

        self.assertEqual(
            plan["transaction"], "full"
        )

        self.assertEqual(
            plan["core"]["changed_keys"],
            ["rpc-password"],
        )

        self.assertTrue(
            plan["actions"]["write_core"]
        )

    def test_explicit_username_change(self):

        plan = self.execute_plan({
            "wizard_v2_account_action": "modify",
            "wizard_v2_rpc_username":
                "v2-regression-user",
        })

        self.assertEqual(
            plan["transaction"], "full"
        )

        self.assertIn(
            "rpc-username",
            plan["core"]["changed_keys"],
        )

        self.assertNotIn(
            "rpc-password",
            plan["core"]["changed_keys"],
        )

    def test_explicit_blank_password_preserved(self):

        self.assert_noop(
            self.execute_plan({
                "wizard_v2_account_action": "modify",
                "wizard_v2_new_password": "",
                "wizard_rpc_password":
                    "historical-password",
            })
        )

    def test_invalid_explicit_network_rejected(self):

        self.execute_plan(
            {
                "wizard_v2_network_action":
                    "modify",
                "wizard_v2_rpc_port":
                    "invalid-port",
            },
            expect_success=False,
        )

    def test_short_password_rejected(self):

        self.execute_plan(
            {
                "wizard_v2_account_action":
                    "modify",
                "wizard_v2_new_password":
                    "abc",
            },
            expect_success=False,
        )

    def test_combined_password_gateway_change(self):

        plan = self.execute_plan({
            "wizard_v2_account_action": "modify",
            "wizard_v2_new_password":
                "test-new-password",
            "wizard_v2_gateway_debug":
                self.opposite_debug(),
        })

        self.assertEqual(
            plan["transaction"], "full"
        )

        self.assertIn(
            "rpc-password",
            plan["core"]["changed_keys"],
        )

        self.assertTrue(
            plan["actions"]["write_gateway"]
        )

    def test_gateway_manual_with_historical_values(self):

        values = historical_values()

        values.update({
            "wizard_v2_gateway_mode": "manual",
            "wizard_v2_gateway_ip":
                "192.168.200.20",
            "wizard_v2_gateway_https_port":
                "5667",
            "wizard_v2_gateway_http":
                "disabled",
            "wizard_v2_gateway_domain_mode":
                "append",
            "wizard_v2_gateway_origins":
                "https://regression.example.test",
        })

        self.assert_gateway_only(
            self.execute_plan(values)
        )

    def test_repeated_gateway_plan_read_only(self):

        values = {
            "wizard_v2_gateway_debug":
                self.opposite_debug(),
        }

        first = self.execute_plan(values)

        second = self.execute_plan(values)

        self.assert_gateway_only(first)
        self.assert_gateway_only(second)

        self.assertEqual(
            first["transaction"],
            second["transaction"],
        )

        self.assertEqual(
            first["actions"],
            second["actions"],
        )

    def test_explicit_rpc_port_change(self):

        import socket

        settings = json.loads(
            self.settings.read_text()
        )

        old_ports = {
            settings["rpc-port"],
            settings["peer-port"],
        }

        port = None

        for _ in range(20):

            with socket.socket() as sock:

                sock.bind(("127.0.0.1", 0))

                candidate = sock.getsockname()[1]

            if candidate not in old_ports:

                port = candidate
                break

        self.assertIsNotNone(port)

        plan = self.execute_plan({
            "wizard_v2_network_action": "modify",
            "wizard_v2_rpc_port": str(port),
        })

        self.assertEqual(
            plan["transaction"], "full"
        )

        self.assertIn(
            "rpc-port",
            plan["core"]["changed_keys"],
        )

        self.assertTrue(
            plan["actions"]["write_core"]
        )

        self.assertTrue(
            plan["actions"]["write_gateway"]
        )

        self.assertEqual(
            plan["gateway"]["target"]
            ["upstream"]["port"],
            port,
        )

    def test_explicit_performance_change(self):

        plan = self.execute_plan({
            "wizard_v2_performance_action":
                "modify",
            "wizard_v2_profile": "high",
        })

        self.assertEqual(
            plan["transaction"], "full"
        )

        self.assertTrue(
            plan["actions"]["write_core"]
        )

        self.assertTrue(
            plan["actions"]["restart_core"]
        )

        self.assertTrue(
            plan["core"]["changed_keys"]
        )

        self.assertNotIn(
            "rpc-password",
            plan["core"]["changed_keys"],
        )

    def test_original_install_wizard_unchanged(self):

        document = json.loads(
            (PKG / "wizard/install").read_text()
        )

        fields = {
            item["field"]: item
            for step in document
            for item in step["items"]
        }

        self.assertIn(
            "wizard_rpc_password", fields
        )

        self.assertNotIn(
            "wizard_v2_new_password", fields
        )

        self.assertEqual(
            fields["wizard_rpc_port"]["initValue"],
            "9091",
        )


if __name__ == "__main__":

    suite = unittest.defaultTestLoader.loadTestsFromTestCase(
        WizardPlannerV2Tests
    )

    result = unittest.TextTestRunner(
        verbosity=2
    ).run(suite)

    sys.exit(
        0 if result.wasSuccessful() else 1
    )
