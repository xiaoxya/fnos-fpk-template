#!/usr/bin/env python3

"""Generate a Transmission EE V2 native configuration wizard."""

import argparse
import copy
import json
import runpy
import sys

from pathlib import Path


MODULE = Path(__file__).resolve().parents[1]
ROOT = MODULE.parents[1]
PKG = ROOT / "package/transmission-ee"

DEFAULT_SOURCE = PKG / "wizard/config"

DEFAULT_OUTPUT = (
    MODULE
    / "templates/transmission-wizard-config-v2.json"
)

ADAPTER = runpy.run_path(
    str(PKG / "app/bin/wizard-input.py")
)

CORE_DEFAULTS = ADAPTER["CORE_DEFAULTS"]
GATEWAY_DEFAULTS = ADAPTER["GATEWAY_DEFAULTS"]
GROUPS = ADAPTER["GROUPS"]
ENUMS = ADAPTER["ENUMS"]

PREFIX = ADAPTER["V2"]

NATIVE_EXCLUDED_FIELDS = {
    PREFIX + "account_action",
    PREFIX + "rpc_username",
    PREFIX + "new_password",
}


def native_supported_fields():

    return (
        ADAPTER["supported_v2_fields"]()
        - NATIVE_EXCLUDED_FIELDS
    )


GROUP_TITLES = {
    "network": "网络配置",
    "account": "账户安全",
    "storage": "存储配置",
    "performance": "性能配置",
    "security": "RPC安全配置",
}


GROUP_LABELS = {
    "network": "网络配置操作",
    "account": "账户配置操作",
    "storage": "存储配置操作",
    "performance": "性能配置操作",
    "security": "安全配置操作",
}


FIELD_ORDER = {
    "network": (
        "rpc_port",
        "peer_port",
    ),

    "account": (
        "rpc_username",
        "new_password",
    ),

    "storage": (
        "download_dir",
        "incomplete_mode",
        "incomplete_dir",
    ),

    "performance": (
        "profile",
        "cache",
        "global_peers",
        "torrent_peers",
        "queue",
        "slots",
    ),

    "security": (
        "security",
    ),
}


class WizardContractError(ValueError):
    pass


def collect_fields(document):

    if not isinstance(document, list):
        raise WizardContractError(
            "Wizard root must be an array"
        )

    fields = {}

    for step in document:

        if not isinstance(step, dict):
            raise WizardContractError(
                "Invalid wizard step"
            )

        items = step.get("items")

        if not isinstance(items, list):
            raise WizardContractError(
                "Invalid wizard items"
            )

        for item in items:

            if not isinstance(item, dict):
                raise WizardContractError(
                    "Invalid wizard item"
                )

            name = item.get("field")

            if not isinstance(name, str):
                raise WizardContractError(
                    "Missing wizard field"
                )

            if name in fields:
                raise WizardContractError(
                    "Duplicate wizard field: " + name
                )

            fields[name] = item

    return fields


def option_values(item):

    options = item.get("options")

    if not isinstance(options, list):
        raise WizardContractError(
            "Missing select options"
        )

    values = []

    for option in options:

        if not isinstance(option, dict):
            raise WizardContractError(
                "Invalid select option"
            )

        value = option.get("value")

        if not isinstance(value, str):
            raise WizardContractError(
                "Invalid option value"
            )

        values.append(value)

    if len(values) != len(set(values)):
        raise WizardContractError(
            "Duplicate option values"
        )

    return set(values)


def validate_legacy(document):

    fields = collect_fields(document)

    expected = (
        set(CORE_DEFAULTS)
        | set(GATEWAY_DEFAULTS)
    )

    actual = set(fields)

    if actual != expected:

        raise WizardContractError(
            "Legacy wizard field contract mismatch"
        )

    for name, item in fields.items():

        kind = item.get("type")

        if name in ENUMS:

            if kind != "select":
                raise WizardContractError(
                    "Expected select: " + name
                )

            if option_values(item) != ENUMS[name]:
                raise WizardContractError(
                    "Enumeration mismatch: " + name
                )

        elif name == "wizard_rpc_password":

            if kind != "password":
                raise WizardContractError(
                    "Password control type mismatch"
                )

        elif kind != "text":

            raise WizardContractError(
                "Unexpected control type: " + name
            )

    return fields


def action_item(group):

    return {
        "type": "select",
        "field": PREFIX + group + "_action",
        "label": GROUP_LABELS[group],
        "initValue": "keep",
        "options": [
            {
                "label": "保持现有配置（默认）",
                "value": "keep",
            },
            {
                "label": "修改此模块配置",
                "value": "modify",
            },
        ],
        "helpText": (
            "保持模式下忽略本模块所有输入。"
            "仅在确实需要修改时选择修改模式。"
        ),
    }


def convert_item(item, target, group=None):

    result = copy.deepcopy(item)

    result["field"] = PREFIX + target

    if result["type"] == "select":
        result["initValue"] = "keep"
    else:
        result["initValue"] = ""

    # All V2 input is optional unless its module
    # explicitly requires a value in backend validation.

    result.pop("rules", None)

    if group is not None:

        existing = result.get("helpText", "")

        note = "仅在本模块选择修改时生效。"

        result["helpText"] = (
            existing + " " + note
        ).strip()

    if target == "new_password":

        result["label"] = "新密码（至少8位）"

        result["helpText"] = (
            "仅在修改账户时生效；"
            "留空保持现有密码。"
            "不要重复提交历史密码。"
        )

    return result


def generate(document):

    fields = validate_legacy(document)

    result = []

    for group, title in GROUP_TITLES.items():

        if group == "account":
            continue

        mapping = GROUPS[group]
        order = FIELD_ORDER[group]

        if set(mapping) != set(order):

            raise WizardContractError(
                "Group ordering mismatch: " + group
            )

        items = [action_item(group)]

        for name in order:

            original = mapping[name]

            items.append(
                convert_item(
                    fields[original],
                    name,
                    group,
                )
            )

        result.append({
            "stepTitle": title,
            "items": items,
        })

    gateway_items = []

    # Preserve the existing Gateway item order.

    for name, item in fields.items():

        if name not in GATEWAY_DEFAULTS:
            continue

        gateway_items.append(
            convert_item(
                item,
                name.removeprefix("wizard_"),
            )
        )

    for item in gateway_items:

        if item["field"] == PREFIX + "gateway_mode":

            item["helpText"] = (
                "仅修改诊断日志时可保持现有配置。"
                "调整地址或HTTP兼容模式时，"
                "请使用自动检测或手动重新配置。"
                "通过飞牛应用中心保存配置后，"
                "平台可能自动重启整个应用。"
            )

    result.append({
        "stepTitle": "移动端网关设置",
        "items": gateway_items,
    })

    validate_generated(result)

    return result


def validate_generated(document):

    fields = collect_fields(document)

    supported = native_supported_fields()

    if set(fields) != supported:

        raise WizardContractError(
            "Generated V2 field contract mismatch"
        )

    if len(document) != 5:

        raise WizardContractError(
            "Unexpected number of wizard steps"
        )

    install_fields = set(
        collect_fields(
            json.loads(
                (PKG / "wizard/install").read_text()
            )
        )
    )

    if set(fields) & install_fields:

        raise WizardContractError(
            "Installation and V2 fields overlap"
        )

    for name, item in fields.items():

        if not name.startswith(PREFIX):

            raise WizardContractError(
                "Legacy field leaked into V2"
            )

        kind = item.get("type")
        default = item.get("initValue")

        if kind == "select":

            if default != "keep":
                raise WizardContractError(
                    "Unsafe select default: " + name
                )

            if default not in option_values(item):
                raise WizardContractError(
                    "Invalid select default: " + name
                )

        elif kind in ("text", "password"):

            if default != "":
                raise WizardContractError(
                    "Nonempty input default: " + name
                )

        else:

            raise WizardContractError(
                "Unsupported control type"
            )

        if any(
            rule.get("required")
            for rule in item.get("rules", [])
        ):

            raise WizardContractError(
                "Unexpected required field"
            )

    for group, mapping in GROUPS.items():

        if group == "account":
            continue

        action = fields[
            PREFIX + group + "_action"
        ]

        if option_values(action) != {
            "keep", "modify"
        }:

            raise WizardContractError(
                "Invalid group action"
            )

        for name, legacy in mapping.items():

            if legacy in ENUMS:

                if option_values(
                    fields[PREFIX + name]
                ) != ENUMS[legacy]:

                    raise WizardContractError(
                        "Core enumeration mismatch"
                    )

    for legacy in GATEWAY_DEFAULTS:

        if legacy in ENUMS:

            name = PREFIX + legacy.removeprefix(
                "wizard_"
            )

            if option_values(
                fields[name]
            ) != ENUMS[legacy]:

                raise WizardContractError(
                    "Gateway enumeration mismatch"
                )

    if set(fields) & NATIVE_EXCLUDED_FIELDS:

        raise WizardContractError(
            "Native wizard contains account fields"
        )

    if any(
        item.get("type") == "password"
        for item in fields.values()
    ):

        raise WizardContractError(
            "Native wizard contains password controls"
        )

    # Feed generated defaults through the actual adapter.

    defaults = {
        name: item["initValue"]
        for name, item in fields.items()
    }

    adapted = ADAPTER[
        "adapt_environment"
    ](defaults)

    expected = {
        **CORE_DEFAULTS,
        **GATEWAY_DEFAULTS,
    }

    if adapted != expected:

        raise WizardContractError(
            "Generated defaults are not a keep operation"
        )

    return fields


def encode(document):

    return (
        json.dumps(
            document,
            ensure_ascii=False,
            indent=4,
        )
        + "\n"
    )


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--source",
        type=Path,
        default=DEFAULT_SOURCE,
    )

    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
    )

    parser.add_argument(
        "--check",
        action="store_true",
    )

    args = parser.parse_args()

    document = json.loads(
        args.source.read_text()
    )

    generated = generate(document)
    content = encode(generated)

    # The generator is not permitted to replace
    # either active native wizard.

    protected = {
        (PKG / "wizard/install").resolve(),
        (PKG / "wizard/config").resolve(),
        args.source.resolve(),
    }

    if args.output.resolve() in protected:

        raise WizardContractError(
            "Refusing to overwrite active wizard"
        )

    if args.output.is_symlink():

        raise WizardContractError(
            "Output must not be a symbolic link"
        )

    if args.check:

        if args.output.read_text() != content:

            raise WizardContractError(
                "Generated wizard is out of date"
            )

        print("[OK] Generated wizard matches source")

        return

    # Exclusive creation prevents accidental overwrite.

    with args.output.open("x", encoding="utf-8") as f:

        f.write(content)

    args.output.chmod(0o644)

    print("[OK] V2 wizard generated")
    print("Steps:", len(generated))
    print("Fields:", len(collect_fields(generated)))
    print("Output:", args.output)


if __name__ == "__main__":

    try:

        main()

    except (
        OSError,
        ValueError,
        KeyError,
    ) as exc:

        print("[FAIL]", str(exc), file=sys.stderr)

        sys.exit(1)
