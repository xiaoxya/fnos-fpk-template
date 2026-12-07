#!/usr/bin/env python3

import copy
import json
import runpy
import subprocess
import sys
import unittest

from pathlib import Path


MODULE = Path(__file__).resolve().parents[1]

GENERATOR = (
    MODULE / "scripts/generate-wizard-v3.py"
)

GEN = runpy.run_path(str(GENERATOR))

ADAPTER = runpy.run_path(
    str(GEN["ADAPTER"])
)

SOURCE = GEN["locate_v2"]()
OUTPUT = GEN["OUTPUT"]

V2 = GEN["V2_PREFIX"]
V3 = GEN["V3_PREFIX"]

ERROR = GEN["GeneratorError"]


class WizardV3TemplateTests(unittest.TestCase):

    def setUp(self):

        self.original = GEN["load_json"](SOURCE)

        self.document = GEN["generate"](
            self.original
        )

        self.container = GEN["gateway_container"](
            self.document, V3
        )

        self.fields = GEN["field_index"](
            self.container, V3
        )

    def defaults(self):

        return {
            V3 + name: field["initValue"]
            for name, (_, field)
            in self.fields.items()
        }

    def items(self, document):

        return {
            item["field"]: item
            for step in document
            for item in step["items"]
        }

    def test_five_native_steps(self):

        self.assertIsInstance(
            self.document, list
        )

        self.assertEqual(
            len(self.document), 5
        )

        for step in self.document:

            self.assertIsInstance(
                step["stepTitle"], str
            )

            self.assertIsInstance(
                step["items"], list
            )

    def test_gateway_field_count(self):

        self.assertEqual(
            len(self.fields), 12
        )

    def test_total_field_count(self):

        self.assertEqual(
            len(self.items(self.document)),
            28,
        )

    def test_gateway_field_contract(self):

        self.assertEqual(
            set(self.fields),
            set(ADAPTER["DEFAULTS"]),
        )

    def test_native_init_value_required(self):

        for _, field in self.fields.values():

            self.assertIn(
                "initValue", field
            )

            self.assertEqual(
                GEN["default_key"](field),
                "initValue",
            )

    def test_all_action_defaults_keep(self):

        for name in ADAPTER["ACTIONS"]:

            field = self.fields[name][1]

            self.assertEqual(
                field["type"], "select"
            )

            self.assertEqual(
                field["initValue"], "keep"
            )

    def test_all_text_defaults_empty(self):

        for name in (
            "host",
            "https_port",
            "http_port",
            "custom_origins",
        ):

            field = self.fields[name][1]

            self.assertEqual(
                field["type"], "text"
            )

            self.assertEqual(
                field["initValue"], ""
            )

    def test_native_field_identifier(self):

        for name, (key, field) in (
            self.fields.items()
        ):

            self.assertEqual(key, "field")

            self.assertEqual(
                field["field"],
                V3 + name,
            )

    def test_native_labels_present(self):

        for _, field in self.fields.values():

            self.assertIsInstance(
                field["label"], str
            )

            self.assertTrue(
                field["label"].strip()
            )

    def test_action_enum_contract(self):

        for name, expected in (
            ADAPTER["ACTIONS"].items()
        ):

            field = self.fields[name][1]

            options = field["options"]

            self.assertEqual(
                {item["value"] for item in options},
                expected,
            )

            for item in options:

                self.assertTrue(
                    item["label"].strip()
                )

    def test_legacy_rules_removed(self):

        for _, field in self.fields.values():

            self.assertNotIn(
                "rules", field
            )

    def test_legacy_conditions_removed(self):

        forbidden = {
            "condition",
            "conditions",
            "dependsOn",
            "visibleWhen",
            "showWhen",
            "required",
            "validation",
            "rules",
        }

        for _, field in self.fields.values():

            self.assertFalse(
                forbidden & set(field)
            )

    def test_only_known_native_attributes(self):

        allowed = {
            "type",
            "field",
            "label",
            "initValue",
            "options",
            "helpText",
            "placeholder",
        }

        for _, field in self.fields.values():

            self.assertTrue(
                set(field).issubset(allowed)
            )

    def test_core_pages_preserved_exactly(self):

        self.assertEqual(
            self.document[:4],
            self.original[:4],
        )

    def test_no_duplicate_identifiers(self):

        names = [
            item["field"]
            for step in self.document
            for item in step["items"]
        ]

        self.assertEqual(
            len(names), len(set(names))
        )

    def test_no_legacy_gateway_fields(self):

        self.assertFalse(any(
            name.startswith(V2)
            for name in self.items(self.document)
        ))

    def test_no_account_fields(self):

        for name in self.items(self.document):

            self.assertNotIn("password", name)
            self.assertNotIn("username", name)

    def test_no_confirmation_field(self):

        self.assertFalse(any(
            "confirmation" in name
            for name in self.items(self.document)
        ))

    def test_default_gateway_request_noop(self):

        self.assertEqual(
            ADAPTER["build_gateway_request"](
                self.defaults()
            ),
            {},
        )

    def test_full_default_submission_noop(self):

        source = {
            name: item["initValue"]
            for name, item
            in self.items(self.document).items()
        }

        result = ADAPTER["build_preview"](source)

        self.assertEqual(
            result["gateway_request"], {}
        )

        self.assertEqual(
            result["operation"], "preview"
        )

        self.assertNotIn(
            "confirmation", result
        )

        auth = runpy.run_path(
            str(
                GEN["ADAPTER"].parent
                / "config-authorization.py"
            )
        )

        normalized = auth["normalize_request"](
            result["request"]
        )

        baseline = auth["normalize_request"]({})

        self.assertEqual(
            normalized, baseline
        )

    def test_historical_values_ignored(self):

        source = self.defaults()

        source.update({
            V3 + "host": "invalid-history",
            V3 + "https_port": "99999",
            V3 + "http_port": "invalid-port",
            V3 + "custom_origins": "http://invalid.test",
        })

        self.assertEqual(
            ADAPTER["build_gateway_request"](
                source
            ),
            {},
        )

    def test_explicit_migration(self):

        source = self.defaults()

        source[V3 + "migration"] = "migrate"

        self.assertEqual(
            ADAPTER["build_preview"](
                source
            )["gateway_request"],
            {"migrate": True},
        )

    def test_inactive_http_port_memory(self):

        source = self.defaults()

        source.update({
            V3 + "http_port_action": "modify",
            V3 + "http_port": "7666",
            V3 + "http_policy": "disable",
        })

        self.assertEqual(
            ADAPTER["build_gateway_request"](
                source
            ),
            {
                "http_port": 7666,
                "allow_http": False,
            },
        )

    def test_invalid_default_rejected(self):

        self.fields["migration"][1][
            "initValue"
        ] = "migrate"

        with self.assertRaises(ERROR):

            GEN["validate"](self.document)

    def test_missing_init_value_rejected(self):

        self.fields["debug"][1].pop(
            "initValue"
        )

        with self.assertRaises(ERROR):

            GEN["validate"](self.document)

    def test_duplicate_field_rejected(self):

        self.container.append(
            copy.deepcopy(
                self.fields["debug"][1]
            )
        )

        with self.assertRaises(ERROR):

            GEN["validate"](self.document)

    def test_invalid_action_rejected(self):

        self.fields["service"][1][
            "options"
        ][0]["value"] = "restart"

        with self.assertRaises(ERROR):

            GEN["validate"](self.document)

    def test_source_not_mutated(self):

        before = copy.deepcopy(self.original)

        GEN["generate"](self.original)

        self.assertEqual(
            self.original, before
        )

    def test_candidate_deterministic(self):

        self.assertEqual(
            OUTPUT.read_text(),
            GEN["serialize"](self.document),
        )

    def test_existing_candidate_not_overwritten(self):

        before = OUTPUT.read_bytes()

        result = subprocess.run(
            [
                sys.executable,
                str(GENERATOR),
                "--write",
            ],
            capture_output=True,
            text=True,
            timeout=15,
        )

        self.assertNotEqual(
            result.returncode, 0
        )

        self.assertEqual(
            OUTPUT.read_bytes(), before
        )

    def test_check_is_read_only(self):

        before = OUTPUT.stat()

        subprocess.run(
            [
                sys.executable,
                str(GENERATOR),
                "--check",
            ],
            capture_output=True,
            text=True,
            timeout=15,
            check=True,
        )

        after = OUTPUT.stat()

        self.assertEqual(
            before.st_ino, after.st_ino
        )

        self.assertEqual(
            before.st_mtime_ns,
            after.st_mtime_ns,
        )


if __name__ == "__main__":

    unittest.main(verbosity=2)
