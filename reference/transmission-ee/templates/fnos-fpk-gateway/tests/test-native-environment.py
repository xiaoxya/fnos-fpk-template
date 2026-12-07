#!/usr/bin/env python3

import json
import os
import subprocess
import tempfile
import unittest

from pathlib import Path


MODULE = Path(__file__).resolve().parents[1]
ROOT = MODULE.parents[1]
PKG = ROOT / "package/transmission-ee"

HOST_PATH = (
    "/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
)


class NativeEnvironmentTests(unittest.TestCase):

    def setUp(self):

        self.temp = tempfile.TemporaryDirectory()

        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name)

        self.app = self.root / "app"
        self.var = self.root / "var"

        (self.app / "bin").mkdir(parents=True)
        self.var.mkdir()

        self.env = {
            "PATH": "/nonexistent",
            "TRIM_APPDEST": str(self.app),
            "TRIM_PKGVAR": str(self.var),
            "TRIM_APP_STATUS": "CONFIG",
            "wizard_gateway_mode": "keep",
            "wizard_gateway_debug": "disabled",
            "LD_LIBRARY_PATH": "/nonexistent",
            "LD_PRELOAD": "",
        }


        # RC7.1: install the real lifecycle coordinator
        # and its Python dependencies into the temporary
        # application fixture. Preserve existing mock
        # leaf service controllers.

        import shutil

        source_bin = (
            Path(__file__).resolve().parents[3]
            / "package/transmission-ee/app/bin"
        )

        assert (
            source_bin / "lifecycle-control.py"
        ).is_file(), source_bin

        candidates = set()

        for value in vars(self).values():

            if isinstance(value, dict):

                appdest = value.get("TRIM_APPDEST")

                if isinstance(appdest, (str, Path)):

                    candidate = Path(appdest) / "bin"

                    if candidate.is_dir():

                        candidates.add(candidate.resolve())

            if isinstance(value, (str, Path)):

                candidate = Path(value)

                for directory in (
                    candidate,
                    candidate / "bin",
                    candidate / "app/bin",
                ):

                    if not directory.is_dir():

                        continue

                    if directory.name != "bin":

                        continue

                    if (
                        (directory / "config-transaction").exists()
                        or (directory / "service-control").exists()
                        or directory.parent.name == "app"
                    ):

                        candidates.add(directory.resolve())

            if hasattr(value, "name"):

                name = value.name

                if isinstance(name, (str, Path)):

                    candidate = Path(name) / "app/bin"

                    if candidate.is_dir():

                        candidates.add(candidate.resolve())

        candidates.discard(source_bin.resolve())

        candidates = {
            directory
            for directory in candidates
            if directory.is_relative_to(
                Path("/tmp").resolve()
            )
        }

        assert len(candidates) == 1, (
            "Unable to identify unique temporary app/bin",
            candidates,
        )

        fixture_bin = candidates.pop()

        for dependency in source_bin.glob("*.py"):

            target = fixture_bin / dependency.name

            if not target.exists():

                shutil.copy2(
                    dependency,
                    target,
                )


    def run_script(self, script, *args):

        return subprocess.run(
            ["/bin/bash", str(script), *args],
            cwd=self.root,
            env=self.env,
            capture_output=True,
            text=True,
            timeout=10,
        )

    def write_executable(self, name, source):

        path = self.app / "bin" / name

        path.write_text(source)
        path.chmod(0o755)

        return path

    def install_transaction_probe(self):

        return self.write_executable(
            "config-transaction",
            """#!/usr/bin/python3
import json
import os
import subprocess
import sys

from pathlib import Path

lock = Path(os.environ["TRIM_PKGVAR"]) / "lifecycle.lock"

result = subprocess.run(
    [
        "/usr/bin/flock",
        "--nonblock",
        "--exclusive",
        str(lock),
        "/usr/bin/true",
    ],
    capture_output=True,
)

print(json.dumps({
    "path": os.environ.get("PATH"),
    "ld_library_path": "LD_LIBRARY_PATH" in os.environ,
    "ld_preload": "LD_PRELOAD" in os.environ,
    "gateway_mode": os.environ.get("wizard_gateway_mode"),
    "gateway_debug": os.environ.get("wizard_gateway_debug"),
    "app_status": os.environ.get("TRIM_APP_STATUS"),
    "lock_held": result.returncode == 1,
}))

sys.exit(int(os.environ.get("PROBE_EXIT_CODE", "0")))
""",
        )

    def test_init_without_environment(self):

        result = subprocess.run(
            [
                "/bin/bash",
                str(PKG / "cmd/config_init"),
            ],
            env={},
            cwd=self.root,
            capture_output=True,
            text=True,
            timeout=5,
        )

        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertEqual(result.stderr, "")

    def test_native_callback_normalizes_path(self):

        self.install_transaction_probe()

        result = self.run_script(
            PKG / "cmd/config_callback"
        )

        self.assertEqual(
            result.returncode, 0, result.stderr
        )

        data = json.loads(result.stdout)

        self.assertEqual(data["path"], HOST_PATH)

    def test_native_callback_isolates_libraries(self):

        self.install_transaction_probe()

        result = self.run_script(
            PKG / "cmd/config_callback"
        )

        self.assertEqual(
            result.returncode, 0, result.stderr
        )

        data = json.loads(result.stdout)

        self.assertFalse(data["ld_library_path"])
        self.assertFalse(data["ld_preload"])

    def test_native_callback_preserves_wizard_input(self):

        self.install_transaction_probe()

        result = self.run_script(
            PKG / "cmd/config_callback"
        )

        self.assertEqual(
            result.returncode, 0, result.stderr
        )

        data = json.loads(result.stdout)

        self.assertEqual(data["gateway_mode"], "keep")
        self.assertEqual(data["gateway_debug"], "disabled")
        self.assertEqual(data["app_status"], "CONFIG")

    def test_native_callback_holds_lifecycle_lock(self):

        self.install_transaction_probe()

        result = self.run_script(
            PKG / "cmd/config_callback"
        )

        self.assertEqual(
            result.returncode, 0, result.stderr
        )

        data = json.loads(result.stdout)

        self.assertTrue(data["lock_held"])

        # Verify that the lock is released after completion.

        result = subprocess.run(
            [
                "/usr/bin/flock",
                "--nonblock",
                "--exclusive",
                str(self.var / "lifecycle.lock"),
                "/usr/bin/true",
            ],
            capture_output=True,
            timeout=5,
        )

        self.assertEqual(result.returncode, 0)

    def test_native_callback_propagates_failure(self):

        self.install_transaction_probe()

        self.env["PROBE_EXIT_CODE"] = "17"

        result = self.run_script(
            PKG / "cmd/config_callback"
        )

        self.assertEqual(result.returncode, 17)

    def test_transaction_launcher_environment(self):

        self.write_executable(
            "config-transaction.py",
            """import json
import os

print(json.dumps({
    "path": os.environ.get("PATH"),
    "ld_library_path": "LD_LIBRARY_PATH" in os.environ,
    "ld_preload": "LD_PRELOAD" in os.environ,
    "gateway_debug": os.environ.get("wizard_gateway_debug"),
}))
""",
        )

        result = self.run_script(
            PKG / "app/bin/config-transaction"
        )

        self.assertEqual(
            result.returncode, 0, result.stderr
        )

        data = json.loads(result.stdout)

        self.assertEqual(data["path"], HOST_PATH)
        self.assertFalse(data["ld_library_path"])
        self.assertFalse(data["ld_preload"])
        self.assertEqual(data["gateway_debug"], "disabled")

    def test_main_status_normalizes_environment(self):

        self.write_executable(
            "service-control",
            """#!/usr/bin/python3
import json
import os
import sys

print(json.dumps({
    "action": sys.argv[1],
    "path": os.environ.get("PATH"),
    "ld_library_path": "LD_LIBRARY_PATH" in os.environ,
    "ld_preload": "LD_PRELOAD" in os.environ,
}))
""",
        )

        result = self.run_script(
            PKG / "cmd/main",
            "status",
        )

        self.assertEqual(
            result.returncode, 0, result.stderr
        )

        data = json.loads(result.stdout)

        self.assertEqual(data["action"], "status")
        self.assertEqual(data["path"], HOST_PATH)
        self.assertFalse(data["ld_library_path"])
        self.assertFalse(data["ld_preload"])


if __name__ == "__main__":

    unittest.main(verbosity=2)
