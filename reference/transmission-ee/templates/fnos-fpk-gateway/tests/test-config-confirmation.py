#!/usr/bin/env python3

import concurrent.futures
import json
import os
import runpy
import tempfile
import unittest

from pathlib import Path


MODULE = Path(__file__).resolve().parents[1]
ROOT = MODULE.parents[1]

ENGINE = (
    ROOT
    / "package/transmission-ee/app/bin"
    / "config-confirmation.py"
)

module = runpy.run_path(str(ENGINE))

Store = module["ConfirmationStore"]
Error = module["ConfirmationError"]
request_digest = module["request_digest"]
configuration_digest = module["configuration_digest"]


class ConfirmationTests(unittest.TestCase):

    def setUp(self):

        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name)

        config = self.root / "config"
        config.mkdir(mode=0o700)

        self.settings = config / "settings.json"
        self.gateway = config / "gateway.json"

        self.settings.write_text(
            '{"rpc-port":19091}'
        )

        self.gateway.write_text(
            '{"logging":{"debug":false}}'
        )

        self.time = 1000.0

        self.store = Store(
            self.root,
            clock=lambda: self.time,
        )

        self.request = request_digest({
            "wizard_gateway_debug": "enabled"
        })

        self.state = configuration_digest(
            self.root
        )

    def issue(self):

        return self.store.issue(
            self.request,
            self.state,
        )

    def consume(self, token):

        return self.store.consume(
            token,
            self.request,
            self.state,
        )

    def test_issue_and_consume(self):

        token = self.issue()

        self.assertEqual(len(token), 43)

        self.assertTrue(
            self.consume(token)
        )

    def test_single_use(self):

        token = self.issue()

        self.consume(token)

        with self.assertRaises(Error):
            self.consume(token)

    def test_expired_token(self):

        token = self.issue()

        self.time += 600

        with self.assertRaises(Error):
            self.consume(token)

        self.assertFalse(
            self.store.record.exists()
        )

    def test_valid_before_expiration(self):

        token = self.issue()

        self.time += 599

        self.assertTrue(
            self.consume(token)
        )

    def test_backward_clock_rejected(self):

        token = self.issue()

        self.time -= 1

        with self.assertRaises(Error):
            self.consume(token)

    def test_wrong_token(self):

        token = self.issue()

        wrong = "A" * 43

        if wrong == token:
            wrong = "B" * 43

        with self.assertRaises(Error):
            self.consume(wrong)

        self.assertTrue(
            self.consume(token)
        )

    def test_new_token_invalidates_previous(self):

        first = self.issue()
        second = self.issue()

        self.assertNotEqual(first, second)

        with self.assertRaises(Error):
            self.consume(first)

        self.assertTrue(
            self.consume(second)
        )

    def test_modified_request_rejected(self):

        token = self.issue()

        changed = request_digest({
            "wizard_gateway_debug": "disabled"
        })

        with self.assertRaises(Error):

            self.store.consume(
                token,
                changed,
                self.state,
            )

        self.assertFalse(
            self.store.record.exists()
        )

    def test_modified_configuration_rejected(self):

        token = self.issue()

        self.settings.write_text(
            '{"rpc-port":29091}'
        )

        changed = configuration_digest(
            self.root
        )

        with self.assertRaises(Error):

            self.store.consume(
                token,
                self.request,
                changed,
            )

        self.assertFalse(
            self.store.record.exists()
        )

    def test_gateway_state_change_rejected(self):

        token = self.issue()

        self.gateway.write_text(
            '{"logging":{"debug":true}}'
        )

        changed = configuration_digest(
            self.root
        )

        with self.assertRaises(Error):

            self.store.consume(
                token,
                self.request,
                changed,
            )

    def test_request_digest_deterministic(self):

        first = request_digest({
            "port": "19091",
            "debug": "enabled",
        })

        second = request_digest({
            "debug": "enabled",
            "port": "19091",
        })

        self.assertEqual(first, second)

    def test_credentials_rejected(self):

        with self.assertRaises(Error):

            request_digest({
                "wizard_rpc_password":
                    "test-sensitive-password"
            })

    def test_token_not_stored_in_plaintext(self):

        token = self.issue()

        content = self.store.record.read_text()

        self.assertNotIn(
            token,
            content,
        )

        record = json.loads(content)

        self.assertEqual(
            len(record["token_digest"]),
            64,
        )

    def test_private_permissions(self):

        self.issue()

        self.assertEqual(
            self.store.directory.stat().st_mode & 0o777,
            0o700,
        )

        for path in (
            self.store.record,
            self.store.lockfile,
        ):

            self.assertEqual(
                path.stat().st_mode & 0o777,
                0o600,
            )

    def test_unsafe_directory_rejected(self):

        self.store.directory.mkdir(mode=0o755)
        self.store.directory.chmod(0o755)

        with self.assertRaises(Error):
            self.issue()

    def test_symlink_record_rejected(self):

        self.issue()

        self.store.record.unlink()

        target = self.root / "protected"

        target.write_text("unchanged")

        self.store.record.symlink_to(target)

        with self.assertRaises((Error, OSError)):
            self.issue()

        self.assertEqual(
            target.read_text(),
            "unchanged",
        )

    def test_malformed_record_rejected(self):

        token = self.issue()

        self.store.record.write_text(
            '{"version":true}'
        )

        with self.assertRaises(Error):
            self.consume(token)

    def test_missing_settings_rejected(self):

        self.settings.unlink()

        with self.assertRaises(Error):
            configuration_digest(self.root)

    def test_missing_gateway_supported(self):

        self.gateway.unlink()

        digest = configuration_digest(
            self.root
        )

        self.assertEqual(
            len(digest),
            64,
        )

        self.assertNotEqual(
            digest,
            self.state,
        )

    def test_concurrent_single_consumer(self):

        token = self.issue()

        def attempt():

            store = Store(
                self.root,
                clock=lambda: self.time,
            )

            try:

                return store.consume(
                    token,
                    self.request,
                    self.state,
                )

            except Error:

                return False

        with concurrent.futures.ThreadPoolExecutor(
            max_workers=8
        ) as executor:

            results = list(
                executor.map(
                    lambda _: attempt(),
                    range(8),
                )
            )

        self.assertEqual(
            results.count(True),
            1,
        )

        self.assertEqual(
            results.count(False),
            7,
        )


if __name__ == "__main__":

    unittest.main(verbosity=2)
