#!/usr/bin/env python3

import json
import os
import socket
import subprocess
import sys
import tempfile
import unittest

from pathlib import Path


MODULE = Path(__file__).resolve().parents[1]
ROOT = MODULE.parents[1]

MANAGER = (
    ROOT
    / "package/transmission-ee/app/bin/manage-config.py"
)


def free_port():

    with socket.socket() as sock:

        sock.bind(("127.0.0.1", 0))

        return sock.getsockname()[1]


class CorePlanTests(unittest.TestCase):

    def setUp(self):

        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name)
        self.config = self.root / "config"
        self.downloads = self.root / "downloads"

        self.config.mkdir()
        self.downloads.mkdir()

        self.settings = self.config / "settings.json"

        self.env = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith("wizard_")
        }

        self.env.pop("TRIM_TEMP_LOGFILE", None)

        self.env["TRIM_PKGVAR"] = str(self.root)

        self.env["TRIM_DATA_SHARE_PATHS"] = str(
            self.downloads
        )

        rpc = free_port()
        peer = free_port()

        while peer == rpc:
            peer = free_port()

        install_env = dict(self.env)

        install_env.update({
            "wizard_rpc_port": str(rpc),
            "wizard_peer_port": str(peer),
            "wizard_rpc_username": "testuser",
            "wizard_rpc_password": "TestPassword123!",
            "wizard_download_dir": str(self.downloads),
            "wizard_profile": "balanced",
            "wizard_incomplete_mode": "auto",
        })

        subprocess.run(
            [sys.executable, str(MANAGER), "install"],
            env=install_env,
            check=True,
            capture_output=True,
        )

        self.original = self.settings.read_bytes()

    def plan(self, **values):

        env = dict(self.env)

        for key, value in values.items():

            env["wizard_" + key] = value

        result = subprocess.run(
            [sys.executable, str(MANAGER), "plan"],
            env=env,
            check=True,
            capture_output=True,
            text=True,
        )

        self.assertEqual(
            self.settings.read_bytes(),
            self.original,
        )

        self.assertNotIn(
            "TestPassword123!",
            result.stdout,
        )

        return json.loads(result.stdout)

    def test_no_changes(self):

        plan = self.plan()

        self.assertFalse(plan["changed"])

        self.assertFalse(
            plan["restart_required"]
        )

        self.assertEqual(
            plan["changed_keys"], []
        )

    def test_gateway_only_ignored(self):

        plan = self.plan(
            gateway_mode="auto",
            gateway_debug="enabled",
        )

        self.assertFalse(plan["changed"])

    def test_rpc_port_changed(self):

        old = json.loads(self.original)

        port = free_port()

        while port in (
            old["rpc-port"],
            old["peer-port"],
        ):

            port = free_port()

        plan = self.plan(
            rpc_port=str(port)
        )

        self.assertTrue(plan["changed"])

        self.assertIn(
            "rpc-port",
            plan["changed_keys"],
        )

        self.assertEqual(
            plan["rpc_port"], port
        )

    def test_password_changed(self):

        plan = self.plan(
            rpc_password="NewPassword123!"
        )

        self.assertTrue(
            plan["credentials_changed"]
        )

        self.assertIn(
            "rpc-password",
            plan["changed_keys"],
        )

        self.assertNotIn(
            "NewPassword123!",
            json.dumps(plan),
        )

    def test_blank_password_preserved(self):

        plan = self.plan(
            rpc_password=""
        )

        self.assertFalse(
            plan["credentials_changed"]
        )

        self.assertFalse(
            plan["changed"]
        )

    def test_performance_changed(self):

        plan = self.plan(
            profile="high"
        )

        self.assertTrue(plan["changed"])

        self.assertIn(
            "cache-size-mb",
            plan["changed_keys"],
        )

    def test_existing_port_conflict(self):

        with socket.socket() as sock:

            sock.bind(("0.0.0.0", 0))
            sock.listen()

            port = sock.getsockname()[1]

            env = dict(self.env)

            env["wizard_rpc_port"] = str(port)

            result = subprocess.run(
                [
                    sys.executable,
                    str(MANAGER),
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
                self.original,
            )

    def test_plan_no_backup_created(self):

        backups = self.root / "backups"

        before = (
            list(backups.iterdir())
            if backups.exists()
            else []
        )

        self.plan(profile="high")

        after = (
            list(backups.iterdir())
            if backups.exists()
            else []
        )

        self.assertEqual(before, after)


if __name__ == "__main__":

    unittest.main(verbosity=2)
