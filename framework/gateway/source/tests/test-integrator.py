#!/usr/bin/env python3

import json
import runpy
import tempfile
import unittest

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]

module = runpy.run_path(
    str(ROOT / "scripts/integrate.py")
)

build = module["build_config"]
inspect = module["inspect_package"]
plan = module["build_plan"]
generate = module["generate_bundle"]


class IntegratorTests(unittest.TestCase):

    def config(self):

        return build(
            "example-app",
            "Example Application",
            8080,
        )

    def test_generic_application(self):

        data = self.config()

        self.assertEqual(
            data["application"]["appname"],
            "example-app",
        )

        self.assertEqual(
            data["gateway"]["prefix"],
            "/app/example-app",
        )

        self.assertEqual(
            data["gateway"]["socket"],
            "example-app-gateway.sock",
        )

    def test_default_disabled(self):

        data = self.config()

        self.assertFalse(
            data["gateway"]["enabled"]
        )

        self.assertFalse(
            data["gateway"]["allow_http"]
        )

        self.assertEqual(
            data["gateway"]["public_origins"],
            [],
        )

    def test_loopback_upstream(self):

        self.assertEqual(
            self.config()["upstream"]["host"],
            "127.0.0.1",
        )

    def test_transmission_adapter(self):

        data = build(
            "transmission-ee",
            "Transmission EE",
            9091,
            "/transmission/web/",
            "transmission",
        )

        self.assertEqual(
            data["authentication"]["mode"],
            "basic-session",
        )

        self.assertEqual(
            data["upstream"]["adapter"],
            "transmission",
        )

    def test_invalid_transmission_entry(self):

        with self.assertRaises(ValueError):

            build(
                "transmission-ee",
                "Transmission EE",
                9091,
                "/",
                "transmission",
            )

    def test_invalid_appname(self):

        for name in (
            "../app",
            "app/name",
            "app name",
            "",
            "app;test",
        ):

            with self.subTest(name=name):

                with self.assertRaises(ValueError):
                    build(name, "Test", 8080)

    def test_invalid_port(self):

        for port in (
            0, -1, 65536, True, "8080"
        ):

            with self.subTest(port=port):

                with self.assertRaises(ValueError):

                    build(
                        "example-app",
                        "Test",
                        port,
                    )

    def test_invalid_entry(self):

        for entry in (
            "//example.test",
            "/../",
            "/test?query=1",
            "/%2f",
            "relative/path",
        ):

            with self.subTest(entry=entry):

                with self.assertRaises(ValueError):

                    build(
                        "example-app",
                        "Test",
                        8080,
                        entry,
                    )

    def test_invalid_title(self):

        with self.assertRaises(ValueError):

            build(
                "example-app",
                "Invalid\nTitle",
                8080,
            )

    def test_package_inspection(self):

        with tempfile.TemporaryDirectory() as tmp:

            package = Path(tmp)

            (package / "manifest").write_text(
                "appname=example-app\n"
                "version=1.0.0\n"
                "platform=x86\n"
            )

            data = inspect(package)

            self.assertEqual(
                data["appname"],
                "example-app",
            )

            self.assertEqual(
                data["platform"],
                "x86",
            )

    def test_manifest_not_executed(self):

        with tempfile.TemporaryDirectory() as tmp:

            package = Path(tmp)

            marker = package / "executed"

            (package / "manifest").write_text(
                "appname=example-app\n"
                f"title=$(touch {marker})\n"
            )

            inspect(package)

            self.assertFalse(marker.exists())

    def test_plan_read_only(self):

        with tempfile.TemporaryDirectory() as tmp:

            package = Path(tmp)

            manifest = package / "manifest"

            manifest.write_text(
                "appname=example-app\n"
            )

            original = manifest.read_bytes()

            data = plan(
                package,
                self.config(),
            )

            self.assertFalse(
                data["modifies_existing_package"]
            )

            self.assertEqual(
                manifest.read_bytes(),
                original,
            )

            self.assertEqual(
                list(package.iterdir()),
                [manifest],
            )

    def test_identity_mismatch(self):

        with tempfile.TemporaryDirectory() as tmp:

            package = Path(tmp)

            (package / "manifest").write_text(
                "appname=other-app\n"
            )

            with self.assertRaises(ValueError):

                plan(
                    package,
                    self.config(),
                )

    def test_bundle_generation(self):

        with tempfile.TemporaryDirectory() as tmp:

            output = Path(tmp) / "bundle"

            generate(
                output,
                self.config(),
            )

            expected = {
                "gateway.json",
                "integration.json",
                "network-discovery.py",
                "wizard-install.json",
                "wizard-config.json",
                "README.txt",
            }

            self.assertEqual(
                {
                    path.name
                    for path in output.iterdir()
                },
                expected,
            )

            data = json.loads(
                (output / "gateway.json").read_text()
            )

            self.assertEqual(
                data,
                self.config(),
            )

            self.assertEqual(
                (output / "gateway.json").stat().st_mode
                & 0o777,
                0o600,
            )

    def test_bundle_not_runtime_ready(self):

        with tempfile.TemporaryDirectory() as tmp:

            output = Path(tmp) / "bundle"

            generate(
                output,
                self.config(),
            )

            data = json.loads(
                (
                    output / "integration.json"
                ).read_text()
            )

            self.assertFalse(
                data["runtime_ready"]
            )

            self.assertTrue(
                data["authentication_review_required"]
            )

    def test_install_default_skip(self):

        with tempfile.TemporaryDirectory() as tmp:

            output = Path(tmp) / "bundle"

            generate(
                output,
                self.config(),
            )

            data = json.loads(
                (
                    output / "wizard-install.json"
                ).read_text()
            )

            fields = {
                item["field"]: item
                for item in data["items"]
            }

            self.assertEqual(
                fields["wizard_gateway_mode"]["initValue"],
                "skip",
            )

    def test_existing_output_protected(self):

        with tempfile.TemporaryDirectory() as tmp:

            output = Path(tmp) / "bundle"

            output.mkdir()

            marker = output / "original"

            marker.write_text("keep me")

            with self.assertRaises(FileExistsError):

                generate(
                    output,
                    self.config(),
                )

            self.assertEqual(
                marker.read_text(),
                "keep me",
            )


if __name__ == "__main__":

    unittest.main(verbosity=2)
