#!/usr/bin/env python3

import os
import runpy
import socket
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]

runtime = runpy.run_path(
    str(ROOT / "scripts/gateway-runtime.py")
)

integrator = runpy.run_path(
    str(ROOT / "scripts/integrate.py")
)

build = integrator["build_config"]

launch = runtime["build_launch_plan"]

validate_socket = runtime["validate_socket_path"]

validate_binary = runtime["validate_binary"]

architecture = runtime["normalize_architecture"]

clean = runtime["clean_environment"]


def elf_header(machine):

    data = bytearray(64)

    data[:4] = b"\x7fELF"

    data[4] = 2
    data[5] = 1
    data[6] = 1

    data[18:20] = machine.to_bytes(
        2, "little"
    )

    return data


class RuntimeTests(unittest.TestCase):

    def setUp(self):

        self.temp = tempfile.TemporaryDirectory(
            prefix="gwrt-"
        )

        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name)

        self.app = self.root / "app"
        self.var = self.root / "var"

        self.app.mkdir()
        self.var.mkdir()

        (self.app / "bin").mkdir()

        self.binary = (
            self.app / "bin/fnos-fpk-gateway"
        )

        self.binary.write_bytes(
            elf_header(62)
        )

        self.binary.chmod(0o755)

        self.generic = build(
            "example-app",
            "Example Application",
            8080,
        )

        self.transmission = build(
            "transmission-ee",
            "Transmission EE",
            9091,
            "/transmission/web/",
            "transmission",
        )

    def plan(self, config=None):

        return launch(
            config or self.generic,
            self.app,
            self.var,
            architecture="amd64",
        )

    def enable_transmission(self):

        self.transmission[
            "gateway"
        ]["enabled"] = True

        self.transmission[
            "gateway"
        ]["public_origins"] = [
            "https://nas.example.test"
        ]

        return self.transmission

    def test_generic_setup_mode(self):

        plan = self.plan()

        self.assertEqual(
            plan["mode"], "setup"
        )

        self.assertIn(
            "--setup-page", plan["argv"]
        )

        self.assertNotIn(
            "--upstream", plan["argv"]
        )

    def test_transmission_setup_mode(self):

        plan = self.plan(self.transmission)

        self.assertEqual(
            plan["mode"], "setup"
        )

        self.assertIn(
            "--setup-page", plan["argv"]
        )

    def test_transmission_proxy_mode(self):

        plan = self.plan(
            self.enable_transmission()
        )

        self.assertEqual(
            plan["mode"], "proxy"
        )

        self.assertIn(
            "basic-session", plan["argv"]
        )

        self.assertIn(
            "http://127.0.0.1:9091",
            plan["argv"],
        )

        self.assertNotIn(
            "--setup-page", plan["argv"]
        )

    def test_legacy_socket_compatibility(self):

        plan = self.plan(
            self.transmission
        )

        self.assertEqual(
            Path(plan["socket"]).name,
            "transmission-gateway.sock",
        )

    def test_health_path(self):

        self.assertEqual(
            self.plan()["health_path"],
            "/app/example-app/health",
        )

    def test_origin_argument(self):

        plan = self.plan(
            self.enable_transmission()
        )

        self.assertIn(
            "https://nas.example.test",
            plan["argv"],
        )

    def test_http_explicit_enablement(self):

        cfg = self.enable_transmission()

        cfg["gateway"]["allow_http"] = True

        cfg["gateway"]["public_origins"].append(
            "http://192.168.1.20:5666"
        )

        self.assertIn(
            "--allow-http",
            self.plan(cfg)["argv"],
        )

    def test_http_disabled_by_default(self):

        plan = self.plan(
            self.enable_transmission()
        )

        self.assertNotIn(
            "--allow-http", plan["argv"]
        )

    def test_debug_flag(self):

        self.generic["logging"]["debug"] = True

        self.assertIn(
            "--debug", self.plan()["argv"]
        )

    def test_default_log_rotation(self):

        args = self.plan()["argv"]

        self.assertEqual(
            args[args.index("--log-max-mib") + 1],
            "5",
        )

        self.assertEqual(
            args[args.index("--log-backups") + 1],
            "3",
        )

    def test_amd64_elf(self):

        self.assertEqual(
            validate_binary(
                self.binary, "x86_64"
            ),
            "amd64",
        )

    def test_arm64_elf(self):

        self.binary.write_bytes(
            elf_header(183)
        )

        self.assertEqual(
            validate_binary(
                self.binary, "aarch64"
            ),
            "arm64",
        )

    def test_architecture_mismatch(self):

        with self.assertRaises(ValueError):

            validate_binary(
                self.binary, "arm64"
            )

    def test_invalid_elf(self):

        self.binary.write_text(
            "not ELF"
        )

        with self.assertRaises(ValueError):

            self.plan()

    def test_unsupported_architecture(self):

        with self.assertRaises(ValueError):

            architecture("i686")

    def test_non_executable_binary(self):

        self.binary.chmod(0o600)

        with self.assertRaises(ValueError):

            self.plan()

    def test_binary_symlink_rejected(self):

        target = self.binary.with_name(
            "real-gateway"
        )

        self.binary.rename(target)

        self.binary.symlink_to(target)

        with self.assertRaises(ValueError):

            self.plan()

    def test_socket_length_limit(self):

        with self.assertRaises(ValueError):

            validate_socket(
                Path("/tmp") / ("a" * 100),
                "gateway.sock",
            )

    def test_socket_traversal_rejected(self):

        with self.assertRaises(ValueError):

            validate_socket(
                self.app,
                "../gateway.sock",
            )

    def test_existing_regular_file_rejected(self):

        path = (
            self.app / "example-app-gateway.sock"
        )

        path.write_text("keep me")

        with self.assertRaises(ValueError):

            self.plan()

        self.assertEqual(
            path.read_text(),
            "keep me",
        )

    def test_socket_symlink_rejected(self):

        path = (
            self.app / "example-app-gateway.sock"
        )

        path.symlink_to(
            self.root / "missing"
        )

        with self.assertRaises(ValueError):

            self.plan()

    def test_existing_socket_plan_allowed(self):

        path = (
            self.app / "example-app-gateway.sock"
        )

        with socket.socket(
            socket.AF_UNIX
        ) as sock:

            sock.bind(str(path))

            self.assertEqual(
                self.plan()["socket"],
                str(path),
            )

    def test_log_symlink_rejected(self):

        (self.var / "gateway.log").symlink_to(
            self.root / "missing"
        )

        with self.assertRaises(ValueError):

            self.plan()

    def test_environment_isolation(self):

        env = clean({
            "PATH": "/usr/bin",
            "LD_LIBRARY_PATH": "/app/lib",
            "LD_PRELOAD": "/tmp/test.so",
            "LD_AUDIT": "/tmp/audit.so",
            "TRIM_APPDEST": "/app",
        })

        self.assertNotIn(
            "LD_LIBRARY_PATH", env
        )

        self.assertNotIn(
            "LD_PRELOAD", env
        )

        self.assertNotIn(
            "LD_AUDIT", env
        )

        self.assertEqual(
            env["PATH"], "/usr/bin"
        )

        self.assertEqual(
            env["TRIM_APPDEST"], "/app"
        )

    def test_generic_proxy_rejected(self):

        self.generic["gateway"]["enabled"] = True

        self.generic["gateway"]["public_origins"] = [
            "https://nas.example.test"
        ]

        with self.assertRaises(ValueError):

            self.plan()

    def test_plan_read_only(self):

        before = set(self.root.rglob("*"))

        self.plan()

        after = set(self.root.rglob("*"))

        self.assertEqual(before, after)

    def test_root_execution_rejected(self):

        with patch("os.geteuid", return_value=0):

            with self.assertRaises(ValueError):

                runtime["execute_plan"](
                    self.plan()
                )


if __name__ == "__main__":

    unittest.main(verbosity=2)
