#!/usr/bin/env python3

import os
import runpy
import sys
import tempfile
import unittest

from pathlib import Path
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[3]

BIN = ROOT / "package/transmission-ee/app/bin"

L = runpy.run_path(
    str(BIN / "lifecycle-control.py")
)

A = runpy.run_path(
    str(BIN / "config-authorized-transaction.py")
)

Lifecycle = L["Lifecycle"]

LOCK = A["lifecycle_lock"]

PYTHON = str(Path(sys.executable).resolve())

LOCK_ENV = "FNOS_MUTATION_LOCK_FD"


class NativeLockTests(unittest.TestCase):

    def setUp(self):

        self.temp = tempfile.TemporaryDirectory()

        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name)

        self.app = BIN.parent

        self.environment = {
            "PATH": "/usr/bin:/bin",
            "TRIM_APPDEST": str(self.app),
            "TRIM_PKGVAR": str(self.root),
        }

        self.lifecycle = Lifecycle(
            self.app,
            self.root,
            self.environment,
            LOCK,
        )

    def available(self):

        try:

            with LOCK(
                self.root,
                timeout=0,
            ):

                return True

        except A["LifecycleLockTimeout"]:

            return False

    def execute_child(
        self,
        code,
        operation="start",
    ):

        def execute(action):

            self.assertFalse(self.available())

            return self.lifecycle.run([
                PYTHON,
                "-I",
                "-c",
                code,
            ])

        self.lifecycle.execute_locked = execute

        return self.lifecycle.execute(operation)

    def test_native_child_inherits_real_fd(self):

        result = self.execute_child("""
import os
from pathlib import Path

fd = int(os.environ["FNOS_MUTATION_LOCK_FD"])

target = os.readlink(f"/proc/self/fd/{fd}")

expected = str(
    Path(os.environ["TRIM_PKGVAR"])
    / "lifecycle.lock"
)

assert target == expected
""")

        self.assertEqual(result, 0)
        self.assertTrue(self.available())

    def test_child_cannot_reacquire_lock(self):

        result = self.execute_child("""
import os
import subprocess

lock = os.path.join(
    os.environ["TRIM_PKGVAR"],
    "lifecycle.lock"
)

result = subprocess.run(
    ["/usr/bin/flock", "-n", lock, "/usr/bin/true"],
    close_fds=True,
)

assert result.returncode == 1
""")

        self.assertEqual(result, 0)
        self.assertTrue(self.available())

    def test_status_remains_lock_independent(self):

        self.lifecycle.lock_factory = Mock(
            side_effect=AssertionError(
                "Status acquired lifecycle lock"
            )
        )

        def status(action):

            self.assertEqual(action, "status")

            return self.lifecycle.run([
                PYTHON,
                "-I",
                "-c",
                """
import os
assert "FNOS_MUTATION_LOCK_FD" not in os.environ
""",
            ])

        self.lifecycle.service = status

        self.assertEqual(
            self.lifecycle.execute("status"),
            0,
        )

        self.lifecycle.lock_factory.assert_not_called()

    def test_status_does_not_inherit_lock_fd(self):

        self.lifecycle.service = lambda action: (
            self.lifecycle.run([
                PYTHON,
                "-I",
                "-c",
                """
import os
from pathlib import Path

lock = str(
    Path(os.environ["TRIM_PKGVAR"])
    / "lifecycle.lock"
)

for fd in os.listdir("/proc/self/fd"):
    try:
        target = os.readlink("/proc/self/fd/" + fd)
    except OSError:
        continue

    assert target != lock
""",
            ])
        )

        with LOCK(self.root):

            self.assertEqual(
                self.lifecycle.execute("status"),
                0,
            )

    def test_clean_environment_strips_ambient_fd(self):

        source = {
            **self.environment,
            LOCK_ENV: "99999",
        }

        result = L["clean_environment"](
            source,
            self.app,
            self.root,
        )

        self.assertNotIn(LOCK_ENV, result)

        self.assertEqual(
            source[LOCK_ENV],
            "99999",
        )

    def test_constructor_strips_ambient_fd(self):

        controller = Lifecycle(
            self.app,
            self.root,
            {
                **self.environment,
                LOCK_ENV: "99999",
            },
            LOCK,
        )

        self.assertNotIn(
            LOCK_ENV,
            controller.environment,
        )

    def test_unbound_child_strips_ambient_fd(self):

        self.lifecycle.environment[
            LOCK_ENV
        ] = "99999"

        result = self.lifecycle.run([
            PYTHON,
            "-I",
            "-c",
            """
import os
assert "FNOS_MUTATION_LOCK_FD" not in os.environ
""",
        ])

        self.assertEqual(result, 0)

    def test_binding_cleared_after_success(self):

        def execute(action):

            self.assertIs(
                type(self.lifecycle.mutation_lock_fd),
                int,
            )

            return 0

        self.lifecycle.execute_locked = execute

        self.lifecycle.execute("start")

        self.assertIsNone(
            self.lifecycle.mutation_lock_fd
        )

        self.assertTrue(self.available())

    def test_binding_cleared_after_failure(self):

        self.lifecycle.execute_locked = Mock(
            side_effect=RuntimeError("Injected failure")
        )

        with self.assertRaises(RuntimeError):

            self.lifecycle.execute("start")

        self.assertIsNone(
            self.lifecycle.mutation_lock_fd
        )

        self.assertTrue(self.available())

    def test_child_exit_status_preserved(self):

        with self.assertRaises(
            L["LifecycleCommandError"]
        ) as result:

            self.execute_child(
                "raise SystemExit(17)"
            )

        self.assertEqual(
            result.exception.exit_code,
            17,
        )

        self.assertIsNone(
            self.lifecycle.mutation_lock_fd
        )

        self.assertTrue(self.available())

    def test_global_environment_unchanged(self):

        original = dict(os.environ)

        self.execute_child("pass")

        self.assertEqual(
            dict(os.environ),
            original,
        )

    def test_closed_descriptor_rejected(self):

        with LOCK(self.root) as descriptor:

            self.lifecycle.mutation_lock_fd = (
                descriptor
            )

        try:

            with self.assertRaises(Exception):

                self.lifecycle.run([
                    "/usr/bin/true",
                ])

        finally:

            self.lifecycle.mutation_lock_fd = None

    def test_native_wizard_environment_preserved(self):

        self.lifecycle.environment[
            "wizard_rpc_port"
        ] = "19091"

        self.assertEqual(
            self.execute_child(
                """
import os
assert os.environ["wizard_rpc_port"] == "19091"
assert "FNOS_MUTATION_LOCK_FD" in os.environ
""",
                operation="configure-legacy",
            ),
            0,
        )

    def test_upgrade_uses_one_continuous_lock(self):

        events = []

        def service(action):

            self.assertFalse(self.available())

            events.append((
                action,
                self.lifecycle.mutation_lock_fd,
            ))

            return 0

        def backup():

            self.assertFalse(self.available())

            events.append((
                "backup",
                self.lifecycle.mutation_lock_fd,
            ))

        self.lifecycle.service = service
        self.lifecycle.backup_config = backup

        self.assertEqual(
            self.lifecycle.execute("upgrade-prepare"),
            0,
        )

        self.assertEqual(
            [item[0] for item in events],
            ["stop", "backup"],
        )

        self.assertIs(type(events[0][1]), int)

        self.assertEqual(
            events[0][1],
            events[1][1],
        )

        self.assertTrue(self.available())

    def test_install_uses_one_continuous_lock(self):

        events = []

        def python(name, *arguments):

            self.assertFalse(self.available())

            events.append((
                name,
                arguments,
                self.lifecycle.mutation_lock_fd,
            ))

            return 0

        self.lifecycle.python = python

        self.assertEqual(
            self.lifecycle.execute("install"),
            0,
        )

        self.assertEqual(
            len(events),
            3,
        )

        self.assertEqual(
            len({item[2] for item in events}),
            1,
        )

        self.assertIs(type(events[0][2]), int)

        self.assertTrue(self.available())

    def test_nested_execution_rejected_before_lock(self):

        original_factory = self.lifecycle.lock_factory

        def execute(action):

            self.lifecycle.lock_factory = Mock(
                side_effect=AssertionError(
                    "Attempted nested lock acquisition"
                )
            )

            try:

                with self.assertRaisesRegex(
                    L["LifecycleError"],
                    "Nested lifecycle",
                ):

                    self.lifecycle.execute("restart")

                self.lifecycle.lock_factory.assert_not_called()

                return 0

            finally:

                self.lifecycle.lock_factory = (
                    original_factory
                )

        self.lifecycle.execute_locked = execute

        self.assertEqual(
            self.lifecycle.execute("start"),
            0,
        )

        self.assertTrue(self.available())


class LegacyEntryTests(unittest.TestCase):

    def setUp(self):

        self.temp = tempfile.TemporaryDirectory()

        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name)

        self.namespace = runpy.run_path(
            str(BIN / "config-transaction.py")
        )

        self.main = self.namespace["main"]

        self.instance = Mock()

        self.instance.mutation_module = {
            "inherited_descriptor": Mock(),
        }

        self.factory = Mock(
            return_value=self.instance
        )

    def invoke(self, descriptor=None):

        environment = {
            "TRIM_PKGVAR": str(self.root),
        }

        if descriptor is not None:

            environment[LOCK_ENV] = str(descriptor)

        with patch.dict(
            os.environ,
            environment,
            clear=True,
        ), patch.dict(
            self.main.__globals__,
            {"Transaction": self.factory},
        ):

            self.main()

    def invoke_independent_legacy_entry(
        self,
        *,
        occupied=False,
        apply_error=False,
    ):

        import os
        import runpy
        import tempfile

        from pathlib import Path
        from unittest.mock import Mock, patch

        repository = Path(
            __file__
        ).resolve().parents[3]

        bin_path = (
            repository
            / "package/transmission-ee/app/bin"
        )

        namespace = runpy.run_path(
            str(
                bin_path
                / "config-transaction.py"
            )
        )

        mutation = runpy.run_path(
            str(
                bin_path
                / "mutation-process.py"
            )
        )

        main = namespace["main"]

        observed = []

        with tempfile.TemporaryDirectory(
            prefix="rc71-legacy-entry-"
        ) as directory:

            root = Path(directory)

            instance = Mock()

            instance.mutation_module = dict(
                mutation
            )

            original_acquire = mutation[
                "acquire_lock"
            ]

            # Use zero timeout only in this isolated
            # test. Production timeout is unchanged.

            instance.mutation_module[
                "acquire_lock"
            ] = lambda path: original_acquire(
                path,
                timeout=0,
            )

            def bind(descriptor):

                self.assertIsInstance(
                    descriptor,
                    int,
                )

                self.assertGreaterEqual(
                    descriptor,
                    3,
                )

                actual = os.fstat(
                    descriptor
                )

                expected = (
                    root / "lifecycle.lock"
                ).stat()

                self.assertEqual(
                    (
                        actual.st_dev,
                        actual.st_ino,
                    ),
                    (
                        expected.st_dev,
                        expected.st_ino,
                    ),
                )

                with self.assertRaises(
                    mutation["MutationLockTimeout"]
                ):

                    with original_acquire(
                        root,
                        timeout=0,
                    ):

                        self.fail(
                            "Legacy bind lost lifecycle lock"
                        )

                observed.append(
                    descriptor
                )

            def apply():

                self.assertEqual(
                    len(observed),
                    1,
                )

                os.fstat(observed[0])

                with self.assertRaises(
                    mutation["MutationLockTimeout"]
                ):

                    with original_acquire(
                        root,
                        timeout=0,
                    ):

                        self.fail(
                            "Legacy apply lost lifecycle lock"
                        )

                if apply_error:

                    raise RuntimeError(
                        "Injected apply failure"
                    )

            instance.bind_mutation_lock.side_effect = bind
            instance.apply.side_effect = apply

            environment = {
                "TRIM_PKGVAR": str(root),
                "TRIM_APPDEST": str(bin_path.parent),
                "PATH": "/usr/bin:/bin",
            }

            with patch.dict(
                os.environ,
                environment,
                clear=True,
            ), patch.dict(
                main.__globals__,
                {
                    "Transaction": Mock(
                        return_value=instance
                    ),
                },
            ):

                if occupied:

                    with original_acquire(
                        root,
                        timeout=0,
                    ):

                        with self.assertRaises(
                            mutation[
                                "MutationLockTimeout"
                            ]
                        ):

                            main()

                        instance.bind_mutation_lock.assert_not_called()
                        instance.apply.assert_not_called()

                elif apply_error:

                    with self.assertRaisesRegex(
                        RuntimeError,
                        "Injected apply failure",
                    ):

                        main()

                else:

                    main()

            if not occupied:

                self.assertEqual(
                    len(observed),
                    1,
                )

                instance.bind_mutation_lock.assert_called_once_with(
                    observed[0]
                )

                instance.apply.assert_called_once_with()

                with self.assertRaises(
                    OSError
                ):

                    os.fstat(observed[0])

            # The independent invocation must not leak
            # its lifecycle lock, even on failure.

            with original_acquire(
                root,
                timeout=0,
            ):

                pass

    def test_legacy_unbound_entry_acquires_lock(self):

        self.invoke_independent_legacy_entry()

    def test_legacy_independent_entry_rejects_busy_lock(self):

        self.invoke_independent_legacy_entry(
            occupied=True
        )

    def test_legacy_independent_apply_failure_releases_lock(self):

        self.invoke_independent_legacy_entry(
            apply_error=True
        )

    def test_legacy_binds_before_apply(self):

        events = []

        self.instance.mutation_module[
            "inherited_descriptor"
        ].return_value = 7

        self.instance.bind_mutation_lock.side_effect = (
            lambda fd: events.append(("bind", fd))
        )

        self.instance.apply.side_effect = (
            lambda: events.append(("apply", None))
        )

        self.invoke(7)

        self.assertEqual(
            events,
            [
                ("bind", 7),
                ("apply", None),
            ],
        )

    def test_invalid_legacy_fd_rejected(self):

        self.instance.mutation_module[
            "inherited_descriptor"
        ].return_value = None

        with self.assertRaises(
            self.namespace["TransactionError"]
        ):

            self.invoke(99999)

        self.instance.apply.assert_not_called()

        self.instance.bind_mutation_lock.assert_not_called()

    def test_legacy_validation_failure_rejected(self):

        self.instance.mutation_module[
            "inherited_descriptor"
        ].side_effect = RuntimeError(
            "Invalid lock descriptor"
        )

        with self.assertRaises(RuntimeError):

            self.invoke(99999)

        self.instance.apply.assert_not_called()


if __name__ == "__main__":

    unittest.main(verbosity=2)
