#!/usr/bin/env python3

import json
import runpy
import unittest

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]

DEMO = ROOT / "examples/demo"

schema = runpy.run_path(
    str(ROOT / "scripts/config-schema.py")
)

manager = runpy.run_path(
    str(DEMO / "app/bin/demo-config.py")
)


class DemoTests(unittest.TestCase):

    def config(self):

        return schema["load_config"](
            ROOT / "examples/generic.json"
        )

    def test_generic_example(self):

        schema["validate_config"](self.config())

    def test_transmission_example(self):

        schema["validate_config"](
            schema["load_config"](
                ROOT / "examples/transmission.json"
            )
        )

    def test_enable_debug(self):

        config = self.config()

        target = manager["build_target"](
            config, "enabled"
        )

        self.assertTrue(target["logging"]["debug"])
        self.assertFalse(config["logging"]["debug"])

    def test_disable_debug(self):

        target = manager["build_target"](
            self.config(), "disabled"
        )

        self.assertFalse(target["logging"]["debug"])

    def test_keep_configuration(self):

        config = self.config()

        self.assertEqual(
            manager["build_target"](config, "keep"),
            config,
        )

    def test_invalid_debug_value(self):

        with self.assertRaises(ValueError):

            manager["build_target"](
                self.config(), "invalid"
            )

    def test_proxy_remains_disabled(self):

        for mode in ("keep", "enabled", "disabled"):

            target = manager["build_target"](
                self.config(), mode
            )

            self.assertFalse(
                target["gateway"]["enabled"]
            )

    def test_safe_wizard_defaults(self):

        for name, default in (
            ("install", "disabled"),
            ("config", "keep"),
        ):

            wizard = json.loads(
                (DEMO / "wizard" / name).read_text()
            )

            fields = {
                item["field"]: item
                for step in wizard
                for item in step["items"]
            }

            self.assertEqual(
                set(fields),
                {"wizard_gateway_debug"},
            )

            self.assertEqual(
                fields["wizard_gateway_debug"]["initValue"],
                default,
            )

    def test_all_lifecycle_callbacks(self):

        for name in (
            "main",
            "install_init",
            "install_callback",
            "config_init",
            "config_callback",
            "upgrade_init",
            "upgrade_callback",
            "uninstall_init",
            "uninstall_callback",
        ):

            self.assertTrue(
                (DEMO / "cmd" / name).is_file()
            )

    def test_schema_session_requirements(self):

        data = json.loads(
            (ROOT / "schemas/gateway.schema.json").read_text()
        )

        self.assertEqual(
            set(
                data["properties"]["authentication"]["required"]
            ),
            {
                "mode",
                "session_lifetime_seconds",
                "session_idle_seconds",
                "max_sessions",
            },
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
