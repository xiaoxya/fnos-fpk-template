#!/usr/bin/env python3

import json
import runpy
import tempfile
import unittest

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]

manager = runpy.run_path(
    str(ROOT / "scripts/package-integration.py")
)

generator = runpy.run_path(
    str(ROOT / "scripts/integrate.py")
)

integrate = manager["integrate"]
verify = manager["verify"]
remove = manager["remove"]

Error = manager["IntegrationError"]

METADATA = manager["METADATA"]


def fake_elf(machine):

    data = bytearray(64)

    data[:4] = b"\x7fELF"

    data[4] = 2
    data[5] = 1
    data[6] = 1

    data[18:20] = machine.to_bytes(
        2, "little"
    )

    return data


class IntegrationTests(unittest.TestCase):

    def setUp(self):

        self.temp = tempfile.TemporaryDirectory(
            prefix="gwint-"
        )

        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name)

        self.package = self.root / "source"
        self.output = self.root / "output"

        self.package.mkdir()

        self.manifest = self.package / "manifest"

        self.manifest.write_text(
            "appname=example-app\n"
            "version=1.0.0\n"
            "platform=x86\n"
        )

        (self.package / "app/bin").mkdir(
            parents=True
        )

        (self.package / "cmd").mkdir()

        self.original = (
            self.package / "cmd/main"
        )

        self.original.write_text(
            "#!/bin/sh\nexit 0\n"
        )

        self.original.chmod(0o755)

        self.binary = self.root / "gateway"

        self.binary.write_bytes(
            fake_elf(62)
        )

        self.binary.chmod(0o755)

        self.config = generator[
            "build_config"
        ](
            "example-app",
            "Example Application",
            8080,
        )

    def deploy(self):

        return integrate(
            self.package,
            self.output,
            self.config,
            self.binary,
        )

    def test_integrate_components(self):

        result = self.deploy()

        self.assertFalse(
            result["runtime_ready"]
        )

        self.assertEqual(
            result["managed_files"], 11
        )

        self.assertTrue(
            (self.output / METADATA).is_file()
        )


        # The integrated Bundle must contain all three
        # canonical Schema dependencies and their inventory
        # entries, not merely report the expected count.

        import json
        from pathlib import Path

        integrated = Path(result["output"])

        metadata = json.loads(
            (
                integrated
                / ".fnos-gateway-integration.json"
            ).read_text()
        )

        inventory = metadata["files"]

        self.assertEqual(len(inventory), 11)

        canonical = (
            Path(__file__).resolve().parents[1]
            / "scripts"
        )

        for name in (
            "config-schema.py",
            "config-schema-v2.py",
            "config-compat.py",
        ):

            relative = "app/bin/" + name

            self.assertIn(relative, inventory)

            installed = integrated / relative

            self.assertTrue(installed.is_file())

            self.assertFalse(installed.is_symlink())

            self.assertEqual(
                installed.read_bytes(),
                (canonical / name).read_bytes(),
            )


    def test_original_package_unchanged(self):

        before = {
            str(p.relative_to(self.package)):
                p.read_bytes()
            for p in self.package.rglob("*")
            if p.is_file()
        }

        self.deploy()

        after = {
            str(p.relative_to(self.package)):
                p.read_bytes()
            for p in self.package.rglob("*")
            if p.is_file()
        }

        self.assertEqual(before, after)

    def test_original_lifecycle_preserved(self):

        self.deploy()

        self.assertEqual(
            (self.output / "cmd/main").read_bytes(),
            self.original.read_bytes(),
        )

    def test_verify(self):

        self.deploy()

        self.assertTrue(
            verify(self.output)["valid"]
        )

    def test_existing_output_rejected(self):

        self.output.mkdir()

        with self.assertRaises(Error):
            self.deploy()

    def test_existing_component_preserved(self):

        path = (
            self.package
            / "app/bin/gateway-control.py"
        )

        path.write_text("existing application")

        with self.assertRaises(Error):
            self.deploy()

        self.assertEqual(
            path.read_text(),
            "existing application",
        )

        self.assertFalse(
            self.output.exists()
        )

    def test_architecture_mismatch(self):

        self.binary.write_bytes(
            fake_elf(183)
        )

        with self.assertRaises(ValueError):
            self.deploy()

    def test_arm64_package(self):

        self.manifest.write_text(
            "appname=example-app\n"
            "platform=arm\n"
        )

        self.binary.write_bytes(
            fake_elf(183)
        )

        result = self.deploy()

        self.assertEqual(
            result["architecture"],
            "arm64",
        )

    def test_identity_mismatch(self):

        self.manifest.write_text(
            "appname=another-app\n"
            "platform=x86\n"
        )

        with self.assertRaises(Error):
            self.deploy()

    def test_symbolic_link_rejected(self):

        target = self.root / "outside"

        target.mkdir()

        (self.package / "app/gateway").symlink_to(
            target
        )

        with self.assertRaises(Error):
            self.deploy()

        self.assertEqual(
            list(target.iterdir()), []
        )

    def test_tampered_file_rejected(self):

        self.deploy()

        path = (
            self.output
            / "app/bin/gateway-control.py"
        )

        path.write_text("modified")

        with self.assertRaises(Error):
            verify(self.output)

    def test_missing_file_rejected(self):

        self.deploy()

        (
            self.output
            / "app/bin/gateway-runtime.py"
        ).unlink()

        with self.assertRaises(Error):
            verify(self.output)

    def test_modified_permissions_rejected(self):

        self.deploy()

        (
            self.output
            / "app/bin/gateway-runtime.py"
        ).chmod(0o644)

        with self.assertRaises(Error):
            verify(self.output)

    def test_remove_dry_run(self):

        self.deploy()

        result = remove(self.output)

        self.assertTrue(
            result["dry_run"]
        )

        self.assertTrue(
            verify(self.output)["valid"]
        )

    def test_remove_components(self):

        self.deploy()

        result = remove(
            self.output,
            apply=True,
        )

        self.assertTrue(
            result["removed"]
        )

        self.assertFalse(
            (self.output / METADATA).exists()
        )

        self.assertTrue(
            (self.output / "cmd/main").exists()
        )

        self.assertTrue(
            (self.output / "app/bin").is_dir()
        )

    def test_remove_preserves_unmanaged_file(self):

        self.deploy()

        path = (
            self.output
            / "app/gateway/custom.txt"
        )

        path.write_text("keep me")

        remove(
            self.output,
            apply=True,
        )

        self.assertEqual(
            path.read_text(),
            "keep me",
        )

    def test_remove_refuses_modified_file(self):

        self.deploy()

        path = (
            self.output
            / "app/bin/gateway-control.py"
        )

        path.write_text("modified")

        with self.assertRaises(Error):

            remove(
                self.output,
                apply=True,
            )

        self.assertTrue(
            (
                self.output
                / "app/bin/fnos-fpk-gateway"
            ).exists()
        )

        self.assertEqual(
            path.read_text(),
            "modified",
        )

    def test_metadata_traversal_rejected(self):

        self.deploy()

        path = self.output / METADATA

        data = json.loads(
            path.read_text()
        )

        data["files"]["../outside"] = {
            "sha256": "0" * 64,
            "mode": 0o600,
        }

        path.write_text(
            json.dumps(data)
        )

        with self.assertRaises(Error):
            verify(self.output)

    def test_output_inside_source_rejected(self):

        with self.assertRaises(Error):

            integrate(
                self.package,
                self.package / "nested",
                self.config,
                self.binary,
            )

    def test_proxy_not_automatically_enabled(self):

        self.deploy()

        config = json.loads(
            (
                self.output
                / "app/gateway/defaults.json"
            ).read_text()
        )

        self.assertFalse(
            config["gateway"]["enabled"]
        )

    def test_install_wizard_default_skip(self):

        self.deploy()

        step = json.loads(
            (
                self.output
                / "app/gateway/wizard-install.json"
            ).read_text()
        )

        fields = {
            item["field"]: item
            for item in step["items"]
        }

        self.assertEqual(
            fields["wizard_gateway_mode"]["initValue"],
            "skip",
        )


if __name__ == "__main__":

    unittest.main(verbosity=2)
