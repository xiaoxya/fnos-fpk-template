#!/usr/bin/env python3

import json
import os
import runpy
import socket
import subprocess
import sys
import tempfile
import unittest

from pathlib import Path

MODULE = Path(__file__).resolve().parents[1]
ROOT = MODULE.parents[1]

BIN = ROOT / "package/transmission-ee/app/bin"

PLANNER = BIN / "config-planner.py"

MANAGER = BIN / "manage-config.py"

GATEWAY = BIN / "gateway-settings.py"

module = runpy.run_path(
    str(PLANNER)
)

classify = module["transaction_type"]

gateway = runpy.run_path(
    str(GATEWAY)
)


def free_port():

    with socket.socket() as sock:

        sock.bind(("127.0.0.1", 0))

        return sock.getsockname()[1]


class PlannerTests(unittest.TestCase):

    def setUp(self):

        self.temp = tempfile.TemporaryDirectory()

        self.addCleanup(
            self.temp.cleanup
        )

        self.root = Path(self.temp.name)

        self.config = self.root / "config"

        self.downloads = self.root / "downloads"

        self.config.mkdir()
        self.downloads.mkdir()

        self.settings = (
            self.config / "settings.json"
        )

        self.gateway_path = (
            self.config / "gateway.json"
        )

        self.env = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith("wizard_")
        }

        self.env.pop(
            "TRIM_TEMP_LOGFILE", None
        )

        self.env.update({
            "TRIM_PKGVAR": str(self.root),
            "TRIM_DATA_SHARE_PATHS": str(
                self.downloads
            ),
        })

        rpc = free_port()
        peer = free_port()

        while rpc == peer:
            peer = free_port()

        self.rpc = rpc

        self.install_env = dict(
            self.env
        )

        self.install_env.update({
            "wizard_rpc_port": str(rpc),
            "wizard_peer_port": str(peer),
            "wizard_rpc_username": "testuser",
            "wizard_rpc_password": "TestPassword123!",
            "wizard_download_dir": str(
                self.downloads
            ),
            "wizard_profile": "balanced",
            "wizard_incomplete_mode": "auto",
        })

        subprocess.run(
            [
                sys.executable,
                str(MANAGER),
                "install",
            ],
            env=self.install_env,
            check=True,
            capture_output=True,
        )

        self.gateway_config = {
            "enabled": True,
            "allow_http": False,
            "public_origins": [
                "https://192.168.50.20:5667",
                "https://nas.example.test",
            ],
            "debug": False,
        }

        self.gateway_path.write_text(
            json.dumps(
                gateway["to_standard"](
                    self.gateway_config,
                    rpc,
                )
            )
        )

    def plan(self, **values):

        env = dict(self.env)

        env.update({
            "wizard_" + key: value
            for key, value in values.items()
        })

        before_core = self.settings.read_bytes()

        before_gateway = (
            self.gateway_path.read_bytes()
            if self.gateway_path.exists()
            else None
        )

        result = subprocess.run(
            [
                sys.executable,
                str(PLANNER),
                "plan",
            ],
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )

        self.assertEqual(
            self.settings.read_bytes(),
            before_core,
        )

        after_gateway = (
            self.gateway_path.read_bytes()
            if self.gateway_path.exists()
            else None
        )

        self.assertEqual(
            after_gateway,
            before_gateway,
        )

        self.assertNotIn(
            "TestPassword123!",
            result.stdout,
        )

        return json.loads(
            result.stdout
        )

    def test_noop(self):

        plan = self.plan()

        self.assertEqual(
            plan["transaction"], "noop"
        )

        self.assertFalse(
            any(plan["actions"].values())
        )

    def test_gateway_debug_only(self):

        plan = self.plan(
            gateway_debug="enabled"
        )

        self.assertEqual(
            plan["transaction"],
            "gateway-only",
        )

        self.assertFalse(
            plan["actions"]["restart_core"]
        )

        self.assertTrue(
            plan["actions"]["restart_gateway"]
        )

    def test_gateway_address_changed(self):

        plan = self.plan(
            gateway_mode="manual",
            gateway_ip="10.20.30.40",
        )

        self.assertEqual(
            plan["transaction"],
            "gateway-only",
        )

        self.assertFalse(
            plan["actions"]["write_core"]
        )

        origins = (
            plan["gateway"]["target"]
            ["gateway"]["public_origins"]
        )

        self.assertIn(
            "https://10.20.30.40:5667",
            origins,
        )

        self.assertIn(
            "https://nas.example.test",
            origins,
        )

    def test_gateway_disabled(self):

        plan = self.plan(
            gateway_mode="disable"
        )

        self.assertEqual(
            plan["transaction"],
            "gateway-only",
        )

        self.assertFalse(
            plan["gateway"]["target"]
            ["gateway"]["enabled"]
        )

    def test_core_performance_changed(self):

        plan = self.plan(
            profile="high"
        )

        self.assertEqual(
            plan["transaction"], "full"
        )

        self.assertTrue(
            plan["actions"]["restart_core"]
        )

    def test_password_changed(self):

        plan = self.plan(
            rpc_password="AnotherPassword123!"
        )

        self.assertEqual(
            plan["transaction"], "full"
        )

        self.assertTrue(
            plan["core"]["credentials_changed"]
        )

        self.assertNotIn(
            "AnotherPassword123!",
            json.dumps(plan),
        )

    def test_rpc_port_synchronization(self):

        port = free_port()

        old = json.loads(
            self.settings.read_text()
        )

        while port in (
            old["rpc-port"],
            old["peer-port"],
        ):
            port = free_port()

        plan = self.plan(
            rpc_port=str(port)
        )

        self.assertEqual(
            plan["transaction"], "full"
        )

        self.assertEqual(
            plan["gateway"]["target"]
            ["upstream"]["port"],
            port,
        )

        self.assertTrue(
            plan["actions"]["write_gateway"]
        )

    def test_legacy_write_only(self):

        self.gateway_path.write_text(
            json.dumps(
                self.gateway_config
            )
        )

        plan = self.plan()

        self.assertEqual(
            plan["transaction"],
            "write-only",
        )

        self.assertTrue(
            plan["gateway"]["migration_required"]
        )

        self.assertFalse(
            plan["actions"]["restart_core"]
        )

        self.assertFalse(
            plan["actions"]["restart_gateway"]
        )

    def test_combined_change(self):

        plan = self.plan(
            profile="high",
            gateway_debug="enabled",
        )

        self.assertEqual(
            plan["transaction"], "full"
        )

        self.assertTrue(
            plan["actions"]["write_core"]
        )

        self.assertTrue(
            plan["actions"]["write_gateway"]
        )

    def test_missing_gateway_keep(self):

        self.gateway_path.unlink()

        plan = self.plan()

        self.assertEqual(
            plan["transaction"], "noop"
        )

        self.assertFalse(
            self.gateway_path.exists()
        )

    def test_invalid_gateway_input(self):

        env = dict(self.env)

        env.update({
            "wizard_gateway_mode": "manual",
            "wizard_gateway_ip": "127.0.0.1",
        })

        before_core = self.settings.read_bytes()

        before_gateway = (
            self.gateway_path.read_bytes()
        )

        result = subprocess.run(
            [
                sys.executable,
                str(PLANNER),
                "plan",
            ],
            env=env,
            capture_output=True,
            text=True,
        )

        self.assertNotEqual(
            result.returncode, 0
        )

        self.assertEqual(
            self.settings.read_bytes(),
            before_core,
        )

        self.assertEqual(
            self.gateway_path.read_bytes(),
            before_gateway,
        )

    def test_decision_priority(self):

        self.assertEqual(
            classify(
                {"changed": True},
                {
                    "restart_required": True,
                    "write_required": True,
                }
            ),
            "full",
        )


if __name__ == "__main__":

    unittest.main(verbosity=2)
