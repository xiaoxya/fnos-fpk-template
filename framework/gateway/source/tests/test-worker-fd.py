#!/usr/bin/env python3

import json
import subprocess
import sys
import unittest

from pathlib import Path


MODULE = Path(__file__).resolve().parents[1]
ROOT = MODULE.parents[1]

WORKER = (
    ROOT
    / "package/transmission-ee/app/bin/config-worker.py"
)


class WorkerFDTests(unittest.TestCase):

    def execute(self, body):

        source = """
import json
import os
import runpy
import subprocess
import sys

module = runpy.run_path(sys.argv[1])

isolate = module["isolate_stdout"]
emit = module["emit"]
""" + body

        return subprocess.run(
            [
                sys.executable,
                "-I",
                "-c",
                source,
                str(WORKER),
            ],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )

    def test_python_output_isolation(self):

        result = self.execute("""
with isolate():
    print("python diagnostic")

emit({"ok": True})
""")

        self.assertEqual(
            json.loads(result.stdout),
            {"ok": True},
        )

        self.assertIn(
            "python diagnostic",
            result.stderr,
        )

    def test_raw_fd_output_isolation(self):

        result = self.execute("""
with isolate():
    os.write(1, b"raw diagnostic\\\\n")

emit({"ok": True})
""")

        self.assertEqual(
            json.loads(result.stdout),
            {"ok": True},
        )

        self.assertIn(
            "raw diagnostic",
            result.stderr,
        )

    def test_child_process_output_isolation(self):

        result = self.execute("""
with isolate():
    subprocess.run(
        ["/bin/echo", "child diagnostic"],
        check=True,
    )

emit({"ok": True})
""")

        self.assertEqual(
            json.loads(result.stdout),
            {"ok": True},
        )

        self.assertIn(
            "child diagnostic",
            result.stderr,
        )

    def test_stdout_restored_after_exception(self):

        result = self.execute("""
try:
    with isolate():
        print("before exception")
        raise RuntimeError("test")
except RuntimeError:
    pass

emit({"ok": False})
""")

        self.assertEqual(
            json.loads(result.stdout),
            {"ok": False},
        )

        self.assertIn(
            "before exception",
            result.stderr,
        )

    def test_repeated_isolation_does_not_leak_fd(self):

        result = self.execute("""
before = len(os.listdir("/proc/self/fd"))

for index in range(20):
    with isolate():
        pass

after = len(os.listdir("/proc/self/fd"))

emit({"before": before, "after": after})
""")

        data = json.loads(result.stdout)

        self.assertEqual(
            data["before"],
            data["after"],
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
