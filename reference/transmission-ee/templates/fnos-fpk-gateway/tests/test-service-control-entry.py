#!/usr/bin/env python3

"""Service control public entry and inherited lock tests.

Actual lifecycle locks and execve are used.

No production daemon or gateway service is started.
"""

import fcntl
import os
import runpy
import shutil
import subprocess
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[3]

BIN = (
    ROOT
    / "package/transmission-ee/app/bin"
)

ENTRY = BIN / "service-control-entry.py"

MUTATION = runpy.run_path(
    str(BIN / "mutation-process.py")
)

JOURNAL = runpy.run_path(
    str(BIN / "transaction-journal.py")
)


class ServiceControlEntryTests(unittest.TestCase):

    def setUp(self):

        self.temp = tempfile.TemporaryDirectory(
            prefix="rc71-service-entry-"
        )

        self.addCleanup(self.temp.cleanup)

        self.workspace = Path(self.temp.name)

        self.root = self.workspace / "var"
        self.root.mkdir(mode=0o700)

        self.app = self.workspace / "app"
        self.app.mkdir(mode=0o700)

        self.bin = self.app / "bin"
        self.bin.mkdir(mode=0o700)

        # Include all Python runtime dependencies
        # rather than constructing a partial fixture.

        for source in BIN.glob("*.py"):

            if source.is_file():

                shutil.copy2(
                    source,
                    self.bin / source.name,
                )

        self.environment = {
            "TRIM_APPDEST": str(self.app),
            "TRIM_PKGVAR": str(self.root),
            "PATH": "/usr/bin:/bin",
            "LC_ALL": "C",
            "TZ": "UTC",
        }

        self.marker = (
            self.root
            / "operation-executed"
        )

        self.environment[
            "RC71_TEST_MARKER"
        ] = str(self.marker)

        self.create_probe_controllers()

        namespace = runpy.run_path(
            str(
                self.bin
                / "service-control-entry.py"
            )
        )

        self.execute = namespace["execute"]

        self.Error = namespace[
            "ServiceEntryError"
        ]

    def create_probe_controllers(self):

        for name in (
            "service-control",
            "gateway-control",
        ):

            original = (
                BIN / name
            ).read_text()

            start = (
                "# BEGIN UNIFIED SERVICE LOCK"
            )

            end = (
                "# END UNIFIED SERVICE LOCK"
            )

            self.assertEqual(
                original.count(start),
                1,
            )

            self.assertEqual(
                original.count(end),
                1,
            )

            block = (
                original.split(start, 1)[1]
                .split(end, 1)[0]
            )

            # Use the exact production guard block,
            # but replace the service body with a probe.

            controller = (
                '#!/bin/bash\n'
                'set -euo pipefail\n'
                'APP="${TRIM_APPDEST:?}"\n'
                'VAR="${TRIM_PKGVAR:?}"\n'
                + start
                + block
                + end
                + '\n'
                + 'if [[ "$1" == status ]]; then\n'
                + '    exit 3\n'
                + 'fi\n'
                + 'exec /usr/bin/python3 -I '
                + '"$APP/bin/entry-probe.py" "$1"\n'
            )

            target = self.bin / name

            target.write_text(controller)
            target.chmod(0o755)

        probe = r"""
import fcntl
import os
import runpy
import sys

from pathlib import Path

root = Path(
    os.environ["TRIM_PKGVAR"]
)

module = runpy.run_path(
    str(
        Path(__file__).resolve().parent
        / "mutation-process.py"
    )
)

descriptor = module[
    "inherited_descriptor"
](root)

assert descriptor is not None

lock = root / "lifecycle.lock"

fd = os.open(
    lock,
    os.O_RDWR | os.O_CLOEXEC,
)

try:

    try:

        fcntl.flock(
            fd,
            fcntl.LOCK_EX | fcntl.LOCK_NB,
        )

    except BlockingIOError:

        pass

    else:

        raise RuntimeError(
            "Expected lifecycle lock contention"
        )

finally:

    os.close(fd)

marker = Path(
    os.environ["RC71_TEST_MARKER"]
)

marker.write_text(
    sys.argv[1] + "\n"
)

raise SystemExit(17)
"""

        compile(
            probe,
            "entry-probe",
            "exec",
        )

        (
            self.bin / "entry-probe.py"
        ).write_text(probe)

    def invoke(
        self,
        controller,
        operation,
        environment=None,
        pass_fds=(),
    ):

        return subprocess.run(
            [
                "/bin/bash",
                str(
                    self.bin / controller
                ),
                operation,
            ],
            env=(
                self.environment
                if environment is None
                else environment
            ),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            pass_fds=pass_fds,
            close_fds=True,
            timeout=15,
        )

    def assert_lock_available(self):

        with MUTATION["acquire_lock"](
            self.root,
            timeout=0,
        ):

            pass

    def make_record(self, phase):

        directory = (
            self.root
            / ".config-transaction-entry"
        )

        directory.mkdir(mode=0o700)

        journal = JOURNAL["Journal"].create(
            directory,
            "gateway-only",
            True,
            True,
            ["gateway.json"],
        )

        if phase == "prepared":
            return journal

        snapshot = (
            directory / "gateway.json"
        )

        snapshot.write_bytes(
            b'{"debug":false}\n'
        )

        snapshot.chmod(0o600)

        journal.record_snapshot(
            "gateway.json"
        )

        journal.transition("stopping")
        journal.transition("writing")

        if phase == "writing":
            return journal

        journal.transition("starting")
        journal.transition("verifying")
        journal.transition("committed")

        return journal

    def test_public_core_start_acquires_lock(self):

        result = self.invoke(
            "service-control",
            "start",
        )

        self.assertEqual(
            result.returncode,
            17,
            result.stderr,
        )

        self.assertEqual(
            self.marker.read_text(),
            "start\n",
        )

        self.assert_lock_available()

    def test_public_gateway_start_acquires_lock(self):

        result = self.invoke(
            "gateway-control",
            "start",
        )

        self.assertEqual(
            result.returncode,
            17,
            result.stderr,
        )

        self.assertEqual(
            self.marker.read_text(),
            "start\n",
        )

        self.assert_lock_available()

    def test_public_core_start_variant_acquires_lock(self):

        result = self.invoke(
            "service-control",
            "core-start",
        )

        self.assertEqual(
            result.returncode,
            17,
            result.stderr,
        )

        self.assertEqual(
            self.marker.read_text(),
            "core-start\n",
        )

        self.assert_lock_available()

    def test_inherited_lock_is_reused(self):

        with MUTATION["acquire_lock"](
            self.root,
            timeout=0,
        ) as descriptor:

            environment = dict(
                self.environment
            )

            environment[
                "FNOS_MUTATION_LOCK_FD"
            ] = str(descriptor)

            result = self.invoke(
                "service-control",
                "start",
                environment,
                pass_fds=(descriptor,),
            )

            self.assertEqual(
                result.returncode,
                17,
                result.stderr,
            )

            os.fstat(descriptor)

            with self.assertRaises(
                MUTATION["MutationLockTimeout"]
            ):

                with MUTATION["acquire_lock"](
                    self.root,
                    timeout=0,
                ):

                    self.fail(
                        "Caller lock unexpectedly released"
                    )

        self.assert_lock_available()

    def test_invalid_descriptor_rejected(self):

        environment = dict(
            self.environment
        )

        environment[
            "FNOS_MUTATION_LOCK_FD"
        ] = "999999"

        for controller in (
            "service-control",
            "gateway-control",
        ):

            result = self.invoke(
                controller,
                "start",
                environment,
            )

            self.assertEqual(
                result.returncode,
                1,
            )

            self.assertFalse(
                self.marker.exists()
            )

        self.assert_lock_available()

    def test_empty_descriptor_rejected(self):

        environment = dict(
            self.environment
        )

        environment[
            "FNOS_MUTATION_LOCK_FD"
        ] = ""

        result = self.invoke(
            "gateway-control",
            "stop",
            environment,
        )

        self.assertEqual(
            result.returncode,
            1,
        )

        self.assertFalse(
            self.marker.exists()
        )

    def test_status_remains_lock_independent(self):

        with MUTATION["acquire_lock"](
            self.root,
            timeout=0,
        ):

            for controller in (
                "service-control",
                "gateway-control",
            ):

                result = self.invoke(
                    controller,
                    "status",
                )

                self.assertEqual(
                    result.returncode,
                    3,
                )

        self.assertFalse(
            self.marker.exists()
        )

    def test_public_start_rejects_terminal_record(self):

        journal = self.make_record(
            "committed"
        )

        original = (
            journal.directory
            / "journal.json"
        ).read_bytes()

        result = self.invoke(
            "service-control",
            "start",
        )

        self.assertEqual(
            result.returncode,
            1,
        )

        self.assertIn(
            b"Terminal transaction cleanup required",
            result.stderr,
        )

        self.assertFalse(
            self.marker.exists()
        )

        self.assertEqual(
            (
                journal.directory
                / "journal.json"
            ).read_bytes(),
            original,
        )

        self.assert_lock_available()

    def test_public_restart_rejects_nonterminal_record(self):

        self.make_record("writing")

        result = self.invoke(
            "gateway-control",
            "restart",
        )

        self.assertEqual(
            result.returncode,
            1,
        )

        self.assertIn(
            b"Configuration transaction recovery required",
            result.stderr,
        )

        self.assertFalse(
            self.marker.exists()
        )

        self.assert_lock_available()

    def test_public_start_rejects_blocked_record(self):

        directory = (
            self.root
            / ".config-transaction-legacy"
        )

        directory.mkdir(mode=0o700)

        result = self.invoke(
            "service-control",
            "start",
        )

        self.assertEqual(
            result.returncode,
            1,
        )

        self.assertIn(
            b"Transaction recovery requires manual review",
            result.stderr,
        )

        self.assertTrue(
            directory.is_dir()
        )

        self.assertFalse(
            self.marker.exists()
        )

    def test_internal_mutation_can_run_with_active_record(self):

        journal = self.make_record(
            "writing"
        )

        original = (
            journal.directory
            / "journal.json"
        ).read_bytes()

        with MUTATION["acquire_lock"](
            self.root,
            timeout=0,
        ) as descriptor:

            environment = dict(
                self.environment
            )

            environment[
                "FNOS_MUTATION_LOCK_FD"
            ] = str(descriptor)

            result = self.invoke(
                "gateway-control",
                "start",
                environment,
                pass_fds=(descriptor,),
            )

            self.assertEqual(
                result.returncode,
                17,
                result.stderr,
            )

            self.assertEqual(
                self.marker.read_text(),
                "start\n",
            )

        self.assertEqual(
            (
                journal.directory
                / "journal.json"
            ).read_bytes(),
            original,
        )

        self.assert_lock_available()

    def test_public_stop_retains_record(self):

        journal = self.make_record(
            "writing"
        )

        original = (
            journal.directory
            / "journal.json"
        ).read_bytes()

        result = self.invoke(
            "service-control",
            "stop",
        )

        self.assertEqual(
            result.returncode,
            17,
            result.stderr,
        )

        self.assertEqual(
            (
                journal.directory
                / "journal.json"
            ).read_bytes(),
            original,
        )

        self.assert_lock_available()

    def test_exec_failure_releases_owned_lock(self):

        def fail(*args):

            raise OSError(
                "Injected execve failure"
            )

        with patch.object(
            os,
            "execve",
            side_effect=fail,
        ):

            with self.assertRaisesRegex(
                OSError,
                "Injected execve failure",
            ):

                self.execute(
                    "acquire",
                    "service-control",
                    "start",
                    self.environment,
                )

        self.assert_lock_available()

        self.assertFalse(
            self.marker.exists()
        )

    def test_unknown_mutation_rejected(self):

        with self.assertRaises(
            self.Error
        ):

            self.execute(
                "acquire",
                "service-control",
                "invalid-operation",
                self.environment,
            )

        self.assertFalse(
            self.marker.exists()
        )

    def test_actual_controllers_reject_invalid_fd_early(self):

        environment = dict(
            self.environment
        )

        environment[
            "FNOS_MUTATION_LOCK_FD"
        ] = "999999"

        for controller in (
            "service-control",
            "gateway-control",
        ):

            shutil.copy2(
                BIN / controller,
                self.bin / controller,
            )

            for operation in (
                "start",
                "stop",
                "restart",
            ):

                result = self.invoke(
                    controller,
                    operation,
                    environment,
                )

                self.assertEqual(
                    result.returncode,
                    1,
                    result.stderr,
                )

        self.assertFalse(
            self.marker.exists()
        )

        self.assertFalse(
            (self.root / "app.pid").exists()
        )

        self.assertFalse(
            (self.root / "gateway.pid").exists()
        )

    def install_actual_controllers(self):

        for name in (
            "service-control",
            "gateway-control",
        ):

            shutil.copy2(
                BIN / name,
                self.bin / name,
            )

            self.assertEqual(
                (self.bin / name).read_bytes(),
                (BIN / name).read_bytes(),
            )

    def test_core_legacy_launch_removed(self):

        source = (
            BIN / "service-control"
        ).read_text()

        self.assertNotIn(
            "nohup ",
            source,
        )

        self.assertNotIn(
            "mkfifo ",
            source,
        )

        self.assertIn(
            'service-pipeline.py" core',
            source,
        )

        self.assertIn(
            "Missing lifecycle lock",
            source,
        )

        # Preserve cleanup for FIFO files created
        # by older installed application versions.

        self.assertIn(
            'rm -f "$PIDFILE" "$FIFO"',
            source,
        )

    def test_gateway_legacy_launch_removed(self):

        source = (
            BIN / "gateway-control"
        ).read_text()

        self.assertNotIn(
            "nohup ",
            source,
        )

        self.assertIn(
            'service-pipeline.py" gateway',
            source,
        )

        self.assertIn(
            "Missing lifecycle lock",
            source,
        )

    def test_actual_core_dispatches_to_pipeline(self):

        self.install_actual_controllers()

        config = self.root / "config"

        config.mkdir(mode=0o700)

        settings = config / "settings.json"

        settings.write_text(
            '{"rpc-port":19091}\n'
        )

        settings.chmod(0o600)

        web = self.app / "web"

        web.mkdir(mode=0o700)

        (web / "index.html").write_text(
            "<html></html>\n"
        )

        # Harmless executable. It must never be
        # started through a legacy launch branch.

        daemon = (
            self.bin / "transmission-daemon"
        )

        daemon.write_text(
            "#!/bin/bash\n"
            'echo unexpected-daemon > '
            '"$TRIM_PKGVAR/unexpected-daemon"\n'
            "exit 99\n"
        )

        daemon.chmod(0o755)

        pipeline_probe = """
import os
import runpy
import sys

from pathlib import Path

root = Path(os.environ["TRIM_PKGVAR"])

mutation = runpy.run_path(
    str(
        Path(__file__).resolve().parent
        / "mutation-process.py"
    )
)

descriptor = mutation[
    "inherited_descriptor"
](root)

assert descriptor is not None

assert sys.argv[1:] == ["core"]

try:

    with mutation["acquire_lock"](
        root,
        timeout=0,
    ):

        raise AssertionError(
            "Pipeline did not inherit the lock"
        )

except mutation["MutationLockTimeout"]:

    pass

marker = Path(
    os.environ["RC71_TEST_MARKER"]
)

marker.write_text("core-pipeline\\n")

# Stop before starting any real daemon.

raise SystemExit(19)
"""

        compile(
            pipeline_probe,
            "pipeline-probe",
            "exec",
        )

        (
            self.bin
            / "service-pipeline.py"
        ).write_text(pipeline_probe)

        before = settings.read_bytes()

        result = self.invoke(
            "service-control",
            "core-start",
        )

        # The real controller handles the failed
        # pipeline without falling back to nohup.

        self.assertEqual(
            result.returncode,
            1,
            result.stderr,
        )

        self.assertEqual(
            self.marker.read_text(),
            "core-pipeline\n",
        )

        self.assertFalse(
            (
                self.root
                / "unexpected-daemon"
            ).exists()
        )

        self.assertFalse(
            (
                self.root
                / "app.pid"
            ).exists()
        )

        self.assertFalse(
            (
                self.root
                / "daemon-log.fifo"
            ).exists()
        )

        self.assertEqual(
            settings.read_bytes(),
            before,
        )

        self.assert_lock_available()

    def test_actual_nested_stop_reuses_lock(self):

        self.install_actual_controllers()

        # No production PID files, processes or
        # sockets are present in this fixture.

        with MUTATION["acquire_lock"](
            self.root,
            timeout=0,
        ) as descriptor:

            environment = dict(
                self.environment
            )

            environment[
                "FNOS_MUTATION_LOCK_FD"
            ] = str(descriptor)

            result = self.invoke(
                "service-control",
                "stop",
                environment,
                pass_fds=(descriptor,),
            )

            self.assertEqual(
                result.returncode,
                0,
                result.stderr,
            )

            self.assertIn(
                b"Gateway stopped",
                result.stdout,
            )

            os.fstat(descriptor)

            with self.assertRaises(
                MUTATION["MutationLockTimeout"]
            ):

                with MUTATION["acquire_lock"](
                    self.root,
                    timeout=0,
                ):

                    self.fail(
                        "Nested stop released caller lock"
                    )

        self.assert_lock_available()

    def test_actual_public_stop_releases_lock(self):

        self.install_actual_controllers()

        result = self.invoke(
            "service-control",
            "stop",
        )

        self.assertEqual(
            result.returncode,
            0,
            result.stderr,
        )

        self.assertIn(
            b"Gateway stopped",
            result.stdout,
        )

        self.assertFalse(
            (
                self.root / "app.pid"
            ).exists()
        )

        self.assertFalse(
            (
                self.root / "gateway.pid"
            ).exists()
        )

        self.assert_lock_available()



if __name__ == "__main__":

    unittest.main()
