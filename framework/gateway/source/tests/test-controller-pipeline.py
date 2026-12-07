#!/usr/bin/env python3

import os
import runpy
import subprocess
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[3]

BIN = ROOT / "package/transmission-ee/app/bin"

SOURCE = BIN / "service-pipeline.py"

P = runpy.run_path(str(SOURCE))

M = P["MUTATION"]

ERROR = P["PipelineError"]


class ControllerPipelineTests(unittest.TestCase):

    def setUp(self):

        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name)

        self.core = (
            BIN / "service-control"
        ).read_text()

        self.gateway = (
            BIN / "gateway-control"
        ).read_text()

        self.environment = {
            "TRIM_PKGVAR": str(self.root),
            "TRIM_APPDEST": str(BIN.parent),
        }

    def test_core_shell_syntax(self):

        subprocess.run(
            [
                "/bin/bash",
                "-n",
                str(BIN / "service-control"),
            ],
            check=True,
        )

    def test_gateway_shell_syntax(self):

        subprocess.run(
            [
                "/bin/bash",
                "-n",
                str(BIN / "gateway-control"),
            ],
            check=True,
        )

    def test_core_controlled_launch_present(self):

        self.assertIn(
            '"$APP/bin/service-pipeline.py" core',
            self.core,
        )

    def test_gateway_controlled_launch_present(self):

        self.assertIn(
            '"$APP/bin/service-pipeline.py" gateway',
            self.gateway,
        )

    def test_core_legacy_launch_removed(self):

        self.assertNotIn(
            'nohup "$DAEMON"',
            self.core,
        )

        self.assertNotIn(
            "mkfifo ",
            self.core,
        )

        self.assertIn(
            'service-pipeline.py" core',
            self.core,
        )

        self.assertIn(
            "Missing lifecycle lock",
            self.core,
        )

        self.assertIn(
            'rm -f "$PIDFILE" "$FIFO"',
            self.core,
        )

    def test_gateway_legacy_launch_removed(self):

        self.assertNotIn(
            'nohup "$BIN"',
            self.gateway,
        )

        self.assertIn(
            'service-pipeline.py" gateway',
            self.gateway,
        )

        self.assertIn(
            "Missing lifecycle lock",
            self.gateway,
        )

    def test_core_health_check_preserved(self):

        self.assertIn(
            '[ "$code" = "401" ]',
            self.core,
        )

    def test_gateway_socket_health_preserved(self):

        self.assertIn(
            'socket_healthy',
            self.gateway,
        )

        self.assertIn(
            'chmod 660 "$SOCKET"',
            self.gateway,
        )

    def test_invalid_service_type(self):

        with self.assertRaisesRegex(
            ERROR,
            "Unsupported service type",
        ):

            P["controller_start"](
                "unknown", []
            )

    def test_root_service_launch_rejected(self):

        with patch(
            "os.geteuid",
            return_value=0,
        ):

            with self.assertRaisesRegex(
                ERROR,
                "as root",
            ):

                P["controller_start"](
                    "core", []
                )

    def test_missing_runtime_rejected(self):

        with patch(
            "os.geteuid",
            return_value=950,
        ), patch.dict(
            os.environ,
            {},
            clear=True,
        ):

            with self.assertRaisesRegex(
                ERROR,
                "Missing platform",
            ):

                P["controller_start"](
                    "core", []
                )

    def test_missing_inherited_lock_rejected(self):

        # Mock only the environment owner validation
        # because this test suite may execute as root.

        with patch(
            "os.geteuid",
            return_value=950,
        ), patch.dict(
            os.environ,
            self.environment,
            clear=True,
        ), patch.dict(
            M,
            {
                "validate_root": lambda root: root,
                "inherited_descriptor":
                    lambda root: None,
            },
        ):

            with self.assertRaisesRegex(
                ERROR,
                "Inherited lifecycle lock required",
            ):

                P["controller_start"](
                    "core", []
                )

    def test_core_rejects_unexpected_arguments(self):

        with patch(
            "os.geteuid",
            return_value=950,
        ), patch.dict(
            os.environ,
            self.environment,
            clear=True,
        ), patch.dict(
            M,
            {
                "validate_root": lambda root: root,
                "inherited_descriptor":
                    lambda root: 7,
            },
        ):

            with self.assertRaisesRegex(
                ERROR,
                "Unexpected Core arguments",
            ):

                P["controller_start"](
                    "core", ["--unknown"]
                )

    def test_gateway_requires_arguments(self):

        with patch(
            "os.geteuid",
            return_value=950,
        ), patch.dict(
            os.environ,
            self.environment,
            clear=True,
        ), patch.dict(
            M,
            {
                "validate_root": lambda root: root,
                "inherited_descriptor":
                    lambda root: 7,
            },
        ):

            with self.assertRaisesRegex(
                ERROR,
                "Missing Gateway arguments",
            ):

                P["controller_start"](
                    "gateway", []
                )

    def test_core_invalid_lock_cannot_fallback(self):

        self.assertIn(
            'if [[ -v FNOS_MUTATION_LOCK_FD ]]; then',
            self.core,
        )

        self.assertRegex(
            self.core,
            'fail "Transmission受控启动失败"\\n[ \\t]+return 1',
        )

    def test_gateway_invalid_lock_cannot_fallback(self):

        self.assertIn(
            'if [[ -v FNOS_MUTATION_LOCK_FD ]]; then',
            self.gateway,
        )

        self.assertRegex(
            self.gateway,
            'error "Controlled Gateway launch failed"\\n[ \\t]+return 1',
        )


if __name__ == "__main__":

    unittest.main(verbosity=2)
