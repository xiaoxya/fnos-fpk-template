#!/usr/bin/env python3

import copy
import json
import os
import runpy
import tempfile
import unittest

from pathlib import Path


MODULE = Path(__file__).resolve().parents[1]
ROOT = MODULE.parents[1]

BIN = ROOT / "package/transmission-ee/app/bin"

writer = runpy.run_path(
    str(BIN / "core-frozen-writer.py")
)

patch_module = writer["PATCH"]

Error = writer["FrozenWriterError"]
PatchError = patch_module["CorePatchError"]
Conflict = patch_module["CorePatchConflict"]

apply_frozen = writer["apply_frozen"]
prepare = writer["prepare"]
load_settings = writer["load_settings"]


class FrozenWriterTests(unittest.TestCase):

    def setUp(self):

        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name)

        self.config = self.root / "config"
        self.config.mkdir(mode=0o700)

        self.downloads = self.root / "downloads"
        self.downloads.mkdir()

        self.settings = self.config / "settings.json"

        self.old = {
            "rpc-port": 19091,
            "peer-port": 41413,
            "rpc-enabled": True,
            "rpc-url": "/transmission/",
            "rpc-authentication-required": True,
            "rpc-username": "testuser",
            "rpc-password": "{test-password-hash}",
            "peer-port-random-on-start": False,
            "download-dir": str(self.downloads),
            "incomplete-dir-enabled": False,
            "cache-size-mb": 128,
            "peer-limit-global": 500,
            "peer-limit-per-torrent": 100,
            "speed-limit-down": 100,
        }

        self.new = copy.deepcopy(self.old)

        self.new["cache-size-mb"] = 512

        self.write_current(self.old)

        self.probes = []

    def write_current(self, data):

        self.settings.write_text(
            json.dumps(data)
        )

        self.settings.chmod(0o600)

    def port_probe(self, port, udp=False):

        self.probes.append((port, udp))

        return True

    def plan(self):

        changes = patch_module[
            "changed_keys"
        ](self.old, self.new)

        result = patch_module[
            "build_patch"
        ](self.old, self.new)

        return {
            **result,
            "changed": bool(changes),
            "restart_required": bool(changes),
            "changed_keys": changes,
            "credentials_changed": any(
                key in changes
                for key in (
                    "rpc-password",
                    "rpc-username",
                )
            ),
            "rpc_port": self.new["rpc-port"],
            "peer_port": self.new["peer-port"],
        }

    def apply(self, plan=None, probe=None):

        return apply_frozen(
            self.settings,
            self.plan() if plan is None else plan,
            port_probe=(
                self.port_probe
                if probe is None else probe
            ),
        )

    def current(self):

        return load_settings(
            self.settings
        )

    def test_frozen_write(self):

        result = self.apply()

        self.assertTrue(result["written"])

        self.assertEqual(
            result["changed_keys"],
            ["cache-size-mb"],
        )

        self.assertEqual(
            self.current()["cache-size-mb"],
            512,
        )

    def test_private_file_permissions(self):

        self.settings.chmod(0o644)

        self.apply()

        self.assertEqual(
            self.settings.stat().st_mode & 0o777,
            0o600,
        )

    def test_runtime_setting_preserved(self):

        current = copy.deepcopy(self.old)
        current["speed-limit-down"] = 999

        self.write_current(current)

        self.apply()

        self.assertEqual(
            self.current()["speed-limit-down"],
            999,
        )

    def test_runtime_password_hash_preserved(self):

        current = copy.deepcopy(self.old)

        current["rpc-password"] = (
            "{runtime-password-hash}"
        )

        self.write_current(current)

        self.apply()

        self.assertEqual(
            self.current()["rpc-password"],
            "{runtime-password-hash}",
        )

    def test_conflicting_field_rejected(self):

        current = copy.deepcopy(self.old)
        current["cache-size-mb"] = 256

        self.write_current(current)

        before = self.settings.read_bytes()

        with self.assertRaises(Conflict):

            self.apply()

        self.assertEqual(
            self.settings.read_bytes(), before
        )

    def test_noop_does_not_write(self):

        self.new = copy.deepcopy(self.old)

        before = self.settings.read_bytes()

        result = self.apply()

        self.assertFalse(result["written"])

        self.assertEqual(
            self.settings.read_bytes(), before
        )

        self.assertEqual(self.probes, [])

    def test_already_applied_target(self):

        self.write_current(self.new)

        result = self.apply()

        self.assertFalse(result["written"])

    def test_both_ports_checked(self):

        self.apply()

        self.assertEqual(
            self.probes,
            [
                (19091, False),
                (41413, True),
            ],
        )

    def test_rpc_port_unavailable(self):

        before = self.settings.read_bytes()

        with self.assertRaises(Error):

            self.apply(
                probe=lambda port, udp=False:
                    port != 19091
            )

        self.assertEqual(
            self.settings.read_bytes(), before
        )

    def test_peer_port_unavailable(self):

        before = self.settings.read_bytes()

        with self.assertRaises(Error):

            self.apply(
                probe=lambda port, udp=False:
                    not udp
            )

        self.assertEqual(
            self.settings.read_bytes(), before
        )

    def test_invalid_performance_value(self):

        self.new["cache-size-mb"] = 99999

        with self.assertRaises(Error):

            self.apply()

    def test_invalid_peer_relationship(self):

        self.new["peer-limit-global"] = 50

        with self.assertRaises(Error):

            self.apply()

    def test_authentication_disable_rejected(self):

        self.new["rpc-authentication-required"] = False

        with self.assertRaises(PatchError):

            self.apply()

    def test_rpc_disable_rejected(self):

        self.new["rpc-enabled"] = False

        with self.assertRaises(Error):

            self.apply()

    def test_credential_change_rejected(self):

        self.new["rpc-password"] = (
            "test-new-password"
        )

        with self.assertRaises(PatchError):

            self.apply()

    def test_invalid_download_directory(self):

        self.new["download-dir"] = str(
            self.root / "nonexistent"
        )

        with self.assertRaises(Error):

            self.apply()

    def test_incomplete_directory_created(self):

        target = self.downloads / "incomplete"

        self.new["incomplete-dir"] = str(target)
        self.new["incomplete-dir-enabled"] = True

        self.apply()

        self.assertTrue(target.is_dir())

    def test_prepare_does_not_create_directory(self):

        target = self.downloads / "incomplete"

        self.new["incomplete-dir"] = str(target)
        self.new["incomplete-dir-enabled"] = True

        before = self.settings.read_bytes()

        prepare(
            self.settings,
            self.plan(),
            port_probe=self.port_probe,
        )

        self.assertFalse(target.exists())

        self.assertEqual(
            self.settings.read_bytes(), before
        )

    def test_nonempty_incomplete_directory_rejected(self):

        previous = self.downloads / "incomplete"
        previous.mkdir()

        (previous / "test.part").write_text(
            "test-data"
        )

        self.old["incomplete-dir"] = str(previous)
        self.old["incomplete-dir-enabled"] = True

        self.new = copy.deepcopy(self.old)

        self.new["incomplete-dir-enabled"] = False

        self.write_current(self.old)

        before = self.settings.read_bytes()

        with self.assertRaises(Error):

            self.apply()

        self.assertEqual(
            self.settings.read_bytes(), before
        )

        self.assertTrue(
            (previous / "test.part").exists()
        )

    def test_symlink_settings_rejected(self):

        target = self.root / "protected.json"

        target.write_bytes(
            self.settings.read_bytes()
        )

        self.settings.unlink()
        self.settings.symlink_to(target)

        before = target.read_bytes()

        with self.assertRaises(OSError):

            self.apply()

        self.assertEqual(
            target.read_bytes(), before
        )

    def test_hardlinked_settings_rejected(self):

        os.link(
            self.settings,
            self.root / "linked.json",
        )

        with self.assertRaises(Error):

            self.apply()

    def test_duplicate_json_keys_rejected(self):

        self.settings.write_text(
            '{"rpc-port":19091,"rpc-port":29091}'
        )

        with self.assertRaises(Error):

            self.current()

    def test_invalid_json_constant_rejected(self):

        self.settings.write_text(
            '{"cache-size-mb":NaN}'
        )

        with self.assertRaises(Error):

            self.current()

    def test_unsafe_directory_permissions(self):

        self.config.chmod(0o755)

        before = self.settings.read_bytes()

        with self.assertRaises(Error):

            self.apply()

        self.assertEqual(
            self.settings.read_bytes(), before
        )

    def test_mutation_during_validation_rejected(self):

        def modifying_probe(port, udp=False):

            current = self.current()

            current["speed-limit-down"] = 777

            self.write_current(current)

            return True

        with self.assertRaises(Error):

            self.apply(probe=modifying_probe)

        current = self.current()

        self.assertEqual(
            current["cache-size-mb"], 128
        )

        self.assertEqual(
            current["speed-limit-down"], 777
        )

    def test_no_temporary_file_left(self):

        self.apply()

        self.assertEqual(
            list(
                self.config.glob(
                    ".settings-frozen-*"
                )
            ),
            [],
        )


class RealFrozenWriterTests(unittest.TestCase):

    def setUp(self):

        module = runpy.run_path(
            str(
                MODULE
                / "tests/test-wizard-planner-v2.py"
            )
        )

        self.fixture = module[
            "WizardPlannerV2Tests"
        ]("test_v2_default_submission")

        self.addCleanup(
            self.fixture.doCleanups
        )

        self.fixture.setUp()

        self.fixture.settings.parent.chmod(
            0o700
        )

    def plan(self):

        return self.fixture.execute_plan({
            "wizard_v2_performance_action":
                "modify",
            "wizard_v2_profile":
                "high",
        })["core"]

    def test_real_plan_frozen_write(self):

        plan = self.plan()

        result = apply_frozen(
            self.fixture.settings,
            plan,
            port_probe=lambda port, udp=False:
                True,
        )

        self.assertTrue(
            result["written"]
        )

        settings = load_settings(
            self.fixture.settings
        )

        self.assertEqual(
            settings["cache-size-mb"],
            512,
        )

        self.assertEqual(
            settings["peer-limit-global"],
            1000,
        )

        self.assertEqual(
            settings["download-queue-size"],
            10,
        )

    def test_real_plan_runtime_writeback(self):

        plan = self.plan()

        settings = load_settings(
            self.fixture.settings
        )

        settings["speed-limit-down"] = 1234

        settings["rpc-password"] = (
            "{test-runtime-hash}"
        )

        self.fixture.settings.write_text(
            json.dumps(settings)
        )

        apply_frozen(
            self.fixture.settings,
            plan,
            port_probe=lambda port, udp=False:
                True,
        )

        result = load_settings(
            self.fixture.settings
        )

        self.assertEqual(
            result["cache-size-mb"], 512
        )

        self.assertEqual(
            result["speed-limit-down"], 1234
        )

        self.assertEqual(
            result["rpc-password"],
            "{test-runtime-hash}",
        )


if __name__ == "__main__":

    unittest.main(verbosity=2)
