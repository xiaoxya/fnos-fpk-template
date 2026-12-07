#!/usr/bin/env python3

import copy
import json
import os
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest

from pathlib import Path


MODULE = Path(__file__).resolve().parents[1]
ROOT = MODULE.parents[1]

SOURCE = ROOT / "package/transmission-ee/app/bin"
SYNC = ROOT / "scripts/sync-gateway-schema.sh"

COMPAT = runpy.run_path(
    str(MODULE / "scripts/config-compat.py")
)

ORIGIN = "https://192.168.50.20:8667"
HTTP = "http://192.168.50.20:8666"
DOMAIN = "https://new.example.test"

DEPENDENCIES = (
    "config-schema.py",
    "config-schema-v2.py",
    "config-compat.py",
)


class TransmissionSchemaRuntimeTests(unittest.TestCase):

    def setUp(self):

        temporary = tempfile.TemporaryDirectory()

        self.addCleanup(temporary.cleanup)

        self.root = Path(temporary.name)

        self.app = self.root / "app"
        self.bin = self.app / "bin"

        self.var = self.root / "var"
        self.config = self.var / "config"

        self.bin.mkdir(parents=True)
        self.config.mkdir(parents=True)

        self.reader = self.bin / "gateway-config.py"

        shutil.copy2(
            SOURCE / "gateway-config.py",
            self.reader,
        )

        self.synchronize("install")

        self.engine = runpy.run_path(
            str(self.reader)
        )

        self.gateway = self.config / "gateway.json"
        self.settings = self.config / "settings.json"

        self.v1 = self.engine["to_standard"](
            {
                "enabled": True,
                "allow_http": True,
                "public_origins": [
                    ORIGIN,
                    HTTP,
                    DOMAIN,
                ],
                "debug": False,
            },
            19091,
        )

        self.v2 = COMPAT["migration_preview"](
            self.v1
        )

        self.settings.write_text(
            json.dumps({
                "rpc-port": 19091,
                "rpc-authentication-required": True,
            })
        )

    def synchronize(self, mode, expected=True):

        result = subprocess.run(
            [
                str(SYNC),
                mode,
                str(self.app),
            ],
            capture_output=True,
            text=True,
            timeout=15,
        )

        if expected:

            self.assertEqual(
                result.returncode,
                0,
                result.stderr,
            )

        else:

            self.assertNotEqual(
                result.returncode, 0
            )

        return result

    def write(self, document):

        self.gateway.write_text(
            json.dumps(document)
        )

    def execute(self):

        result = subprocess.run(
            [
                sys.executable,
                "-I",
                str(self.reader),
            ],
            env={
                "PATH": "/usr/bin:/bin",
                "HOME": str(self.root),
                "TRIM_PKGVAR": str(self.var),
                "LANG": "C.UTF-8",
            },
            cwd=self.root,
            capture_output=True,
            text=True,
            timeout=15,
        )

        self.assertEqual(
            result.returncode, 0,
            result.stderr,
        )

        lines = result.stdout.splitlines()

        self.assertEqual(len(lines), 5)

        return lines

    def assert_setup(self, debug=False):

        self.assertEqual(
            self.execute(),
            [
                "setup",
                "-",
                "0",
                "false",
                "true" if debug else "false",
            ],
        )

    def assert_proxy(self, debug=False):

        self.assertEqual(
            self.execute(),
            [
                "enabled",
                ",".join([ORIGIN, HTTP, DOMAIN]),
                "19091",
                "true",
                "true" if debug else "false",
            ],
        )

    def test_v1_runtime(self):

        self.write(self.v1)

        self.assert_proxy()

    def test_v2_runtime(self):

        self.write(self.v2)

        self.assert_proxy()

    def test_cross_version_output_exact(self):

        self.write(self.v1)

        expected = self.execute()

        self.write(self.v2)

        self.assertEqual(
            self.execute(), expected
        )

    def test_legacy_flat_runtime(self):

        self.write({
            "enabled": True,
            "allow_http": True,
            "public_origins": [
                ORIGIN,
                HTTP,
                DOMAIN,
            ],
            "debug": False,
        })

        self.assert_proxy()

    def test_classified_v2_runtime(self):

        model = COMPAT["V2"]

        document = model["classify_lan"](
            self.v2,
            "192.168.50.20",
            8667,
            8666,
        )

        document = model["classify_custom"](
            document,
            [DOMAIN],
        )

        self.write(document)

        self.assert_proxy()

    def test_v2_setup(self):

        self.v2["gateway"]["enabled"] = False

        self.write(self.v2)

        self.assert_setup()

    def test_v2_setup_debug(self):

        self.v2["gateway"]["enabled"] = False
        self.v2["logging"]["debug"] = True

        self.write(self.v2)

        self.assert_setup(debug=True)

    def test_v2_proxy_debug(self):

        self.v2["logging"]["debug"] = True

        self.write(self.v2)

        self.assert_proxy(debug=True)

    def test_v2_setup_without_core_settings(self):

        self.v2["gateway"]["enabled"] = False
        self.v2["logging"]["debug"] = True

        self.settings.unlink()

        self.write(self.v2)

        self.assert_setup(debug=True)

    def test_v2_invalid_metadata_fails_closed(self):

        self.v2["address_management"][
            "unclassified_origins"
        ].clear()

        self.v2["logging"]["debug"] = True

        self.write(self.v2)

        self.assert_setup()

    def test_v2_invalid_authentication(self):

        self.v2["authentication"]["mode"] = "none"

        self.write(self.v2)

        self.assert_setup()

    def test_v2_invalid_upstream(self):

        self.v2["upstream"]["host"] = "10.0.0.20"

        self.write(self.v2)

        self.assert_setup()

    def test_v2_wrong_application(self):

        self.v2["application"]["appname"] = "other-app"

        self.write(self.v2)

        self.assert_setup()

    def test_v2_invalid_core_authentication(self):

        self.write(self.v2)

        self.settings.write_text(
            json.dumps({
                "rpc-port": 19091,
                "rpc-authentication-required": False,
            })
        )

        self.assert_setup()

    def test_unknown_version_rejected(self):

        self.v2["schema_version"] = 999

        self.write(self.v2)

        self.assert_setup()

    def test_duplicate_version_rejected(self):

        self.gateway.write_text(
            '{"schema_version":2,"schema_version":1}'
        )

        self.assert_setup()

    def test_invalid_json_constant_rejected(self):

        self.gateway.write_text(
            '{"schema_version":NaN}'
        )

        self.assert_setup()

    def test_oversized_configuration_rejected(self):

        self.gateway.write_bytes(
            b" " * (1024 * 1024 + 1)
        )

        self.assert_setup()

    def test_missing_schema_dependency_fails_closed(self):

        self.write(self.v2)

        (
            self.bin / "config-compat.py"
        ).unlink()

        self.assert_setup()

    def test_v1_independent_of_optional_v2_modules(self):

        self.write(self.v1)

        for name in DEPENDENCIES:

            (self.bin / name).unlink()

        self.assert_proxy()

    def test_legacy_normalize_rejects_v2(self):

        with self.assertRaises(ValueError):

            self.engine["normalize"](
                self.v2
            )

    def test_legacy_writer_cannot_downgrade_v2(self):

        self.write(self.v2)

        before = self.gateway.read_bytes()

        with self.assertRaises(ValueError):

            self.engine["atomic_write"](
                self.gateway,
                self.v1,
            )

        self.assertEqual(
            self.gateway.read_bytes(),
            before,
        )

    def test_legacy_writer_rejects_unknown_version(self):

        document = copy.deepcopy(self.v2)

        document["schema_version"] = 999

        self.write(document)

        before = self.gateway.read_bytes()

        with self.assertRaises(ValueError):

            self.engine["atomic_write"](
                self.gateway,
                self.v1,
            )

        self.assertEqual(
            self.gateway.read_bytes(),
            before,
        )

    def test_legacy_writer_cannot_create_v2(self):

        with self.assertRaises(ValueError):

            self.engine["atomic_write"](
                self.gateway,
                self.v2,
            )

        self.assertFalse(
            self.gateway.exists()
        )

    def test_v1_writer_remains_supported(self):

        self.write(self.v1)

        document = copy.deepcopy(self.v1)

        document["logging"]["debug"] = True

        self.engine["atomic_write"](
            self.gateway,
            document,
        )

        self.assertEqual(
            json.loads(
                self.gateway.read_text()
            ),
            document,
        )

    def test_gateway_symlink_write_rejected(self):

        target = self.config / "other.json"

        target.write_text(
            json.dumps(self.v1)
        )

        before = target.read_bytes()

        self.gateway.symlink_to(target)

        with self.assertRaises(ValueError):

            self.engine["atomic_write"](
                self.gateway,
                self.v1,
            )

        self.assertEqual(
            target.read_bytes(),
            before,
        )

        self.assertTrue(
            self.gateway.is_symlink()
        )

    def test_runtime_read_does_not_modify_v2(self):

        self.write(self.v2)

        before = self.gateway.read_bytes()

        info = self.gateway.stat()

        self.assert_proxy()

        self.assertEqual(
            self.gateway.read_bytes(),
            before,
        )

        self.assertEqual(
            self.gateway.stat().st_ino,
            info.st_ino,
        )

        self.assertEqual(
            self.gateway.stat().st_mtime_ns,
            info.st_mtime_ns,
        )

    def test_schema_synchronization_exact(self):

        self.synchronize("check")

        for name in DEPENDENCIES:

            self.assertEqual(
                (self.bin / name).read_bytes(),
                (MODULE / "scripts" / name).read_bytes(),
            )

    def test_missing_packaged_dependency_detected(self):

        (
            self.bin / "config-schema-v2.py"
        ).unlink()

        self.synchronize(
            "check",
            expected=False,
        )

    def test_modified_packaged_dependency_detected(self):

        path = self.bin / "config-compat.py"

        with path.open("a") as stream:

            stream.write("\n# modified\n")

        self.synchronize(
            "check",
            expected=False,
        )

    def test_sync_restores_modified_dependency(self):

        path = self.bin / "config-compat.py"

        path.write_text("# outdated copy")

        self.synchronize("install")

        self.synchronize("check")

    def test_dependency_symlink_rejected(self):

        path = self.bin / "config-compat.py"

        path.unlink()

        target = self.root / "target.py"

        target.write_text("# do not modify")

        path.symlink_to(target)

        self.synchronize(
            "install",
            expected=False,
        )

        self.assertEqual(
            target.read_text(),
            "# do not modify",
        )

        self.assertTrue(path.is_symlink())


if __name__ == "__main__":
    unittest.main(verbosity=2)
