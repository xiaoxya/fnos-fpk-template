#!/usr/bin/env python3

import copy
import json
import runpy
import subprocess
import sys
import tempfile
import unittest

from pathlib import Path


MODULE = Path(__file__).resolve().parents[1]
ROOT = MODULE.parents[1]
PKG = ROOT / "package/transmission-ee"

GEN = MODULE / "scripts/generate-wizard-v2.py"

OUT = (
    MODULE
    / "templates/transmission-wizard-config-v2.json"
)

module = runpy.run_path(str(GEN))

generate = module["generate"]
collect = module["collect_fields"]
validate = module["validate_generated"]
encode = module["encode"]

Error = module["WizardContractError"]

adapter = module["ADAPTER"]
adapt = adapter["adapt_environment"]


class WizardV2Tests(unittest.TestCase):

    def setUp(self):

        self.legacy = json.loads(
            (PKG / "wizard/config").read_text()
        )

        self.install = json.loads(
            (PKG / "wizard/install").read_text()
        )

        self.document = generate(self.legacy)
        self.fields = collect(self.document)

    def defaults(self):

        return {
            name: item["initValue"]
            for name, item in self.fields.items()
        }

    def test_five_steps(self):

        self.assertEqual(
            len(self.document), 5
        )

    def test_twenty_four_fields(self):

        self.assertEqual(
            len(self.fields), 24
        )

    def test_step_field_counts(self):

        self.assertEqual(
            [
                len(step["items"])
                for step in self.document
            ],
            [3, 4, 7, 2, 8],
        )

    def test_adapter_field_contract(self):

        excluded = {
            "wizard_v2_account_action",
            "wizard_v2_rpc_username",
            "wizard_v2_new_password",
        }

        self.assertEqual(
            set(self.fields),
            adapter["supported_v2_fields"]()
            - excluded,
        )

        self.assertEqual(
            set(self.fields),
            module["native_supported_fields"](),
        )

    def test_install_namespace_disjoint(self):

        self.assertFalse(
            set(self.fields)
            & set(collect(self.install))
        )

    def test_all_fields_use_v2_namespace(self):

        self.assertTrue(all(
            name.startswith("wizard_v2_")
            for name in self.fields
        ))

    def test_all_select_defaults_keep(self):

        for item in self.fields.values():

            if item["type"] == "select":

                self.assertEqual(
                    item["initValue"], "keep"
                )

    def test_all_text_defaults_empty(self):

        for item in self.fields.values():

            if item["type"] in ("text", "password"):

                self.assertEqual(
                    item["initValue"], ""
                )

    def test_group_actions(self):

        for group in adapter["GROUPS"]:

            if group == "account":
                continue

            field = (
                "wizard_v2_" + group + "_action"
            )

            item = self.fields[field]

            self.assertEqual(
                item["type"], "select"
            )

            self.assertEqual(
                {
                    option["value"]
                    for option in item["options"]
                },
                {"keep", "modify"},
            )

    def test_password_field_isolated(self):

        forbidden = {
            "wizard_rpc_password",
            "wizard_rpc_username",
            "wizard_v2_account_action",
            "wizard_v2_rpc_username",
            "wizard_v2_new_password",
        }

        self.assertFalse(
            set(self.fields) & forbidden
        )

        self.assertFalse(any(
            item["type"] == "password"
            for item in self.fields.values()
        ))

    def test_optional_configuration_fields(self):

        for item in self.fields.values():

            self.assertFalse(any(
                rule.get("required")
                for rule in item.get("rules", [])
            ))

    def test_gateway_enumerations(self):

        for legacy in adapter["GATEWAY_DEFAULTS"]:

            if legacy not in adapter["ENUMS"]:
                continue

            name = (
                "wizard_v2_"
                + legacy.removeprefix("wizard_")
            )

            self.assertEqual(
                {
                    option["value"]
                    for option in self.fields[
                        name
                    ]["options"]
                },
                adapter["ENUMS"][legacy],
            )

    def test_default_adapter_no_changes(self):

        result = adapt(self.defaults())

        expected = {
            **adapter["CORE_DEFAULTS"],
            **adapter["GATEWAY_DEFAULTS"],
        }

        self.assertEqual(result, expected)

    def test_historical_install_password_ignored(self):

        source = self.defaults()

        source.update({
            "wizard_rpc_password": "historical-password",
            "wizard_rpc_username": "historical-user",
            "wizard_profile": "balanced",
            "wizard_rpc_port": "9091",
            "wizard_peer_port": "51413",
            "wizard_v2_gateway_debug": "disabled",
        })

        result = adapt(source)

        self.assertEqual(
            result["wizard_rpc_password"], ""
        )

        self.assertEqual(
            result["wizard_rpc_username"], ""
        )

        self.assertEqual(
            result["wizard_rpc_port"], ""
        )

        self.assertEqual(
            result["wizard_peer_port"], ""
        )

        self.assertEqual(
            result["wizard_profile"], "keep"
        )

        self.assertEqual(
            result["wizard_gateway_debug"],
            "disabled",
        )

    def test_independent_account_adapter_preserved(self):

        source = self.defaults()

        source["wizard_v2_new_password"] = (
            "test-new-password"
        )

        result = adapt(source)

        self.assertEqual(
            result["wizard_rpc_password"], ""
        )

        source["wizard_v2_account_action"] = (
            "modify"
        )

        result = adapt(source)

        self.assertEqual(
            result["wizard_rpc_password"],
            "test-new-password",
        )

        self.assertNotIn(
            "wizard_v2_new_password",
            self.fields,
        )

    def test_original_document_not_modified(self):

        original = copy.deepcopy(self.legacy)

        generate(self.legacy)

        self.assertEqual(
            original,
            self.legacy,
        )

    def test_duplicate_field_rejected(self):

        document = copy.deepcopy(self.legacy)

        document[0]["items"].append(
            copy.deepcopy(
                document[0]["items"][0]
            )
        )

        with self.assertRaises(Error):

            generate(document)

    def test_missing_field_rejected(self):

        document = copy.deepcopy(self.legacy)

        document[0]["items"].pop()

        with self.assertRaises(Error):

            generate(document)

    def test_invalid_enum_rejected(self):

        document = copy.deepcopy(self.legacy)

        fields = collect(document)

        fields[
            "wizard_gateway_debug"
        ]["options"].append({
            "label": "Invalid",
            "value": "invalid",
        })

        with self.assertRaises(Error):

            generate(document)

    def test_invalid_default_rejected(self):

        document = copy.deepcopy(self.document)

        fields = collect(document)

        fields[
            "wizard_v2_network_action"
        ]["initValue"] = "modify"

        with self.assertRaises(Error):
            validate(document)

    def test_injected_password_control_rejected(self):

        document = copy.deepcopy(self.document)

        document[0]["items"].append({
            "type": "password",
            "field": "wizard_v2_new_password",
            "label": "Injected password",
            "initValue": "",
        })

        with self.assertRaises(Error):
            validate(document)

    def test_injected_account_action_rejected(self):

        document = copy.deepcopy(self.document)

        document[0]["items"].append({
            "type": "select",
            "field": "wizard_v2_account_action",
            "label": "Injected action",
            "initValue": "keep",
            "options": [
                {"label": "Keep", "value": "keep"},
                {"label": "Modify", "value": "modify"},
            ],
        })

        with self.assertRaises(Error):
            validate(document)

    def test_injected_username_rejected(self):

        document = copy.deepcopy(self.document)

        document[0]["items"].append({
            "type": "text",
            "field": "wizard_v2_rpc_username",
            "label": "Injected username",
            "initValue": "",
        })

        with self.assertRaises(Error):
            validate(document)

    def test_native_defaults_preserve_credentials(self):

        result = adapt(self.defaults())

        self.assertEqual(
            result["wizard_rpc_username"], ""
        )

        self.assertEqual(
            result["wizard_rpc_password"], ""
        )

    def test_installation_account_controls_preserved(self):

        fields = collect(self.install)

        self.assertIn(
            "wizard_rpc_username",
            fields,
        )

        self.assertIn(
            "wizard_rpc_password",
            fields,
        )

        self.assertEqual(
            fields["wizard_rpc_password"]["type"],
            "password",
        )

    def test_output_matches_generator(self):

        self.assertEqual(
            OUT.read_text(),
            encode(self.document),
        )

    def test_generation_is_deterministic(self):

        self.assertEqual(
            encode(generate(self.legacy)),
            encode(generate(self.legacy)),
        )

    def test_existing_output_not_overwritten(self):

        with tempfile.TemporaryDirectory() as tmp:

            path = Path(tmp) / "config.json"

            path.write_text("original")

            result = subprocess.run(
                [
                    sys.executable,
                    str(GEN),
                    "--output",
                    str(path),
                ],
                capture_output=True,
                text=True,
                timeout=10,
            )

            self.assertNotEqual(
                result.returncode, 0
            )

            self.assertEqual(
                path.read_text(), "original"
            )

    def test_active_config_protected(self):

        path = PKG / "wizard/config"

        before = path.read_bytes()

        result = subprocess.run(
            [
                sys.executable,
                str(GEN),
                "--output",
                str(path),
            ],
            capture_output=True,
            text=True,
            timeout=10,
        )

        self.assertNotEqual(
            result.returncode, 0
        )

        self.assertEqual(
            path.read_bytes(), before
        )


if __name__ == "__main__":

    unittest.main(verbosity=2)
