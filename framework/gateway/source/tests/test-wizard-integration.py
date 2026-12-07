#!/usr/bin/env python3

import json
import runpy
import tempfile
import unittest

from pathlib import Path

MODULE = Path(__file__).resolve().parents[1]
ROOT = MODULE.parents[1]

PKG = ROOT / "package/transmission-ee"

BIN = PKG / "app/bin"

gateway = runpy.run_path(
    str(BIN / "gateway-settings.py")
)


class WizardIntegrationTests(unittest.TestCase):

    def setUp(self):

        self.install = json.loads(
            (PKG / "wizard/install").read_text()
        )

        self.config = json.loads(
            (PKG / "wizard/config").read_text()
        )

        self.template = json.loads(
            (
                MODULE
                / "templates/wizard-config.json"
            ).read_text()
        )

        self.fields = {
            item["field"]: item
            for step in self.config
            for item in step["items"]
        }

    def test_gateway_template_registered(self):

        self.assertEqual(
            self.config[-1],
            self.template,
        )

    def test_unique_fields(self):

        fields = [
            item["field"]
            for step in self.config
            for item in step["items"]
        ]

        self.assertEqual(
            len(fields),
            len(set(fields)),
        )

    def test_rpc_port_optional(self):

        item = self.fields[
            "wizard_rpc_port"
        ]

        self.assertEqual(
            item["initValue"], ""
        )

        self.assertFalse(any(
            rule.get("required")
            for rule in item.get("rules", [])
        ))

    def test_install_rpc_port_preserved(self):

        fields = {
            item["field"]: item
            for step in self.install
            for item in step["items"]
        }

        self.assertEqual(
            fields["wizard_rpc_port"]["initValue"],
            "9091",
        )

    def test_safe_gateway_defaults(self):

        for name in (
            "wizard_gateway_mode",
            "wizard_gateway_http",
            "wizard_gateway_debug",
            "wizard_gateway_domain_mode",
        ):

            self.assertEqual(
                self.fields[name]["initValue"],
                "keep",
            )

    def test_gateway_modes(self):

        values = {
            option["value"]
            for option in self.fields[
                "wizard_gateway_mode"
            ]["options"]
        }

        self.assertEqual(
            values,
            {
                "keep",
                "auto",
                "manual",
                "disable",
                "enable",
            },
        )

    def test_no_personal_defaults(self):

        for name in (
            "wizard_gateway_ip",
            "wizard_gateway_origins",
            "wizard_gateway_https_port",
            "wizard_gateway_http_port",
        ):

            self.assertEqual(
                self.fields[name]["initValue"],
                "",
            )

    def test_select_defaults_valid(self):

        for item in self.fields.values():

            if item["type"] == "select":

                values = {
                    option["value"]
                    for option in item["options"]
                }

                self.assertIn(
                    item["initValue"],
                    values,
                )

    def test_lightweight_config_init(self):

        import subprocess
        import tempfile

        script = PKG / "cmd/config_init"

        with tempfile.TemporaryDirectory() as directory:

            result = subprocess.run(
                ["/bin/bash", str(script.resolve())],
                cwd=directory,
                env={},
                capture_output=True,
                text=True,
                timeout=5,
            )

            self.assertEqual(
                result.returncode,
                0,
                result.stderr,
            )

            self.assertEqual(result.stdout, "")
            self.assertEqual(result.stderr, "")
            self.assertEqual(
                list(Path(directory).iterdir()),
                [],
            )

        source = script.read_text()

        commands = [
            line.strip()
            for line in source.splitlines()
            if line.strip()
            and not line.lstrip().startswith("#")
        ]

        # Initialization must not perform configuration
        # validation before wizard input is injected.

        self.assertEqual(commands, ["exit 0"])

    def test_validation_delegated_to_transaction(self):

        # Verify that the native callback reaches
        # the real lifecycle coordinator and delegates
        # configuration handling to the transaction.

        import json
        import runpy
        from pathlib import Path

        fixture_source = (
            Path(__file__).resolve().parent
            / "test-native-environment.py"
        )

        namespace = runpy.run_path(
            str(fixture_source)
        )

        fixture = namespace[
            "NativeEnvironmentTests"
        ](
            "test_native_callback_propagates_failure"
        )

        try:

            fixture.setUp()

            fixture.install_transaction_probe()

            fixture.env["PROBE_EXIT_CODE"] = "17"

            package = (
                Path(__file__).resolve().parents[3]
                / "package/transmission-ee"
            )

            callback = package / "cmd/config_callback"

            result = fixture.run_script(callback)

            self.assertEqual(
                result.returncode,
                17,
                result.stderr,
            )

            output = json.loads(result.stdout)

            self.assertIs(
                output["lock_held"],
                True,
            )

            self.assertEqual(
                output["gateway_mode"],
                fixture.env["wizard_gateway_mode"],
            )

            self.assertEqual(
                output["gateway_debug"],
                fixture.env["wizard_gateway_debug"],
            )

            self.assertEqual(
                output["app_status"],
                fixture.env["TRIM_APP_STATUS"],
            )

            self.assertFalse(
                output["ld_library_path"],
            )

            self.assertFalse(
                output["ld_preload"],
            )

        finally:

            fixture.doCleanups()

    def test_lifecycle_lock_retained(self):

        # Verify actual locking behavior through the
        # native callback, not shell implementation text.

        import json
        import runpy
        from pathlib import Path

        fixture_source = (
            Path(__file__).resolve().parent
            / "test-native-environment.py"
        )

        namespace = runpy.run_path(
            str(fixture_source)
        )

        fixture = namespace[
            "NativeEnvironmentTests"
        ](
            "test_native_callback_holds_lifecycle_lock"
        )

        try:

            fixture.setUp()

            fixture.install_transaction_probe()

            package = (
                Path(__file__).resolve().parents[3]
                / "package/transmission-ee"
            )

            callback = package / "cmd/config_callback"

            result = fixture.run_script(callback)

            self.assertEqual(
                result.returncode,
                0,
                result.stderr,
            )

            output = json.loads(result.stdout)

            self.assertIs(
                output["lock_held"],
                True,
            )

            # Confirm that the coordinator released
            # the lifecycle lock after the callback.

            import subprocess

            probe = subprocess.run(
                [
                    "/usr/bin/flock",
                    "--nonblock",
                    "--exclusive",
                    str(fixture.var / "lifecycle.lock"),
                    "/usr/bin/true",
                ],
                capture_output=True,
                timeout=10,
            )

            self.assertEqual(
                probe.returncode,
                0,
                probe.stderr,
            )

        finally:

            fixture.doCleanups()

    def test_backup_retention(self):

        with tempfile.TemporaryDirectory() as tmp:

            root = Path(tmp)

            path = root / "gateway.json"

            config = gateway["to_standard"](
                {
                    "enabled": True,
                    "allow_http": False,
                    "public_origins": [
                        "https://nas.example.test"
                    ],
                    "debug": False,
                },
                9091,
            )

            gateway["atomic_write"](
                path, config
            )

            recovery = (
                root / ".config-transaction-test"
            )

            recovery.mkdir()

            for i in range(15):

                config["logging"]["debug"] = (
                    bool(i % 2)
                )

                gateway["save_config"](
                    path, config
                )

            backups = list(
                root.glob(
                    "gateway-backup-*.json"
                )
            )

            self.assertEqual(
                len(backups), 10
            )

            self.assertTrue(
                recovery.is_dir()
            )

            self.assertEqual(
                json.loads(path.read_text()),
                config,
            )

            for backup in backups:

                self.assertEqual(
                    backup.stat().st_mode & 0o777,
                    0o600,
                )


if __name__ == "__main__":

    unittest.main(verbosity=2)
