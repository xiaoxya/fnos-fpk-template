#!/usr/bin/env python3

import json
import os
import runpy
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch

module_root = Path(__file__).resolve().parents[1]
repo = module_root.parents[1]

script = (
    repo
    / "package/transmission-ee/app/bin/gateway-settings.py"
)

module = runpy.run_path(str(script))

build = module["build_config"]
plan = module["create_plan"]
save = module["save_config"]
standard = module["to_standard"]


class GatewaySettingsTests(unittest.TestCase):

    def setUp(self):

        self.old = {
            "enabled": True,
            "allow_http": True,
            "public_origins": [
                "https://192.168.50.20:5667",
                "http://192.168.50.20:5666",
                "https://nas.example.test:4443",
            ],
            "debug": False,
        }

        self.environment = patch.dict(
            os.environ,
            {
                k: v
                for k, v in os.environ.items()
                if not k.startswith("wizard_gateway_")
            },
            clear=True,
        )

        self.environment.start()

        self.addCleanup(
            self.environment.stop
        )

    def configure(self, **values):

        for key, value in values.items():

            os.environ[
                "wizard_gateway_" + key
            ] = value

    def discover(self):

        return {
            "selected": "10.20.30.40"
        }

    def test_keep_unchanged(self):

        self.assertEqual(
            build(self.old), self.old
        )

    def test_auto_preserves_domain(self):

        self.configure(mode="auto")

        result = build(
            self.old, self.discover
        )

        self.assertEqual(
            result["public_origins"],
            [
                "https://10.20.30.40:5667",
                "http://10.20.30.40:5666",
                "https://nas.example.test:4443",
            ],
        )

    def test_manual_override(self):

        self.configure(
            mode="auto",
            ip="10.0.0.10",
        )

        result = build(
            self.old, self.discover
        )

        self.assertIn(
            "https://10.0.0.10:5667",
            result["public_origins"],
        )

    def test_disable_preserves_addresses(self):

        self.configure(mode="disable")

        result = build(self.old)

        self.assertFalse(result["enabled"])

        self.assertEqual(
            result["public_origins"],
            self.old["public_origins"],
        )

    def test_restore_disabled_gateway(self):

        self.old["enabled"] = False

        self.configure(mode="enable")

        self.assertTrue(
            build(self.old)["enabled"]
        )

    def test_disable_http(self):

        self.configure(
            mode="auto",
            http="disabled",
        )

        result = build(
            self.old, self.discover
        )

        self.assertFalse(result["allow_http"])

        self.assertFalse(any(
            x.startswith("http://")
            for x in result["public_origins"]
        ))

    def test_custom_append(self):

        self.configure(
            mode="auto",
            domain_mode="append",
            origins="https://new.example.test",
        )

        result = build(
            self.old, self.discover
        )

        self.assertIn(
            "https://new.example.test",
            result["public_origins"],
        )

        self.assertIn(
            "https://nas.example.test:4443",
            result["public_origins"],
        )

    def test_custom_replace(self):

        self.configure(
            mode="auto",
            domain_mode="replace",
            origins="https://new.example.test",
        )

        result = build(
            self.old, self.discover
        )

        self.assertNotIn(
            "https://nas.example.test:4443",
            result["public_origins"],
        )

        self.assertIn(
            "https://new.example.test",
            result["public_origins"],
        )

    def test_custom_clear(self):

        self.configure(
            mode="auto",
            domain_mode="clear",
        )

        result = build(
            self.old, self.discover
        )

        self.assertEqual(
            len(result["public_origins"]), 2
        )

    def test_discovery_failure(self):

        self.configure(mode="auto")

        with self.assertRaises(ValueError):

            build(
                self.old,
                lambda: {"selected": None},
            )

    def test_manual_ip_required(self):

        self.configure(mode="manual")

        with self.assertRaises(ValueError):
            build(self.old)

    def test_public_http_rejected(self):

        self.configure(
            mode="manual",
            ip="203.0.113.20",
            http="enabled",
        )

        with self.assertRaises(ValueError):
            build(self.old)

    def test_invalid_custom_origin(self):

        self.configure(
            mode="auto",
            domain_mode="append",
            origins="https://example.test/path",
        )

        with self.assertRaises(ValueError):

            build(
                self.old, self.discover
            )

    def test_debug_only(self):

        self.configure(debug="enabled")

        result = build(self.old)

        self.assertTrue(result["debug"])

        self.assertEqual(
            result["public_origins"],
            self.old["public_origins"],
        )

    def test_port_inheritance(self):

        self.old["public_origins"][0] = (
            "https://192.168.50.20:8443"
        )

        self.configure(mode="auto")

        result = build(
            self.old, self.discover
        )

        self.assertIn(
            "https://10.20.30.40:8443",
            result["public_origins"],
        )

    def test_explicit_port(self):

        self.configure(
            mode="auto",
            https_port="9443",
        )

        result = build(
            self.old, self.discover
        )

        self.assertIn(
            "https://10.20.30.40:9443",
            result["public_origins"],
        )

    def test_multiple_ports_require_input(self):

        self.old["public_origins"].append(
            "https://192.168.50.20:8443"
        )

        self.configure(mode="auto")

        with self.assertRaises(ValueError):

            build(
                self.old, self.discover
            )

    def test_missing_config_keep(self):

        with tempfile.TemporaryDirectory() as tmp:

            path = Path(tmp) / "gateway.json"

            result = plan(path, 9091)

            self.assertFalse(
                result["write_required"]
            )

            self.assertFalse(path.exists())

    def test_standard_config_no_change(self):

        with tempfile.TemporaryDirectory() as tmp:

            path = Path(tmp) / "gateway.json"

            path.write_text(
                json.dumps(
                    standard(self.old, 9091)
                )
            )

            result = plan(path, 9091)

            self.assertFalse(result["changed"])

            self.assertFalse(
                result["write_required"]
            )

            self.assertFalse(
                result["restart_required"]
            )

    def test_legacy_plan_read_only(self):

        with tempfile.TemporaryDirectory() as tmp:

            path = Path(tmp) / "gateway.json"

            path.write_text(
                json.dumps(self.old)
            )

            before = path.read_bytes()

            result = plan(path, 19091)

            self.assertTrue(
                result["migration_required"]
            )

            self.assertTrue(
                result["write_required"]
            )

            self.assertFalse(
                result["restart_required"]
            )

            self.assertEqual(
                result["target"]["upstream"]["port"],
                19091,
            )

            self.assertEqual(
                path.read_bytes(), before
            )

    def test_atomic_save_and_backup(self):

        with tempfile.TemporaryDirectory() as tmp:

            path = Path(tmp) / "gateway.json"

            path.write_text(
                json.dumps(self.old)
            )

            target = standard(
                self.old, 19091
            )

            save(path, target)

            self.assertEqual(
                json.loads(path.read_text()),
                target,
            )

            self.assertEqual(
                path.stat().st_mode & 0o777,
                0o600,
            )

            backups = list(
                Path(tmp).glob(
                    "gateway-backup-*.json"
                )
            )

            self.assertEqual(len(backups), 1)

            self.assertEqual(
                json.loads(backups[0].read_text()),
                self.old,
            )

    def test_rpc_port_sync(self):

        with tempfile.TemporaryDirectory() as tmp:

            path = Path(tmp) / "gateway.json"

            path.write_text(
                json.dumps(
                    standard(self.old, 9091)
                )
            )

            result = plan(path, 19091)

            self.assertTrue(
                result["write_required"]
            )

            self.assertEqual(
                result["target"]["upstream"]["port"],
                19091,
            )


if __name__ == "__main__":

    unittest.main(verbosity=2)
