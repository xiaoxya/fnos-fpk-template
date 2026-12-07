#!/usr/bin/env python3

import json
import os
import runpy
import subprocess
import sys
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[3]

BIN = ROOT / "package/transmission-ee/app/bin"

AUTH = runpy.run_path(
    str(BIN / "config-authorized-transaction.py")
)

TX = runpy.run_path(
    str(BIN / "config-transaction.py")
)

Transaction = TX["Transaction"]

TransactionError = TX["TransactionError"]

PersistenceError = TX["JournalPersistenceError"]

LOCK = AUTH["lifecycle_lock"]

PYTHON = str(Path(sys.executable).resolve())

LOCK_ENV = "FNOS_MUTATION_LOCK_FD"


class TransactionLockTests(unittest.TestCase):

    def setUp(self):

        self.temp = tempfile.TemporaryDirectory()

        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name)

        (self.root / "config").mkdir(
            mode=0o700
        )

        self.tx = Transaction(
            self.root,
            BIN,
        )

    def lock_available(self):

        try:

            with LOCK(
                self.root,
                timeout=0,
            ):

                return True

        except AUTH["LifecycleLockTimeout"]:

            return False

    def test_lifecycle_lock_returns_descriptor(self):

        with LOCK(self.root) as fd:

            self.assertIs(type(fd), int)

            self.assertGreaterEqual(fd, 3)

            actual = os.fstat(fd)

            expected = (
                self.root / "lifecycle.lock"
            ).stat()

            self.assertEqual(
                (actual.st_dev, actual.st_ino),
                (expected.st_dev, expected.st_ino),
            )

            self.assertFalse(
                os.get_inheritable(fd)
            )

        self.assertTrue(
            self.lock_available()
        )

    def test_bind_valid_descriptor(self):

        with LOCK(self.root) as fd:

            self.tx.bind_mutation_lock(fd)

            self.assertEqual(
                self.tx.mutation_lock_fd,
                fd,
            )

    def test_transaction_does_not_own_descriptor(self):

        with LOCK(self.root) as fd:

            self.tx.bind_mutation_lock(fd)

            self.tx.run(
                ["/usr/bin/true"]
            )

            os.fstat(fd)

            self.assertFalse(
                self.lock_available()
            )

        self.assertTrue(
            self.lock_available()
        )

    def test_real_mutation_child_inherits_descriptor(self):

        code = """
import os
import json

fd = int(
    os.environ["FNOS_MUTATION_LOCK_FD"]
)

print(json.dumps({
    "fd": fd,
    "target": os.readlink(
        f"/proc/self/fd/{fd}"
    ),
}))
"""

        with LOCK(self.root) as fd:

            self.tx.bind_mutation_lock(fd)

            output = self.tx.run(
                [
                    PYTHON,
                    "-I",
                    "-c",
                    code,
                ],
                capture=True,
            )

            result = json.loads(output)

            self.assertEqual(
                result["fd"], fd
            )

            self.assertEqual(
                result["target"],
                str(
                    self.root / "lifecycle.lock"
                ),
            )

    def test_child_sees_exclusive_lifecycle_lock(self):

        code = """
import subprocess
import sys

result = subprocess.run(
    [
        "/usr/bin/flock",
        "-n",
        sys.argv[1],
        "/usr/bin/true",
    ],
    close_fds=True,
)

print(result.returncode)
"""

        with LOCK(self.root) as fd:

            self.tx.bind_mutation_lock(fd)

            output = self.tx.run(
                [
                    PYTHON,
                    "-I",
                    "-c",
                    code,
                    str(
                        self.root / "lifecycle.lock"
                    ),
                ],
                capture=True,
            )

            self.assertEqual(
                output.strip(), "1"
            )

    def test_unbound_transaction_strips_ambient_lock(self):

        with patch.dict(
            os.environ,
            {LOCK_ENV: "99999"},
        ):

            output = self.tx.run(
                [
                    PYTHON,
                    "-I",
                    "-c",
                    (
                        "import os;"
                        "print(os.environ.get("
                        "'FNOS_MUTATION_LOCK_FD'"
                        "))"
                    ),
                ],
                capture=True,
            )

        self.assertEqual(
            output.strip(),
            "None",
        )

    def test_bound_descriptor_overrides_ambient_value(self):

        with LOCK(self.root) as fd:

            self.tx.bind_mutation_lock(fd)

            with patch.dict(
                os.environ,
                {LOCK_ENV: "99999"},
            ):

                output = self.tx.run(
                    [
                        PYTHON,
                        "-I",
                        "-c",
                        (
                            "import os;"
                            "print(os.environ["
                            "'FNOS_MUTATION_LOCK_FD'"
                            "])"
                        ),
                    ],
                    capture=True,
                )

            self.assertEqual(
                output.strip(),
                str(fd),
            )

    def test_readonly_probe_excludes_lock_environment(self):

        with LOCK(self.root) as fd:

            self.tx.bind_mutation_lock(fd)

            code = """
import os

assert "FNOS_MUTATION_LOCK_FD" not in os.environ
"""

            with patch.dict(
                os.environ,
                {LOCK_ENV: str(fd)},
            ):

                self.assertTrue(
                    self.tx.running([
                        PYTHON,
                        "-I",
                        "-c",
                        code,
                    ])
                )

    def test_readonly_probe_excludes_lock_descriptor(self):

        code = """
import os
import sys

expected = sys.argv[1]

for entry in os.listdir("/proc/self/fd"):

    try:
        target = os.readlink(
            "/proc/self/fd/" + entry
        )

    except OSError:
        continue

    assert target != expected
"""

        with LOCK(self.root) as fd:

            self.tx.bind_mutation_lock(fd)

            self.assertTrue(
                self.tx.running([
                    PYTHON,
                    "-I",
                    "-c",
                    code,
                    str(
                        self.root / "lifecycle.lock"
                    ),
                ])
            )

    def test_separate_descriptor_rejected(self):

        error = self.tx.mutation_module[
            "MutationProcessError"
        ]

        with LOCK(self.root):

            fd = os.open(
                self.root / "lifecycle.lock",
                os.O_RDWR,
            )

            try:

                with self.assertRaises(error):

                    self.tx.bind_mutation_lock(fd)

            finally:

                os.close(fd)

    def test_closed_descriptor_rejected(self):

        with LOCK(self.root) as fd:

            self.tx.bind_mutation_lock(fd)

        with self.assertRaises(
            (
                OSError,
                self.tx.mutation_module[
                    "MutationProcessError"
                ],
            )
        ):

            self.tx.run(
                ["/usr/bin/true"]
            )

    def test_command_failure_contract_preserved(self):

        with LOCK(self.root) as fd:

            self.tx.bind_mutation_lock(fd)

            with self.assertRaisesRegex(
                TransactionError,
                r"exit 17",
            ):

                self.tx.run([
                    PYTHON,
                    "-I",
                    "-c",
                    "raise SystemExit(17)",
                ])

        self.assertTrue(
            self.lock_available()
        )

    def test_bound_timeout_preserves_recovery_contract(self):

        with LOCK(self.root) as fd:

            self.tx.bind_mutation_lock(fd)

            with patch(
                "subprocess.run",
                side_effect=subprocess.TimeoutExpired(
                    "/usr/bin/true",
                    180,
                ),
            ):

                with self.assertRaisesRegex(
                    PersistenceError,
                    "recovery state retained",
                ):

                    self.tx.run(
                        ["/usr/bin/true"]
                    )

    def test_unbound_timeout_legacy_contract_preserved(self):

        with patch(
            "subprocess.run",
            side_effect=subprocess.TimeoutExpired(
                "/usr/bin/true",
                180,
            ),
        ):

            with self.assertRaises(
                subprocess.TimeoutExpired
            ):

                self.tx.run(
                    ["/usr/bin/true"]
                )

    def test_no_global_environment_mutation(self):

        original = dict(os.environ)

        with LOCK(self.root) as fd:

            self.tx.bind_mutation_lock(fd)

            self.tx.run(
                ["/usr/bin/true"]
            )

        self.assertEqual(
            dict(os.environ),
            original,
        )

    def test_authorized_apply_binds_before_execution(self):

        from unittest.mock import Mock

        authorization = Mock()

        authorization.authorize.return_value = {
            "transaction": "gateway-only",
        }

        coordinator = AUTH[
            "AuthorizedTransaction"
        ].__new__(
            AUTH["AuthorizedTransaction"]
        )

        coordinator.root = self.root
        coordinator.lock_timeout = 0
        coordinator.authorization = authorization

        events = []

        def bind(descriptor):

            self.assertFalse(
                self.lock_available()
            )

            self.tx.bind_mutation_lock(
                descriptor
            )

            events.append("bind")

        def apply_frozen(plan):

            self.assertFalse(
                self.lock_available()
            )

            output = self.tx.run(
                [
                    PYTHON,
                    "-I",
                    "-c",
                    (
                        "import os;"
                        "print(os.environ["
                        "'FNOS_MUTATION_LOCK_FD'"
                        "])"
                    ),
                ],
                capture=True,
            )

            self.assertEqual(
                int(output.strip()),
                self.tx.mutation_lock_fd,
            )

            events.append("apply")

        transaction = Mock()

        transaction.bind_mutation_lock.side_effect = (
            bind
        )

        transaction.apply_frozen.side_effect = (
            apply_frozen
        )

        coordinator.create_transaction = Mock(
            return_value=transaction
        )

        result = coordinator.apply(
            {},
            token="test-token",
        )

        self.assertEqual(
            events,
            ["bind", "apply"],
        )

        self.assertEqual(
            result["status"],
            "committed",
        )

        self.assertTrue(
            self.lock_available()
        )

    def test_authorized_noop_does_not_create_transaction(self):

        from unittest.mock import Mock

        cls = AUTH["AuthorizedTransaction"]

        coordinator = cls.__new__(cls)

        coordinator.root = self.root
        coordinator.lock_timeout = 0
        coordinator.authorization = Mock()

        coordinator.authorization.authorize.return_value = {
            "transaction": "noop",
        }

        coordinator.create_transaction = Mock()

        result = coordinator.apply({})

        self.assertEqual(
            result["status"],
            "unchanged",
        )

        coordinator.create_transaction.assert_not_called()

        self.assertTrue(
            self.lock_available()
        )


if __name__ == "__main__":

    unittest.main(verbosity=2)
