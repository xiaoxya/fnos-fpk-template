#!/usr/bin/env python3

import json
import runpy
import tempfile
import unittest

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]

schema = runpy.run_path(
    str(ROOT / "scripts/config-schema.py")
)

integrator = runpy.run_path(
    str(ROOT / "scripts/integrate.py")
)

validate = schema["validate_config"]
canonical = schema["canonical_origin"]
load = schema["load_config"]
mode = schema["runtime_mode"]
build = integrator["build_config"]


class SchemaTests(unittest.TestCase):

    def setUp(self):

        self.generic = build(
            "example-app", "Example App", 8080
        )

        self.transmission = build(
            "transmission-ee",
            "Transmission EE",
            9091,
            "/transmission/web/",
            "transmission",
        )

    def test_generic_valid(self):

        self.assertEqual(
            validate(self.generic),
            self.generic,
        )

    def test_transmission_valid(self):

        self.assertEqual(
            validate(self.transmission),
            self.transmission,
        )

    def test_transmission_socket_compatibility(self):

        self.assertEqual(
            self.transmission["gateway"]["socket"],
            "transmission-gateway.sock",
        )

    def test_invalid_socket(self):

        self.generic["gateway"]["socket"] = (
            "../gateway.sock"
        )

        with self.assertRaises(ValueError):
            validate(self.generic)

    def test_wrong_prefix(self):

        self.generic["gateway"]["prefix"] = "/app/other"

        with self.assertRaises(ValueError):
            validate(self.generic)

    def test_unsupported_version(self):

        self.generic["schema_version"] = 2

        with self.assertRaises(ValueError):
            validate(self.generic)

    def test_boolean_schema_version(self):

        self.generic["schema_version"] = True

        with self.assertRaises(ValueError):
            validate(self.generic)

    def test_unknown_root_property(self):

        self.generic["unexpected"] = True

        with self.assertRaises(ValueError):
            validate(self.generic)

    def test_unknown_nested_property(self):

        self.generic["gateway"]["unknown"] = True

        with self.assertRaises(ValueError):
            validate(self.generic)

    def test_missing_property(self):

        del self.generic["logging"]["debug"]

        with self.assertRaises(ValueError):
            validate(self.generic)

    def test_invalid_boolean(self):

        self.generic["gateway"]["allow_http"] = "false"

        with self.assertRaises(ValueError):
            validate(self.generic)

    def test_non_loopback_upstream(self):

        self.generic["upstream"]["host"] = "192.168.1.1"

        with self.assertRaises(ValueError):
            validate(self.generic)

    def test_invalid_port(self):

        self.generic["upstream"]["port"] = True

        with self.assertRaises(ValueError):
            validate(self.generic)

    def test_generic_cannot_enable(self):

        self.generic["gateway"]["enabled"] = True

        self.generic["gateway"]["public_origins"] = [
            "https://nas.example.test"
        ]

        with self.assertRaises(ValueError):
            validate(self.generic)

    def test_transmission_proxy_mode(self):

        self.transmission["gateway"]["enabled"] = True

        self.transmission["gateway"]["public_origins"] = [
            "https://nas.example.test"
        ]

        self.assertEqual(
            mode(self.transmission), "proxy"
        )

    def test_setup_mode(self):

        self.assertEqual(
            mode(self.generic), "setup"
        )

    def test_enabled_requires_origins(self):

        self.transmission["gateway"]["enabled"] = True

        with self.assertRaises(ValueError):
            validate(self.transmission)

    def test_transmission_auth_required(self):

        self.transmission["authentication"]["mode"] = "none"

        with self.assertRaises(ValueError):
            validate(self.transmission)

    def test_https_canonicalization(self):

        self.assertEqual(
            canonical("https://NAS.example.test:443/"),
            "https://nas.example.test",
        )

    def test_noncanonical_origin_rejected(self):

        self.generic["gateway"]["public_origins"] = [
            "https://NAS.example.test:443"
        ]

        with self.assertRaises(ValueError):
            validate(self.generic)

    def test_private_http_enabled(self):

        self.assertEqual(
            canonical("http://192.168.1.20:5666", True),
            "http://192.168.1.20:5666",
        )

    def test_http_disabled(self):

        with self.assertRaises(ValueError):
            canonical("http://192.168.1.20", False)

    def test_public_http_rejected(self):

        with self.assertRaises(ValueError):
            canonical("http://203.0.113.20", True)

    def test_http_hostname_rejected(self):

        with self.assertRaises(ValueError):
            canonical("http://nas.example.test", True)

    def test_ipv6_https(self):

        self.assertEqual(
            canonical("https://[2001:db8::1]:5667"),
            "https://[2001:db8::1]:5667",
        )

    def test_origin_path_rejected(self):

        with self.assertRaises(ValueError):
            canonical("https://example.test/path")

    def test_origin_credentials_rejected(self):

        with self.assertRaises(ValueError):
            canonical("https://user@example.test")

    def test_duplicate_origin_rejected(self):

        self.generic["gateway"]["public_origins"] = [
            "https://nas.example.test",
            "https://nas.example.test",
        ]

        with self.assertRaises(ValueError):
            validate(self.generic)

    def test_origin_limit(self):

        self.generic["gateway"]["public_origins"] = [
            f"https://nas{i}.example.test"
            for i in range(33)
        ]

        with self.assertRaises(ValueError):
            validate(self.generic)

    def test_session_constants(self):

        for field, value in (
            ("session_lifetime_seconds", 999999),
            ("session_idle_seconds", 0),
            ("max_sessions", 10000),
        ):

            with self.subTest(field=field):

                data = build(
                    "example-app", "Example App", 8080
                )

                data["authentication"][field] = value

                with self.assertRaises(ValueError):
                    validate(data)

    def test_duplicate_json_keys(self):

        with tempfile.TemporaryDirectory() as tmp:

            path = Path(tmp) / "gateway.json"

            path.write_text(
                '{"schema_version":1,"schema_version":2}'
            )

            with self.assertRaises(ValueError):
                load(path)

    def test_invalid_json_constant(self):

        with tempfile.TemporaryDirectory() as tmp:

            path = Path(tmp) / "gateway.json"

            path.write_text('{"value":NaN}')

            with self.assertRaises(ValueError):
                load(path)

    def test_config_size_limit(self):

        with tempfile.TemporaryDirectory() as tmp:

            path = Path(tmp) / "gateway.json"

            path.write_bytes(b" " * (256 * 1024 + 1))

            with self.assertRaises(ValueError):
                load(path)

    def test_load_valid_configuration(self):

        with tempfile.TemporaryDirectory() as tmp:

            path = Path(tmp) / "gateway.json"

            path.write_text(json.dumps(self.generic))

            self.assertEqual(
                validate(load(path)),
                self.generic,
            )


if __name__ == "__main__":

    unittest.main(verbosity=2)
