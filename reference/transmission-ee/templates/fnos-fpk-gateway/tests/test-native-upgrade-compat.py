#!/usr/bin/env python3

import fcntl
import os
import shutil
import subprocess
import tarfile
import tempfile
import unittest

from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
SOURCE = ROOT / "package/transmission-ee/cmd/upgrade_init"


class UpgradeTests(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(
            prefix="upgrade-compat-"
        )
        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name)
        self.app = self.root / "app"
        self.var = self.root / "var"
        self.bin = self.app / "bin"

        self.bin.mkdir(parents=True)
        self.var.mkdir(mode=0o700)
        (self.var / "config").mkdir(mode=0o700)

        self.settings = (
            self.var / "config/settings.json"
        )

        self.settings.write_text('{"rpc-port":19091}\n')
        self.settings.chmod(0o600)

        self.log = self.root / "calls.log"

        self.env = {
            "PATH": "/usr/bin:/bin",
            "TRIM_APPDEST": str(self.app),
            "TRIM_PKGVAR": str(self.var),
            "TRIM_TEMP_LOGFILE": str(self.root / "error.log"),
            "TEST_CALL_LOG": str(self.log),
        }

        self.script = self.root / "upgrade_init"

        shutil.copy2(SOURCE, self.script)

        self.controller(
            '''
echo "$1" >> "$TEST_CALL_LOG"
case "$1" in
    stop) exit 0 ;;
    status) exit 3 ;;
    *) exit 1 ;;
esac
'''
        )

    def controller(self, body):
        path = self.bin / "service-control"

        path.write_text("#!/bin/bash\n" + body)
        path.chmod(0o755)

    def run_upgrade(self):
        return subprocess.run(
            ["/bin/bash", str(self.script)],
            env=self.env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=30,
        )

    def test_legacy_upgrade(self):
        result = self.run_upgrade()

        self.assertEqual(
            result.returncode,
            0,
            result.stderr,
        )

        self.assertEqual(
            self.log.read_text().splitlines(),
            ["stop", "status"],
        )

        archives = list(
            (self.var / "backups").glob("*.tar.gz")
        )

        self.assertEqual(len(archives), 1)

        with tarfile.open(archives[0]) as archive:
            self.assertEqual(
                archive.extractfile(
                    "config/settings.json"
                ).read(),
                self.settings.read_bytes(),
            )

        self.assertEqual(
            archives[0].stat().st_mode & 0o777,
            0o600,
        )

    def test_legacy_stop_under_real_lock(self):
        self.controller(
            '''
python3 - "$TRIM_PKGVAR/lifecycle.lock" <<'PROBE'
import fcntl
import sys

with open(sys.argv[1], "rb") as lock:
    try:
        fcntl.flock(
            lock,
            fcntl.LOCK_EX | fcntl.LOCK_NB,
        )
    except BlockingIOError:
        sys.exit(0)

    sys.exit(1)
PROBE
rc=$?
[ "$rc" -eq 0 ] || exit 1
[ "$1" = status ] && exit 3
exit 0
'''
        )

        result = self.run_upgrade()

        self.assertEqual(
            result.returncode,
            0,
            result.stderr,
        )

    def test_lock_released_after_success(self):
        result = self.run_upgrade()
        self.assertEqual(result.returncode, 0)

        with (self.var / "lifecycle.lock").open("rb") as fd:
            fcntl.flock(
                fd,
                fcntl.LOCK_EX | fcntl.LOCK_NB,
            )

    def test_stop_failure_blocks_upgrade(self):
        self.controller("exit 7\n")

        result = self.run_upgrade()

        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(
            list((self.var / "backups").glob("*.tar.gz")),
            [],
        )

    def test_running_core_blocks_upgrade(self):
        self.controller("exit 0\n")

        result = self.run_upgrade()

        self.assertNotEqual(result.returncode, 0)
        self.assertIn(
            "Unable to confirm stopped Core",
            result.stderr,
        )

    def test_unknown_status_blocks_upgrade(self):
        self.controller(
            '''
[ "$1" = stop ] && exit 0
exit 2
'''
        )

        self.assertNotEqual(
            self.run_upgrade().returncode,
            0,
        )

    def test_pending_transaction_blocks_upgrade(self):
        (self.var / ".config-transaction-test").mkdir()

        result = self.run_upgrade()

        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.log.exists())

    def test_partial_new_runtime_rejected(self):
        (self.bin / "mutation-process.py").touch()

        result = self.run_upgrade()

        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.log.exists())

    def test_native_dispatch(self):
        coordinator = self.bin / "lifecycle-control.py"

        coordinator.write_text(
            "import sys\n"
            "assert sys.argv[1:] == ['upgrade-prepare']\n"
            "print('NATIVE-OK')\n"
        )

        result = self.run_upgrade()

        self.assertEqual(result.returncode, 0)
        self.assertIn("NATIVE-OK", result.stdout)
        self.assertFalse(self.log.exists())

    def test_native_failure_does_not_fallback(self):
        coordinator = self.bin / "lifecycle-control.py"

        coordinator.write_text(
            "raise SystemExit(7)\n"
        )

        result = self.run_upgrade()

        self.assertEqual(result.returncode, 7)
        self.assertFalse(self.log.exists())

    def test_unsafe_root_rejected(self):
        self.var.chmod(0o777)

        try:
            result = self.run_upgrade()

            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(self.log.exists())
        finally:
            self.var.chmod(0o700)

    def test_symlink_lock_rejected(self):
        target = self.root / "outside"
        target.touch()

        (self.var / "lifecycle.lock").symlink_to(target)

        result = self.run_upgrade()

        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.log.exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
