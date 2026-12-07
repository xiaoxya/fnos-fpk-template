#!/usr/bin/env python3

import ast
import json
import runpy
import tempfile
import unittest

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

native = runpy.run_path(
    str(ROOT / "scripts/native-integration.py")
)

integrator = runpy.run_path(
    str(ROOT / "scripts/integrate.py")
)


class NativeIntegrationTests(unittest.TestCase):

    def setUp(self):

        self.config = integrator["build_config"](
            "example-app",
            "Example Application",
            8080,
        )

        self.reference = {
            ".url": {
                "transmission-ee.Application": {
                    "title": "Transmission EE",
                    "icon": "images/icon_{0}.png",
                    "type": "url",
                    "protocol": "",
                    "url": "/app/transmission-ee/",
                    "gatewayPrefix": "/app/transmission-ee",
                    "gatewaySocket": "transmission-gateway.sock",
                    "allUsers": False,
                    "control": {
                        "accessPerm": "readonly",
                    },
                },
            },
        }


    def ui(self):

        return native["build_ui"](
            self.config,
            self.reference,
        )[".url"]["example-app.Application"]

    def test_application_identity(self):

        ui = native["build_ui"](
            self.config,
            self.reference,
        )

        self.assertEqual(
            list(ui[".url"]),
            ["example-app.Application"],
        )

    def test_gateway_prefix(self):

        self.assertEqual(
            self.ui()["gatewayPrefix"],
            "/app/example-app",
        )

    def test_gateway_socket(self):

        self.assertEqual(
            self.ui()["gatewaySocket"],
            "example-app-gateway.sock",
        )

    def test_relative_url(self):

        self.assertEqual(
            self.ui()["url"],
            "/app/example-app/",
        )

    def test_title(self):

        self.assertEqual(
            self.ui()["title"],
            "Example Application",
        )

    def test_no_direct_port(self):

        self.assertNotIn(
            "port",
            self.ui(),
        )

    def test_access_not_all_users(self):

        self.assertFalse(
            self.ui()["allUsers"]
        )

    def test_readonly_access(self):

        self.assertEqual(
            self.ui()["control"]["accessPerm"],
            "readonly",
        )

    def test_unknown_fields_not_copied(self):

        self.reference[".url"][
            "transmission-ee.Application"
        ]["unexpected"] = "private-data"

        self.assertNotIn(
            "unexpected",
            self.ui(),
        )

    def test_invalid_reference_rejected(self):

        with self.assertRaises(ValueError):

            native["build_ui"](
                self.config,
                {},
            )

    def test_wrong_reference_socket_rejected(self):

        self.reference[".url"][
            "transmission-ee.Application"
        ]["gatewaySocket"] = "wrong.sock"

        with self.assertRaises(ValueError):

            self.ui()

    def test_generate_files(self):

        with tempfile.TemporaryDirectory() as tmp:

            output = Path(tmp) / "native"

            native["generate"](
                self.config,
                self.reference,
                output,
            )

            for relative in (
                "app/ui/config",
                "app/bin/gateway-init.py",
                "app/bin/gateway-hook",
                "native-integration.json",
            ):

                self.assertTrue(
                    (output / relative).is_file()
                )

            ast.parse(
                (output / "app/bin/gateway-init.py").read_text()
            )

    def test_existing_output_preserved(self):

        with tempfile.TemporaryDirectory() as tmp:

            output = Path(tmp) / "native"

            output.mkdir()

            original = output / "original.txt"

            original.write_text("keep")

            with self.assertRaises(ValueError):

                native["generate"](
                    self.config,
                    self.reference,
                    output,
                )

            self.assertEqual(
                original.read_text(),
                "keep",
            )

    def test_generated_state_not_runtime_ready(self):

        with tempfile.TemporaryDirectory() as tmp:

            output = Path(tmp) / "native"

            native["generate"](
                self.config,
                self.reference,
                output,
            )

            data = json.loads(
                (output / "native-integration.json").read_text()
            )

            self.assertFalse(
                data["runtime_ready"]
            )

    def test_reference_not_modified(self):

        original = json.dumps(
            self.reference,
            sort_keys=True,
        )

        self.ui()

        self.assertEqual(
            json.dumps(
                self.reference,
                sort_keys=True,
            ),
            original,
        )


    def test_native_url_container(self):

        result = native["build_ui"](
            self.config,
            self.reference,
        )

        self.assertEqual(
            set(result), {".url"}
        )

    def test_reference_icon_not_inherited(self):

        self.assertNotIn(
            "icon", self.ui()
        )

    def test_access_permission_not_top_level(self):

        self.assertNotIn(
            "accessPerm", self.ui()
        )

        self.assertEqual(
            self.ui()["control"],
            {"accessPerm": "readonly"},
        )

    def test_reference_control_not_inherited(self):

        entry = self.reference[".url"][
            "transmission-ee.Application"
        ]

        entry["control"]["unexpected"] = True

        self.assertEqual(
            self.ui()["control"],
            {"accessPerm": "readonly"},
        )

    def test_flat_reference_rejected(self):

        with self.assertRaises(ValueError):

            native["build_ui"](
                self.config,
                self.reference[".url"],
            )

    def test_actual_transmission_ui(self):

        reference = json.loads(
            (
                ROOT.parents[1]
                / "package/transmission-ee/app/ui/config"
            ).read_text()
        )

        result = native["build_ui"](
            self.config,
            reference,
        )

        entry = result[".url"][
            "example-app.Application"
        ]

        self.assertEqual(
            entry["gatewayPrefix"],
            "/app/example-app",
        )

        self.assertEqual(
            entry["gatewaySocket"],
            "example-app-gateway.sock",
        )

        self.assertEqual(
            entry["control"],
            {"accessPerm": "readonly"},
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
