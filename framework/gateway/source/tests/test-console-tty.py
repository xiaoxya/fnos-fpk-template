#!/usr/bin/env python3

"""Real Linux terminal tests for config-console.

Uses actual controlling PTYs and subprocesses.
Does not invoke a production configuration Worker.
"""

import ast
import errno
import os
import pty
import pwd
import select
import signal
import subprocess
import sys
import tempfile
import time
import unittest

from pathlib import Path


MODULE = Path(__file__).resolve().parents[1]
ROOT = MODULE.parents[1]

SOURCE = (
    ROOT
    / "package/transmission-ee/app/bin"
    / "config-console.py"
)

PROMPT = "其他内容取消: ".encode("utf-8")

TIMEOUT = 10


class RealTTYTests(unittest.TestCase):

    def setUp(self):

        self.temp = tempfile.TemporaryDirectory(
            prefix="rc71-tty-"
        )

        self.addCleanup(self.temp.cleanup)

        self.directory = Path(self.temp.name)

        self.directory.chmod(0o755)

        self.script = (
            self.directory / "console-tty-test.py"
        )

        # Extract the actual production functions
        # without importing unrelated package files.

        tree = ast.parse(
            SOURCE.read_text()
        )

        names = {
            "ConsoleError",
            "require",
            "terminal_confirm",
        }

        nodes = [
            node
            for node in tree.body
            if isinstance(
                node,
                (ast.FunctionDef, ast.ClassDef),
            )
            and node.name in names
        ]

        assert len(nodes) == 3

        code = (
            "import os\n"
            "import sys\n"
            + "\n\n".join(
                ast.unparse(node)
                for node in nodes
            )
            + '''

print("UID=" + str(os.geteuid()), flush=True)

try:

    decision = terminal_confirm()

except (EOFError, KeyboardInterrupt):

    print("RESULT=cancelled", flush=True)

except ConsoleError:

    print("RESULT=no-terminal", flush=True)
    sys.exit(3)

else:

    if decision == "APPLY":

        print("RESULT=confirmed", flush=True)

    else:

        print("RESULT=cancelled", flush=True)
'''
        )

        self.script.write_text(code)

        self.script.chmod(0o644)

    def read_until(self, fd, marker, timeout=TIMEOUT):

        deadline = time.monotonic() + timeout

        result = bytearray()

        while time.monotonic() < deadline:

            remaining = (
                deadline - time.monotonic()
            )

            ready, _, _ = select.select(
                [fd],
                [],
                [],
                max(0, remaining),
            )

            if not ready:

                break

            try:

                data = os.read(fd, 65536)

            except OSError as exc:

                if exc.errno == errno.EIO:

                    break

                raise

            if not data:

                break

            result.extend(data)

            if marker in result:

                return bytes(result)

        raise AssertionError(
            "PTY output marker missing: "
            + repr(marker)
            + "; output="
            + repr(bytes(result))
        )

    def run_pty(
        self,
        answer,
        expected,
        nonroot=False,
        redirected_stdin=False,
    ):

        account = (
            pwd.getpwnam("nobody")
            if nonroot and os.geteuid() == 0
            else None
        )

        child, master = pty.fork()

        if child == 0:

            try:

                if account is not None:

                    os.setgroups([])
                    os.setgid(account.pw_gid)
                    os.setuid(account.pw_uid)

                if redirected_stdin:

                    read_fd, write_fd = os.pipe()

                    os.write(
                        write_fd,
                        b"APPLY\n",
                    )

                    os.close(write_fd)

                    os.dup2(read_fd, 0)

                    os.close(read_fd)

                os.execve(
                    sys.executable,
                    [
                        sys.executable,
                        "-I",
                        str(self.script),
                    ],
                    {
                        "PATH": "/usr/bin:/bin",
                        "LANG": "C.UTF-8",
                        "PYTHONUNBUFFERED": "1",
                    },
                )

            except BaseException:

                os._exit(127)

        status = None

        try:

            prefix = self.read_until(
                master,
                PROMPT,
            )

            # Approval is sent only after the
            # actual terminal prompt appears.

            os.write(master, answer)

            suffix = self.read_until(
                master,
                b"RESULT=" + expected.encode(),
            )

            deadline = (
                time.monotonic() + TIMEOUT
            )

            while time.monotonic() < deadline:

                pid, value = os.waitpid(
                    child,
                    os.WNOHANG,
                )

                if pid == child:

                    status = value
                    break

                time.sleep(0.02)

            self.assertIsNotNone(
                status,
                "Terminal child did not exit",
            )

            self.assertEqual(
                os.waitstatus_to_exitcode(
                    status
                ),
                0,
            )

            output = prefix + suffix

            if account is not None:

                self.assertIn(
                    f"UID={account.pw_uid}".encode(),
                    output,
                )

            return output

        finally:

            if status is None:

                try:

                    os.kill(
                        child,
                        signal.SIGKILL,
                    )

                except ProcessLookupError:

                    pass

                try:

                    os.waitpid(child, 0)

                except ChildProcessError:

                    pass

            os.close(master)

    def test_real_apply_confirmation(self):

        self.run_pty(
            b"APPLY\n",
            "confirmed",
        )

    def test_real_cancel_confirmation(self):

        self.run_pty(
            b"CANCEL\n",
            "cancelled",
        )

    def test_real_empty_confirmation(self):

        self.run_pty(
            b"\n",
            "cancelled",
        )

    def test_real_lowercase_confirmation(self):

        self.run_pty(
            b"apply\n",
            "cancelled",
        )

    def test_real_whitespace_not_accepted(self):

        self.run_pty(
            b" APPLY \n",
            "cancelled",
        )

    def test_real_terminal_eof(self):

        self.run_pty(
            b"\x04",
            "cancelled",
        )

    def test_real_terminal_interrupt(self):

        self.run_pty(
            b"\x03",
            "cancelled",
        )

    def test_redirected_stdin_cannot_approve(self):

        self.run_pty(
            b"CANCEL\n",
            "cancelled",
            redirected_stdin=True,
        )

    def test_redirected_stdin_terminal_can_confirm(self):

        self.run_pty(
            b"APPLY\n",
            "confirmed",
            redirected_stdin=True,
        )

    def test_real_nonroot_confirmation(self):

        output = self.run_pty(
            b"APPLY\n",
            "confirmed",
            nonroot=True,
        )

        self.assertNotIn(
            b"UID=0\r\n",
            output,
        )

    def test_real_nonroot_cancellation(self):

        self.run_pty(
            b"CANCEL\n",
            "cancelled",
            nonroot=True,
        )

    def test_no_controlling_terminal_rejected(self):

        result = subprocess.run(
            [
                sys.executable,
                "-I",
                str(self.script),
            ],
            input=b"APPLY\n",
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
            timeout=TIMEOUT,
            check=False,
        )

        self.assertEqual(
            result.returncode,
            3,
        )

        self.assertIn(
            b"RESULT=no-terminal",
            result.stdout,
        )

        self.assertNotIn(
            b"RESULT=confirmed",
            result.stdout,
        )


if __name__ == "__main__":

    unittest.main(verbosity=2)
