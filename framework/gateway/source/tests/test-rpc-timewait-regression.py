#!/usr/bin/env python3

import ast
import errno
import socket
import subprocess
import time
import unittest

from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[3]

BIN = ROOT / "package/transmission-ee/app/bin"

MANAGER = BIN / "manage-config.py"

WRITER = BIN / "core-frozen-writer.py"

def load_production_probe(path):

    """Load the complete production function without
    executing unrelated fnOS module initialization.
    """

    source = path.read_text()

    tree = ast.parse(source)

    matches = [
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef)
        and node.name == "port_available"
    ]

    assert len(matches) == 1, path

    function = matches[0]

    # Preserve the entire production function.
    # No replacement of its implementation.

    module = ast.Module(
        body=[function],
        type_ignores=[],
    )

    ast.fix_missing_locations(module)

    namespace = {
        "socket": socket,
        "__name__": "production_port_probe",
        "__file__": str(path),
    }

    exec(
        compile(
            module,
            str(path),
            "exec",
        ),
        namespace,
    )

    return namespace["port_available"]


PROBES = {
    "manage-config": load_production_probe(MANAGER),
    "core-frozen-writer": load_production_probe(WRITER),
}


def function_ast(path):

    tree = ast.parse(path.read_text())

    matches = [
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef)
        and node.name == "port_available"
    ]

    assert len(matches) == 1

    return ast.dump(
        matches[0],
        include_attributes=False,
    )


def has_timewait(port):

    result = subprocess.run(
        [
            "/usr/bin/ss",
            "-Htan",
            "state",
            "time-wait",
        ],
        capture_output=True,
        text=True,
        check=True,
        timeout=5,
    )

    for line in result.stdout.splitlines():

        fields = line.split()

        # ss state filtering may omit the state column.
        # Local and peer endpoints are the final fields.

        if len(fields) >= 4:

            local = fields[-2]

            if local.endswith(":" + str(port)):

                return True

    return False


def wait_timewait(port):

    deadline = time.monotonic() + 3

    while time.monotonic() < deadline:

        if has_timewait(port):

            return True

        time.sleep(0.02)

    return False


class RpcTimewaitTests(unittest.TestCase):

    def listener(self, address="127.0.0.1"):

        sock = socket.socket(
            socket.AF_INET,
            socket.SOCK_STREAM,
        )

        self.addCleanup(sock.close)

        sock.setsockopt(
            socket.SOL_SOCKET,
            socket.SO_REUSEADDR,
            1,
        )

        sock.bind((address, 0))

        sock.listen(1)

        return sock

    def check_probes(self, port, expected, udp=False):

        for name, probe in PROBES.items():

            with self.subTest(
                implementation=name,
                udp=udp,
            ):

                self.assertIs(
                    probe(port, udp=udp),
                    expected,
                )

    def test_production_implementations_identical(self):

        self.assertEqual(
            function_ast(MANAGER),
            function_ast(WRITER),
        )

    def test_unused_tcp_port_accepted(self):

        server = self.listener()

        port = server.getsockname()[1]

        server.close()

        self.check_probes(port, True)

    def test_active_loopback_listener_rejected(self):

        server = self.listener()

        port = server.getsockname()[1]

        self.check_probes(port, False)

    def test_active_wildcard_listener_rejected(self):

        server = self.listener("0.0.0.0")

        port = server.getsockname()[1]

        self.check_probes(port, False)

    def test_real_server_side_timewait_reusable(self):

        server = self.listener()

        port = server.getsockname()[1]

        with socket.socket(
            socket.AF_INET,
            socket.SOCK_STREAM,
        ) as client:

            client.settimeout(3)

            client.connect(("127.0.0.1", port))

            accepted, _ = server.accept()

            with accepted:

                accepted.settimeout(3)

                # The server actively closes first.

                accepted.shutdown(socket.SHUT_WR)

                self.assertEqual(
                    client.recv(1),
                    b"",
                )

                client.shutdown(socket.SHUT_WR)

                self.assertEqual(
                    accepted.recv(1),
                    b"",
                )

        server.close()

        self.assertTrue(
            wait_timewait(port),
            "Expected real server-side TIME_WAIT",
        )

        # Confirm the old implementation would fail.

        with socket.socket(
            socket.AF_INET,
            socket.SOCK_STREAM,
        ) as legacy:

            with self.assertRaises(OSError) as error:

                legacy.bind(("0.0.0.0", port))

            self.assertEqual(
                error.exception.errno,
                errno.EADDRINUSE,
            )

        # Both actual production functions must succeed.

        self.check_probes(port, True)

    def test_repeated_tcp_probes(self):

        server = self.listener()

        port = server.getsockname()[1]

        server.close()

        for _ in range(20):

            self.check_probes(port, True)

    def test_udp_occupied_rejected_when_required(self):

        with socket.socket(
            socket.AF_INET,
            socket.SOCK_DGRAM,
        ) as existing:

            existing.bind(("0.0.0.0", 0))

            port = existing.getsockname()[1]

            self.check_probes(
                port, True, udp=False
            )

            self.check_probes(
                port, False, udp=True
            )

    def test_udp_reuseaddr_listener_still_rejected(self):

        with socket.socket(
            socket.AF_INET,
            socket.SOCK_DGRAM,
        ) as existing:

            existing.setsockopt(
                socket.SOL_SOCKET,
                socket.SO_REUSEADDR,
                1,
            )

            existing.bind(("0.0.0.0", 0))

            port = existing.getsockname()[1]

            self.check_probes(
                port, False, udp=True
            )

    def test_free_tcp_and_udp_port_accepted(self):

        with socket.socket(
            socket.AF_INET,
            socket.SOCK_DGRAM,
        ) as udp:

            udp.bind(("0.0.0.0", 0))

            port = udp.getsockname()[1]

        self.check_probes(
            port, True, udp=True
        )

    def test_tcp_listen_failure_rejected(self):

        from unittest.mock import MagicMock

        for name, probe in PROBES.items():

            with self.subTest(implementation=name):

                instance = MagicMock()

                instance.__enter__.return_value = (
                    instance
                )

                instance.listen.side_effect = OSError(
                    errno.EADDRINUSE,
                    "Address already in use",
                )

                with patch(
                    "socket.socket",
                    return_value=instance,
                ):

                    self.assertIs(
                        probe(19091),
                        False,
                    )

                instance.setsockopt.assert_called_once_with(
                    socket.SOL_SOCKET,
                    socket.SO_REUSEADDR,
                    1,
                )

                instance.listen.assert_called_once_with(1)


if __name__ == "__main__":

    unittest.main(verbosity=2)
