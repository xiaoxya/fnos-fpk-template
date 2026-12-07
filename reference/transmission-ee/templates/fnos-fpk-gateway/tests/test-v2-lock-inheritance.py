#!/usr/bin/env python3

"""V2 transaction entry lock contract tests.

No actual Transmission services are started.
"""

import ast
import fcntl
import os
import runpy
import subprocess
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[3]
BIN = ROOT / "package/transmission-ee/app/bin"

ADAPTER = BIN / "config-transaction-v2.py"
LAUNCHER = BIN / "config-transaction-v2"

MUTATION = runpy.run_path(
    str(BIN / "mutation-process.py")
)


class V2LockTests(unittest.TestCase):

    def setUp(self):

        self.temp = tempfile.TemporaryDirectory(
            prefix="rc71-v2-lock-"
        )

        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name)

        self.namespace = runpy.run_path(
            str(ADAPTER)
        )

        self.main = self.namespace["main"]
        self.globals = self.main.__globals__

        self.environment = {
            "TRIM_PKGVAR": str(self.root),
            "TRIM_APPDEST": str(BIN.parent),
            "PATH": "/usr/bin:/bin",
        }

    def invoke(
        self,
        exec_handler,
        environment=None,
        prepare=None,
    ):

        environment = (
            self.environment
            if environment is None
            else environment
        )

        if prepare is None:

            prepare = lambda source: dict(source)

        old_umask = os.umask(0o077)

        try:

            with patch.dict(
                os.environ,
                environment,
                clear=True,
            ), patch.dict(
                self.globals,
                {
                    "prepare_environment": prepare,
                    "report_error": lambda message: 1,
                },
            ), patch.object(
                os,
                "execve",
                side_effect=exec_handler,
            ) as execute:

                result = self.main()

                return result, execute.call_count

        finally:

            os.umask(old_umask)

    def assert_lock_available(self):

        with MUTATION["acquire_lock"](
            self.root,
            timeout=0,
        ):

            pass

    def assert_lock_busy(self):

        with self.assertRaises(
            MUTATION["MutationLockTimeout"]
        ):

            with MUTATION["acquire_lock"](
                self.root,
                timeout=0,
            ):

                self.fail(
                    "Mutation lock unexpectedly available"
                )

    def test_launcher_no_external_flock(self):

        text = LAUNCHER.read_text()

        self.assertNotIn(
            "--close",
            text,
        )

        self.assertNotIn(
            "/usr/bin/flock",
            text,
        )

        self.assertIn(
            "/usr/bin/python3 -I",
            text,
        )

    def test_adapter_validates_before_execve(self):

        observed = []

        def execute(path, arguments, env):

            fd = int(
                env["FNOS_MUTATION_LOCK_FD"]
            )

            self.assertEqual(
                MUTATION["inherited_descriptor"](
                    self.root,
                    env,
                ),
                fd,
            )

            self.assertTrue(
                os.get_inheritable(fd)
            )

            self.assert_lock_busy()

            observed.append(fd)

        _, calls = self.invoke(execute)

        self.assertEqual(calls, 1)
        self.assertEqual(len(observed), 1)

        self.assert_lock_available()

    def test_execve_failure_releases_lock(self):

        def execute(*args):

            self.assert_lock_busy()

            raise OSError(
                "Injected execve failure"
            )

        result, calls = self.invoke(execute)

        self.assertEqual(result, 1)
        self.assertEqual(calls, 1)

        self.assert_lock_available()

    def test_environment_validation_failure_releases_lock(self):

        def prepare(source):

            self.assert_lock_busy()

            raise ValueError(
                "Injected validation failure"
            )

        def execute(*args):

            self.fail(
                "Unexpected execve"
            )

        result, calls = self.invoke(
            execute,
            prepare=prepare,
        )

        self.assertEqual(result, 1)
        self.assertEqual(calls, 0)

        self.assert_lock_available()

    def test_ambient_descriptor_rejected(self):

        environment = dict(
            self.environment
        )

        environment[
            "FNOS_MUTATION_LOCK_FD"
        ] = "99999"

        def execute(*args):

            self.fail(
                "Untrusted descriptor accepted"
            )

        result, calls = self.invoke(
            execute,
            environment,
        )

        self.assertEqual(result, 1)
        self.assertEqual(calls, 0)

        self.assert_lock_available()

    def test_valid_ambient_descriptor_also_rejected(self):

        with MUTATION["acquire_lock"](
            self.root,
            timeout=0,
        ) as fd:

            environment = dict(
                self.environment
            )

            environment[
                "FNOS_MUTATION_LOCK_FD"
            ] = str(fd)

            def execute(*args):

                self.fail(
                    "Unexpected nested public entry"
                )

            result, calls = self.invoke(
                execute,
                environment,
            )

            self.assertEqual(result, 1)
            self.assertEqual(calls, 0)

            self.assert_lock_busy()

        self.assert_lock_available()

    def test_execve_receives_sanitized_environment(self):

        environment = dict(
            self.environment
        )

        environment["LD_PRELOAD"] = "invalid"
        environment["LD_LIBRARY_PATH"] = "invalid"

        def execute(path, arguments, env):

            self.assertNotIn(
                "LD_PRELOAD",
                env,
            )

            self.assertNotIn(
                "LD_LIBRARY_PATH",
                env,
            )

            self.assertIn(
                "FNOS_MUTATION_LOCK_FD",
                env,
            )

        _, calls = self.invoke(
            execute,
            environment,
        )

        self.assertEqual(calls, 1)

    def test_real_child_inherits_adapter_descriptor(self):

        def execute(path, arguments, env):

            import sys

            fd = int(
                env["FNOS_MUTATION_LOCK_FD"]
            )

            code = """
import os
import sys

descriptor = int(sys.argv[1])

os.fstat(descriptor)

print("FD_INHERITED", flush=True)
"""

            result = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    "-c",
                    code,
                    str(fd),
                ],
                env=env,
                pass_fds=(fd,),
                close_fds=True,
                capture_output=True,
                timeout=10,
                check=True,
            )

            self.assertEqual(
                result.stdout.strip(),
                b"FD_INHERITED",
            )

            self.assert_lock_busy()

        _, calls = self.invoke(execute)

        self.assertEqual(calls, 1)

        self.assert_lock_available()

    def test_no_automatic_recovery_enabled(self):

        tree = ast.parse(
            ADAPTER.read_text()
        )

        functions = [
            node
            for node in tree.body
            if isinstance(node, ast.FunctionDef)
            and node.name == "main"
        ]

        self.assertEqual(
            len(functions),
            1,
        )

        source = ast.unparse(
            functions[0]
        )

        for forbidden in (
            "recover_with_lock",
            "cleanup_only",
            "recover_active",
            "mutation_processes_quiescent",
        ):

            self.assertNotIn(
                forbidden,
                source,
            )

    def create_real_exec_fixture(self, mode):

        """Use the accepted V2 compatibility fixture.

        The real production launcher and adapter run
        without mocks. Only the final transaction is
        replaced by a harmless isolated probe.
        """

        import sys

        namespace = runpy.run_path(
            str(
                Path(__file__).resolve().with_name(
                    "test-config-transaction-v2.py"
                )
            )
        )

        fixture_class = namespace[
            "TransactionV2Tests"
        ]

        fixture = fixture_class(
            "test_default_submission"
        )

        self.addCleanup(fixture.doCleanups)

        fixture.setUp()

        root = fixture.var.resolve()
        app_bin = fixture.bin.resolve()

        self.assertNotEqual(root, self.root)
        self.assertNotEqual(app_bin, BIN.resolve())

        for name in (
            "config-transaction-v2",
            "config-transaction-v2.py",
            "mutation-process.py",
            "wizard-input.py",
        ):

            self.assertEqual(
                (app_bin / name).read_bytes(),
                (BIN / name).read_bytes(),
            )

        probe_code = """
import json
import os
import runpy
import subprocess
import sys

from pathlib import Path

root = Path(os.environ["TRIM_PKGVAR"]).resolve()

module = runpy.run_path(
    str(Path(__file__).resolve().parent / "mutation-process.py")
)

descriptor = module["inherited_descriptor"](root)

if descriptor is None:
    raise RuntimeError("Inherited lifecycle lock unavailable")

fd_stat = os.fstat(descriptor)
path_stat = (root / "lifecycle.lock").stat()

if (fd_stat.st_dev, fd_stat.st_ino) != (
    path_stat.st_dev,
    path_stat.st_ino,
):
    raise RuntimeError("Lock identity mismatch")

def emit(event):
    print(json.dumps({
        "event": event,
        "pid": os.getpid(),
        "ppid": os.getppid(),
        "fd": descriptor,
        "device": fd_stat.st_dev,
        "inode": fd_stat.st_ino,
    }), flush=True)

if "--child" in sys.argv:

    emit("child-ready")

    sys.stdin.buffer.read()

    os.close(descriptor)

    print(json.dumps({
        "event": "child-exit",
        "pid": os.getpid(),
    }), flush=True)

    raise SystemExit(0)

mode = os.environ["RC71_V2_PROBE_MODE"]

if mode == "descendant":

    child = subprocess.Popen(
        [
            sys.executable,
            "-I",
            "-B",
            str(Path(__file__).resolve()),
            "--child",
        ],
        stdin=sys.stdin,
        stdout=sys.stdout,
        stderr=sys.stderr,
        pass_fds=(descriptor,),
        close_fds=True,
    )

    raise SystemExit(child.wait())

elif mode == "direct":

    emit("transaction-ready")

    sys.stdin.buffer.read()

    raise SystemExit(0)

else:

    raise RuntimeError("Unexpected probe mode")
"""

        compile(
            probe_code,
            "v2-real-exec-probe",
            "exec",
        )

        probe = app_bin / "v2-real-exec-probe.py"

        probe.write_text(probe_code)
        probe.chmod(0o700)

        transaction = app_bin / "config-transaction"

        transaction.write_text(
            "#!/bin/bash\n"
            "set -euo pipefail\n"
            'exec /usr/bin/python3 -I -B '
            '"$TRIM_APPDEST/bin/v2-real-exec-probe.py"\n'
        )

        transaction.chmod(0o755)

        environment = dict(fixture.env)

        environment["RC71_V2_PROBE_MODE"] = mode

        self.assertNotIn(
            "FNOS_MUTATION_LOCK_FD",
            environment,
        )

        return fixture, environment

    def spawn_real_v2(self, mode):

        import signal

        fixture, environment = (
            self.create_real_exec_fixture(mode)
        )

        process = subprocess.Popen(
            [
                "/bin/bash",
                str(
                    fixture.bin
                    / "config-transaction-v2"
                ),
            ],
            cwd=fixture.root,
            env=environment,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            close_fds=True,
            start_new_session=True,
            bufsize=0,
        )

        state = {"complete": False}

        def cleanup():

            if (
                process.stdin is not None
                and not process.stdin.closed
            ):

                process.stdin.close()

            if not state["complete"]:

                try:

                    os.killpg(
                        process.pid,
                        signal.SIGKILL,
                    )

                except ProcessLookupError:

                    pass

            try:

                process.wait(timeout=10)

            finally:

                for stream in (
                    process.stdin,
                    process.stdout,
                    process.stderr,
                ):

                    if (
                        stream is not None
                        and not stream.closed
                    ):

                        stream.close()

        self.addCleanup(cleanup)

        return fixture, process, state

    def read_real_v2_event(
        self,
        process,
        expected,
    ):

        import json
        import select
        import time

        deadline = time.monotonic() + 10

        data = bytearray()

        while not data.endswith(b"\n"):

            remaining = deadline - time.monotonic()

            self.assertGreater(
                remaining,
                0,
                f"Timeout waiting for {expected}",
            )

            ready, _, _ = select.select(
                [process.stdout],
                [],
                [],
                remaining,
            )

            self.assertTrue(
                ready,
                f"No event received: {expected}",
            )

            chunk = os.read(
                process.stdout.fileno(),
                1,
            )

            self.assertTrue(
                chunk,
                f"Unexpected EOF waiting for {expected}",
            )

            data.extend(chunk)

            self.assertLess(
                len(data),
                65536,
            )

        event = json.loads(data)

        self.assertEqual(
            event["event"],
            expected,
        )

        return event

    def assert_real_v2_lock_busy(self, root):

        with self.assertRaises(
            MUTATION["MutationLockTimeout"]
        ):

            with MUTATION["acquire_lock"](
                root,
                timeout=0,
            ):

                self.fail(
                    "Real V2 mutation lost lifecycle lock"
                )

    def wait_real_v2_lock_available(self, root):

        import time

        deadline = time.monotonic() + 10

        while True:

            try:

                with MUTATION["acquire_lock"](
                    root,
                    timeout=0,
                ):

                    return

            except MUTATION["MutationLockTimeout"]:

                if time.monotonic() >= deadline:

                    self.fail(
                        "Real V2 lifecycle lock not released"
                    )

                time.sleep(0.025)

    def assert_real_v2_descriptor(
        self,
        fixture,
        event,
    ):

        lock = fixture.var / "lifecycle.lock"

        actual = lock.stat()

        self.assertIsInstance(
            event["fd"],
            int,
        )

        self.assertGreaterEqual(
            event["fd"],
            3,
        )

        self.assertEqual(
            event["device"],
            actual.st_dev,
        )

        self.assertEqual(
            event["inode"],
            actual.st_ino,
        )

        inherited = Path(
            f"/proc/{event['pid']}/fd/{event['fd']}"
        )

        descriptor = inherited.stat()

        self.assertEqual(
            (
                descriptor.st_dev,
                descriptor.st_ino,
            ),
            (
                actual.st_dev,
                actual.st_ino,
            ),
        )

    def test_real_execve_preserves_pid_and_lock(self):

        fixture, process, state = (
            self.spawn_real_v2("direct")
        )

        event = self.read_real_v2_event(
            process,
            "transaction-ready",
        )

        # The real shell launcher, Python V2 adapter
        # and transaction probe use exec replacement.
        # They must retain the original process ID.

        self.assertEqual(
            event["pid"],
            process.pid,
        )

        self.assertIsNone(
            process.poll()
        )

        self.assert_real_v2_descriptor(
            fixture,
            event,
        )

        self.assert_real_v2_lock_busy(
            fixture.var
        )

        process.stdin.close()

        self.assertEqual(
            process.wait(timeout=10),
            0,
        )

        self.wait_real_v2_lock_available(
            fixture.var
        )

        state["complete"] = True

    def test_real_execve_sigkill_releases_lock(self):

        import signal

        fixture, process, state = (
            self.spawn_real_v2("direct")
        )

        event = self.read_real_v2_event(
            process,
            "transaction-ready",
        )

        self.assertEqual(
            event["pid"],
            process.pid,
        )

        self.assert_real_v2_descriptor(
            fixture,
            event,
        )

        self.assert_real_v2_lock_busy(
            fixture.var
        )

        process.kill()

        self.assertEqual(
            process.wait(timeout=10),
            -signal.SIGKILL,
        )

        self.wait_real_v2_lock_available(
            fixture.var
        )

        state["complete"] = True

    def test_real_execve_descendant_survives_sigkill(self):

        import signal

        fixture, process, state = (
            self.spawn_real_v2("descendant")
        )

        event = self.read_real_v2_event(
            process,
            "child-ready",
        )

        self.assertNotEqual(
            event["pid"],
            process.pid,
        )

        self.assertEqual(
            event["ppid"],
            process.pid,
        )

        self.assert_real_v2_descriptor(
            fixture,
            event,
        )

        self.assert_real_v2_lock_busy(
            fixture.var
        )

        # Kill only the original transaction process.
        # Its mutation descendant must remain alive.

        process.kill()

        self.assertEqual(
            process.wait(timeout=10),
            -signal.SIGKILL,
        )

        self.assert_real_v2_descriptor(
            fixture,
            event,
        )

        self.assert_real_v2_lock_busy(
            fixture.var
        )

        # The surviving descendant exits through EOF,
        # closing the last inherited lock descriptor.

        process.stdin.close()

        final = self.read_real_v2_event(
            process,
            "child-exit",
        )

        self.assertEqual(
            final["pid"],
            event["pid"],
        )

        self.wait_real_v2_lock_available(
            fixture.var
        )

        state["complete"] = True



if __name__ == "__main__":

    unittest.main()
