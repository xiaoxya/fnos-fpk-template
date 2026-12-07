#!/usr/bin/env python3

import errno
import runpy
import socket
import time
import unittest

from pathlib import Path


MODULE = Path(__file__).resolve().parents[1]
ROOT = MODULE.parents[1]

BIN = ROOT / "package/transmission-ee/app/bin"

WRITER = runpy.run_path(
    str(BIN / "core-frozen-writer.py")
)

available = WRITER["port_available"]


class CorePortProbeTests(unittest.TestCase):

    def listener(
        self,
        address="127.0.0.1",
        reuse=False,
    ):

        sock = socket.socket(
            socket.AF_INET,
            socket.SOCK_STREAM,
        )

        self.addCleanup(sock.close)

        sock.settimeout(5)

        if reuse:

            sock.setsockopt(
                socket.SOL_SOCKET,
                socket.SO_REUSEADDR,
                1,
            )

        sock.bind((address, 0))
        sock.listen(1)

        return sock

    def time_wait_exists(self, port):

        wanted = f"{port:04X}"

        for line in Path(
            "/proc/net/tcp"
        ).read_text().splitlines()[1:]:

            fields = line.split()

            if len(fields) < 4:
                continue

            local_port = (
                fields[1].rsplit(":", 1)[-1]
            )

            state = fields[3]

            if (
                local_port.upper() == wanted
                and state == "06"
            ):

                return True

        return False

    def make_time_wait(self):

        server = self.listener(reuse=True)

        port = server.getsockname()[1]

        with socket.socket(
            socket.AF_INET,
            socket.SOCK_STREAM,
        ) as client:

            client.settimeout(5)

            client.connect(
                ("127.0.0.1", port)
            )

            connection, _ = server.accept()

            with connection:

                connection.settimeout(5)

                # Server initiates the orderly TCP close.

                connection.shutdown(socket.SHUT_WR)

                self.assertEqual(
                    client.recv(1),
                    b"",
                )

                client.shutdown(socket.SHUT_WR)

                self.assertEqual(
                    connection.recv(1),
                    b"",
                )

        server.close()

        deadline = time.monotonic() + 2

        while not self.time_wait_exists(port):

            if time.monotonic() >= deadline:

                self.fail(
                    "Unable to establish TIME_WAIT fixture"
                )

            time.sleep(0.01)

        return port

    def test_free_tcp_port(self):

        sock = self.listener()

        port = sock.getsockname()[1]

        sock.close()

        self.assertTrue(available(port))

    def test_time_wait_allows_restart(self):

        port = self.make_time_wait()

        self.assertTrue(
            self.time_wait_exists(port)
        )

        # Demonstrate the original failure.

        with socket.socket(
            socket.AF_INET,
            socket.SOCK_STREAM,
        ) as old_probe:

            with self.assertRaises(OSError) as error:

                old_probe.bind(
                    ("0.0.0.0", port)
                )

            self.assertEqual(
                error.exception.errno,
                errno.EADDRINUSE,
            )

        # The corrected implementation must accept it.

        self.assertTrue(
            available(port)
        )

    def test_time_wait_with_real_listener_conflict(self):

        port = self.make_time_wait()

        with socket.socket(
            socket.AF_INET,
            socket.SOCK_STREAM,
        ) as server:

            server.setsockopt(
                socket.SOL_SOCKET,
                socket.SO_REUSEADDR,
                1,
            )

            server.bind(
                ("127.0.0.1", port)
            )

            server.listen(1)

            self.assertFalse(
                available(port)
            )

    def test_active_loopback_listener_rejected(self):

        server = self.listener(
            address="127.0.0.1",
            reuse=True,
        )

        self.assertFalse(
            available(server.getsockname()[1])
        )

    def test_active_wildcard_listener_rejected(self):

        server = self.listener(
            address="0.0.0.0",
            reuse=True,
        )

        self.assertFalse(
            available(server.getsockname()[1])
        )

    def test_non_reusable_listener_rejected(self):

        server = self.listener(
            reuse=False,
        )

        self.assertFalse(
            available(server.getsockname()[1])
        )

    def test_udp_conflict_rejected(self):

        with socket.socket(
            socket.AF_INET,
            socket.SOCK_DGRAM,
        ) as udp:

            udp.bind(("0.0.0.0", 0))

            port = udp.getsockname()[1]

            self.assertTrue(
                available(port, udp=False)
            )

            self.assertFalse(
                available(port, udp=True)
            )

    def test_reusable_udp_conflict_rejected(self):

        with socket.socket(
            socket.AF_INET,
            socket.SOCK_DGRAM,
        ) as udp:

            udp.setsockopt(
                socket.SOL_SOCKET,
                socket.SO_REUSEADDR,
                1,
            )

            udp.bind(("0.0.0.0", 0))

            port = udp.getsockname()[1]

            self.assertFalse(
                available(port, udp=True)
            )

    def test_free_tcp_and_udp_port(self):

        for _ in range(20):

            with socket.socket(
                socket.AF_INET,
                socket.SOCK_STREAM,
            ) as tcp:

                tcp.bind(("0.0.0.0", 0))

                port = tcp.getsockname()[1]

                try:

                    with socket.socket(
                        socket.AF_INET,
                        socket.SOCK_DGRAM,
                    ) as udp:

                        udp.bind(
                            ("0.0.0.0", port)
                        )

                except OSError:

                    continue

            self.assertTrue(
                available(port, udp=True)
            )

            return

        self.fail(
            "Unable to allocate TCP/UDP test port"
        )

    def test_probe_does_not_leak_descriptors(self):

        sock = self.listener()

        port = sock.getsockname()[1]

        sock.close()

        before = len(
            list(Path("/proc/self/fd").iterdir())
        )

        for _ in range(20):

            self.assertTrue(
                available(port)
            )

        after = len(
            list(Path("/proc/self/fd").iterdir())
        )

        self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main(verbosity=2)
