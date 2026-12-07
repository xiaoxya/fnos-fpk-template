#!/usr/bin/env python3

import ast
import copy
import json
import os
import runpy
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch


MODULE = Path(__file__).resolve().parents[1]
SCRIPTS = MODULE / "scripts"

RUNTIME = SCRIPTS / "gateway-runtime.py"
PACKAGE = SCRIPTS / "package-integration.py"

COMPAT = runpy.run_path(
    str(SCRIPTS / "config-compat.py")
)

MODEL = COMPAT["V2"]

DEPENDENCIES = (
    "config-schema.py",
    "config-schema-v2.py",
    "config-compat.py",
)

HTTPS = "https://192.168.50.20:8667"
HTTP = "http://192.168.50.20:8666"
DOMAIN = "https://new.example.test"


class GenericSchemaRuntimeTests(unittest.TestCase):

    def setUp(self):

        temporary = tempfile.TemporaryDirectory()

        self.addCleanup(temporary.cleanup)

        self.root = Path(temporary.name)

        self.app = self.root / "app"
        self.bin = self.app / "bin"
        self.var = self.root / "var"

        self.bin.mkdir(parents=True)
        self.var.mkdir()

        for name in (
            *DEPENDENCIES,
            "gateway-runtime.py",
        ):

            shutil.copy2(
                SCRIPTS / name,
                self.bin / name,
            )

        # Minimal ELF fixture for launch-plan validation.
        # It is never executed.

        binary = self.bin / "fnos-fpk-gateway"

        machine = (
            183
            if os.uname().machine in (
                "aarch64", "arm64"
            )
            else 62
        )

        elf = bytearray(64)

        elf[:4] = b"\x7fELF"
        elf[4] = 2
        elf[5] = 1
        elf[6] = 1

        struct.pack_into("<H", elf, 16, 2)
        struct.pack_into("<H", elf, 18, machine)
        struct.pack_into("<I", elf, 20, 1)
        struct.pack_into("<H", elf, 52, 64)

        binary.write_bytes(elf)
        binary.chmod(0o755)

        self.runtime = runpy.run_path(
            str(self.bin / "gateway-runtime.py")
        )

        self.v1 = json.loads(
            (
                MODULE
                / "examples/transmission.json"
            ).read_text()
        )

        self.v1["gateway"].update({
            "enabled": True,
            "allow_http": True,
            "public_origins": [
                HTTPS, HTTP, DOMAIN,
            ],
        })

        self.v1["logging"]["debug"] = False

        self.v2 = COMPAT[
            "migration_preview"
        ](self.v1)

        self.classified = MODEL["classify_lan"](
            self.v2,
            "192.168.50.20",
            8667,
            8666,
        )

        self.classified = MODEL[
            "classify_custom"
        ](
            self.classified,
            [DOMAIN],
        )

    def build(self, document):

        original = copy.deepcopy(document)

        plan = self.runtime[
            "build_launch_plan"
        ](
            document,
            self.app,
            self.var,
        )

        self.assertEqual(
            document,
            original,
        )

        return plan

    def setup_document(self):

        document = copy.deepcopy(
            self.classified
        )

        document["gateway"]["enabled"] = False

        return document

    def cli(self, document):

        path = self.root / "gateway.json"

        path.write_text(
            json.dumps(document)
        )

        before = path.read_bytes()

        result = subprocess.run(
            [
                sys.executable,
                "-I",
                str(
                    self.bin
                    / "gateway-runtime.py"
                ),
                "plan",
                "--config", str(path),
                "--app-dir", str(self.app),
                "--var-dir", str(self.var),
            ],
            env={
                "PATH": "/usr/bin:/bin",
                "HOME": str(self.root),
                "LANG": "C.UTF-8",
            },
            cwd=self.root,
            capture_output=True,
            text=True,
            timeout=15,
        )

        self.assertEqual(
            path.read_bytes(),
            before,
        )

        return result

    def test_cross_version_launch_plan(self):

        self.assertEqual(
            self.build(self.v1),
            self.build(self.v2),
        )

    def test_classified_launch_plan(self):

        self.assertEqual(
            self.build(self.v1),
            self.build(self.classified),
        )

    def test_setup_cross_version(self):

        v1 = copy.deepcopy(self.v1)
        v1["gateway"]["enabled"] = False

        self.assertEqual(
            self.build(v1),
            self.build(
                self.setup_document()
            ),
        )

    def test_setup_debug_enabled(self):

        document = self.setup_document()

        document["logging"]["debug"] = True

        result = self.build(document)

        self.assertEqual(
            result["mode"], "setup"
        )

        self.assertIn(
            "--debug",
            result["argv"],
        )

        self.assertNotIn(
            "--upstream",
            result["argv"],
        )

    def test_setup_debug_disabled(self):

        result = self.build(
            self.setup_document()
        )

        self.assertNotIn(
            "--debug",
            result["argv"],
        )

    def test_proxy_debug_enabled(self):

        self.v2["logging"]["debug"] = True

        result = self.build(self.v2)

        self.assertIn(
            "--debug", result["argv"]
        )

    def test_http_port_memory(self):

        document = copy.deepcopy(
            self.classified
        )

        document["gateway"]["allow_http"] = False

        document = MODEL[
            "rebuild_origins"
        ](document)

        result = self.build(document)

        self.assertNotIn(
            "--allow-http",
            result["argv"],
        )

        self.assertEqual(
            document["address_management"][
                "lan"
            ]["http_port"],
            8666,
        )

        document["gateway"]["allow_http"] = True

        document = MODEL[
            "rebuild_origins"
        ](document)

        result = self.build(document)

        self.assertIn(
            "--allow-http",
            result["argv"],
        )

        self.assertIn(
            HTTP,
            document["gateway"]["public_origins"],
        )

    def test_private_custom_https(self):

        private = "https://10.0.0.20:8443"

        self.classified["address_management"][
            "custom_origins"
        ].append(private)

        document = MODEL[
            "rebuild_origins"
        ](self.classified)

        result = self.build(document)

        argv = result["argv"]

        origins = argv[
            argv.index("--public-origin") + 1
        ].split(",")

        self.assertIn(private, origins)

    def test_invalid_metadata_rejected(self):

        self.v2["address_management"][
            "unclassified_origins"
        ].clear()

        with self.assertRaises(ValueError):

            self.build(self.v2)

    def test_invalid_authentication_rejected(self):

        self.v2["authentication"]["mode"] = "none"

        with self.assertRaises(ValueError):

            self.build(self.v2)

    def test_invalid_upstream_rejected(self):

        self.v2["upstream"]["host"] = "10.0.0.20"

        with self.assertRaises(ValueError):

            self.build(self.v2)

    def test_invalid_socket_rejected(self):

        self.v2["gateway"]["socket"] = "../other.sock"

        with self.assertRaises(ValueError):

            self.build(self.v2)

    def test_unsupported_schema_rejected(self):

        self.v2["schema_version"] = 999

        with self.assertRaises(ValueError):

            self.build(self.v2)

    def test_generic_setup_v2(self):

        generic = json.loads(
            (
                MODULE
                / "examples/generic.json"
            ).read_text()
        )

        migrated = COMPAT[
            "migration_preview"
        ](generic)

        self.assertEqual(
            self.build(generic),
            self.build(migrated),
        )

        self.assertEqual(
            self.build(migrated)["mode"],
            "setup",
        )

    def test_generic_proxy_still_rejected(self):

        generic = json.loads(
            (
                MODULE
                / "examples/generic.json"
            ).read_text()
        )

        migrated = COMPAT[
            "migration_preview"
        ](generic)

        migrated["gateway"]["enabled"] = True

        with self.assertRaises(ValueError):

            self.build(migrated)

    def test_standalone_cli_v1(self):

        result = self.cli(self.v1)

        self.assertEqual(
            result.returncode,
            0,
            result.stderr,
        )

        self.assertEqual(
            json.loads(result.stdout),
            self.build(self.v1),
        )

    def test_standalone_cli_v2(self):

        result = self.cli(self.classified)

        self.assertEqual(
            result.returncode,
            0,
            result.stderr,
        )

        self.assertEqual(
            json.loads(result.stdout),
            self.build(self.v1),
        )

    def test_missing_compat_dependency(self):

        (
            self.bin / "config-compat.py"
        ).unlink()

        result = self.cli(self.v2)

        self.assertNotEqual(
            result.returncode, 0
        )

        self.assertFalse(
            result.stdout.strip()
        )

    def test_missing_v2_dependency(self):

        (
            self.bin / "config-schema-v2.py"
        ).unlink()

        result = self.cli(self.v2)

        self.assertNotEqual(
            result.returncode, 0
        )

        self.assertFalse(
            result.stdout.strip()
        )

    def test_missing_v1_dependency(self):

        (
            self.bin / "config-schema.py"
        ).unlink()

        result = self.cli(self.v1)

        self.assertNotEqual(
            result.returncode, 0
        )

        self.assertFalse(
            result.stdout.strip()
        )

    def test_runtime_does_not_create_process_state(self):

        self.build(self.classified)

        self.assertFalse(
            list(self.var.glob("*.pid"))
        )

        self.assertFalse(
            list(self.app.glob("*.sock"))
        )


class BundleDependencyContractTests(unittest.TestCase):

    def setUp(self):

        self.tree = ast.parse(
            PACKAGE.read_text()
        )

    def manifests(self):

        results = []

        for node in ast.walk(self.tree):

            if not isinstance(
                node,
                (ast.List, ast.Tuple, ast.Set),
            ):
                continue

            values = {
                item.value
                for item in node.elts
                if isinstance(item, ast.Constant)
                and isinstance(item.value, str)
            }

            if "app/bin/config-schema.py" in values:

                if "app/bin/gateway-runtime.py" in values:

                    results.append(values)

        return results

    def test_managed_dependencies_present(self):

        manifests = self.manifests()

        self.assertEqual(
            len(manifests), 1
        )

        for name in DEPENDENCIES:

            self.assertIn(
                "app/bin/" + name,
                manifests[0],
            )

    def test_canonical_dependency_mapping(self):

        mappings = []

        for node in ast.walk(self.tree):

            if not isinstance(node, ast.Dict):
                continue

            entries = {}

            for key, value in zip(
                node.keys, node.values
            ):

                if (
                    isinstance(key, ast.Constant)
                    and isinstance(key.value, str)
                ):

                    entries[key.value] = value

            if (
                "app/bin/config-schema.py"
                in entries
                and "app/bin/gateway-runtime.py"
                in entries
            ):

                mappings.append(entries)

        self.assertEqual(len(mappings), 1)

        for name in DEPENDENCIES:

            value = mappings[0][
                "app/bin/" + name
            ]

            self.assertEqual(
                ast.unparse(value),
                "BASE / " + repr(name),
            )

    def test_canonical_dependencies_exist(self):

        for name in DEPENDENCIES:

            path = SCRIPTS / name

            self.assertTrue(path.is_file())

            self.assertFalse(path.is_symlink())

            ast.parse(path.read_text())


if __name__ == "__main__":
    unittest.main(verbosity=2)
