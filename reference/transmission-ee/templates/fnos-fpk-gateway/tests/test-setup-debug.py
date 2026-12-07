#!/usr/bin/env python3

import copy
import json
import os
import runpy
import subprocess
import sys
import tempfile
import unittest

from pathlib import Path


MODULE = Path(__file__).resolve().parents[1]
ROOT = MODULE.parents[1]

READER = (
    ROOT
    / "package/transmission-ee/app/bin/gateway-config.py"
)

ENGINE = runpy.run_path(str(READER))

ORIGIN = "https://192.168.50.10:5667"


class SetupDebugTests(unittest.TestCase):

    def setUp(self):

        temporary = tempfile.TemporaryDirectory()

        self.addCleanup(temporary.cleanup)

        self.root = Path(temporary.name)
        self.config = self.root / "config"

        self.config.mkdir(mode=0o700)

        self.gateway = self.config / "gateway.json"
        self.settings = self.config / "settings.json"

        self.document = ENGINE["to_standard"](
            {
                "enabled": False,
                "allow_http": False,
                "public_origins": [ORIGIN],
                "debug": True,
            },
            19091,
        )

        self.settings.write_text(
            json.dumps({
                "rpc-port": 19091,
                "rpc-authentication-required": True,
            })
        )

        self.write(self.document)

    def write(self, document):

        self.gateway.write_text(
            json.dumps(document)
        )

    def execute(self):

        environment = dict(os.environ)

        environment["TRIM_PKGVAR"] = str(
            self.root
        )

        result = subprocess.run(
            [
                sys.executable,
                str(READER),
            ],
            env=environment,
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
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

    def test_setup_debug_enabled(self):

        self.assert_setup(debug=True)

    def test_setup_debug_disabled(self):

        self.document["logging"]["debug"] = False

        self.write(self.document)

        self.assert_setup()

    def test_proxy_debug_enabled(self):

        self.document["gateway"]["enabled"] = True

        self.write(self.document)

        self.assertEqual(
            self.execute(),
            [
                "enabled",
                ORIGIN,
                "19091",
                "false",
                "true",
            ],
        )

    def test_proxy_debug_disabled(self):

        self.document["gateway"]["enabled"] = True
        self.document["logging"]["debug"] = False

        self.write(self.document)

        self.assertEqual(
            self.execute(),
            [
                "enabled",
                ORIGIN,
                "19091",
                "false",
                "false",
            ],
        )

    def test_missing_gateway_fails_closed(self):

        self.gateway.unlink()

        self.assert_setup()

    def test_invalid_json_fails_closed(self):

        self.gateway.write_text("{invalid")

        self.assert_setup()

    def test_invalid_origin_fails_closed(self):

        self.document["gateway"]["public_origins"] = [
            "http://public.example.test"
        ]

        self.write(self.document)

        self.assert_setup()

    def test_invalid_schema_fails_closed(self):

        self.document["schema_version"] = 999

        self.write(self.document)

        self.assert_setup()

    def test_invalid_debug_type_fails_closed(self):

        self.document["logging"]["debug"] = "true"

        self.write(self.document)

        self.assert_setup()

    def test_invalid_identity_fails_closed(self):

        self.document["application"]["appname"] = (
            "other-application"
        )

        self.write(self.document)

        self.assert_setup()

    def test_setup_without_core_settings(self):

        self.settings.unlink()

        self.assert_setup(debug=True)

    def test_proxy_invalid_auth_fails_closed(self):

        self.document["gateway"]["enabled"] = True

        self.write(self.document)

        self.settings.write_text(
            json.dumps({
                "rpc-port": 19091,
                "rpc-authentication-required": False,
            })
        )

        self.assert_setup()

    def test_legacy_setup_debug(self):

        self.write({
            "enabled": False,
            "allow_http": False,
            "public_origins": [ORIGIN],
            "debug": True,
        })

        self.assert_setup(debug=True)

    def test_empty_origins_setup_preserves_debug(self):

        self.document["gateway"]["enabled"] = True
        self.document["gateway"]["public_origins"] = []

        self.write(self.document)

        self.assert_setup(debug=True)

    def test_reader_does_not_write_configuration(self):

        before = self.gateway.read_bytes()

        inode = self.gateway.stat().st_ino
        mtime = self.gateway.stat().st_mtime_ns

        self.assert_setup(debug=True)

        self.assertEqual(
            self.gateway.read_bytes(),
            before,
        )

        self.assertEqual(
            self.gateway.stat().st_ino,
            inode,
        )

        self.assertEqual(
            self.gateway.stat().st_mtime_ns,
            mtime,
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
