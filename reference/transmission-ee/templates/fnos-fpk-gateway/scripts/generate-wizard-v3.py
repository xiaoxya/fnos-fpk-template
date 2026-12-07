#!/usr/bin/env python3

"""Generate an inactive native Wizard V3 candidate.

Preserve the validated V2 Core pages.
Replace only the Gateway field contract.
Never modify the active package wizard.
"""

import argparse
import copy
import json
import runpy
import sys

from pathlib import Path


MODULE = Path(__file__).resolve().parents[1]
ROOT = MODULE.parents[1]

BIN = ROOT / "package/transmission-ee/app/bin"

V2_PREFIX = "wizard_v2_gateway_"
V3_PREFIX = "wizard_v3_gateway_"

OUTPUT = (
    MODULE
    / "templates/transmission-wizard-config-v3.json"
)

ADAPTER = BIN / "wizard-input-v3.py"


class GeneratorError(ValueError):
    pass


def require(condition, message):

    if not condition:
        raise GeneratorError(message)


def locate_v2():

    matches = [
        path
        for path in MODULE.rglob(
            "transmission-wizard-config-v2.json"
        )
        if path.is_file()
        and not path.is_symlink()
    ]

    require(
        len(matches) == 1,
        "Unable to uniquely locate V2 wizard template",
    )

    return matches[0]


def load_json(path):

    def unique_pairs(pairs):

        result = {}

        for key, value in pairs:

            require(
                key not in result,
                "Duplicate JSON property",
            )

            result[key] = value

        return result

    def reject_constant(value):

        raise GeneratorError(
            "Invalid JSON constant"
        )

    return json.loads(
        Path(path).read_text(),
        object_pairs_hook=unique_pairs,
        parse_constant=reject_constant,
    )


def walk(value):

    yield value

    if isinstance(value, dict):

        for child in value.values():
            yield from walk(child)

    elif isinstance(value, list):

        for child in value:
            yield from walk(child)


def field_key(node, prefix):

    if not isinstance(node, dict):
        return None

    candidates = [
        key
        for key, value in node.items()
        if isinstance(value, str)
        and value.startswith(prefix)
    ]

    if not candidates:
        return None

    require(
        len(candidates) == 1,
        "Ambiguous field identifier",
    )

    return candidates[0]


def gateway_container(document, prefix):

    candidates = []

    for node in walk(document):

        if not isinstance(node, list):
            continue

        fields = [
            child
            for child in node
            if field_key(child, prefix)
        ]

        if fields:

            candidates.append(node)

    require(
        len(candidates) == 1,
        "Unable to identify unique Gateway field list",
    )

    return candidates[0]


def field_index(fields, prefix):

    result = {}

    for field in fields:

        key = field_key(field, prefix)

        if key is None:
            continue

        name = field[key][len(prefix):]

        require(
            name not in result,
            "Duplicate Gateway field identifier",
        )

        result[name] = (key, field)

    return result


def option_key(field):

    require(
        field.get("type") == "select",
        "Expected native select control",
    )

    options = field.get("options")

    require(
        type(options) is list
        and bool(options),
        "Missing native select options",
    )

    for item in options:

        require(
            type(item) is dict
            and type(item.get("label")) is str
            and type(item.get("value")) is str,
            "Invalid native select option",
        )

    return "options"


def label_key(node):

    require(
        type(node.get("label")) is str,
        "Missing native label",
    )

    return "label"


def default_key(field):

    require(
        type(field.get("initValue")) is str,
        "Missing native initValue",
    )

    return "initValue"


def sanitize(field):

    # Use the verified native control schema only.
    # Do not inherit legacy required rules, conditions
    # or installation-time field dependencies.

    require(
        field.get("type") in ("select", "text"),
        "Unsupported native control type",
    )

    allowed = {
        "type",
        "field",
        "label",
        "initValue",
        "options",
        "helpText",
        "placeholder",
    }

    result = {
        key: copy.deepcopy(value)
        for key, value in field.items()
        if key in allowed
    }

    if result["type"] == "text":

        result.pop("options", None)

    return result


def set_help(field, description):

    if description:

        field["helpText"] = description

    else:

        field.pop("helpText", None)

    return field


def make_select(
    prototype,
    name,
    title,
    options,
    description="",
):

    identifier, original = prototype

    field = sanitize(original)

    field[identifier] = V3_PREFIX + name

    field[label_key(field)] = title

    field[default_key(field)] = "keep"

    key = option_key(field)

    example = field[key][0]

    label = label_key(example)

    field[key] = [
        {
            "value": value,
            label: text,
        }
        for value, text in options
    ]

    return set_help(field, description)


def make_text(
    prototype,
    name,
    title,
    placeholder="",
    description="",
):

    identifier, original = prototype

    field = sanitize(original)

    field[identifier] = V3_PREFIX + name

    field[label_key(field)] = title

    field[default_key(field)] = ""

    if "placeholder" in field:

        field["placeholder"] = placeholder

    return set_help(field, description)


def generate(document):

    original = copy.deepcopy(document)

    result = copy.deepcopy(document)

    container = gateway_container(
        result,
        V2_PREFIX,
    )

    fields = field_index(
        container,
        V2_PREFIX,
    )

    expected = {
        "mode",
        "ip",
        "https_port",
        "http_port",
        "http",
        "domain_mode",
        "origins",
        "debug",
    }

    require(
        set(fields) == expected,
        "Unexpected V2 Gateway field contract",
    )

    select = fields["mode"]

    keep = ("keep", "保持现状")

    enable_disable = [
        keep,
        ("enable", "启用"),
        ("disable", "停用"),
    ]

    change_port = [
        keep,
        ("modify", "修改端口"),
    ]

    generated = [

        make_select(
            select,
            "migration",
            "Gateway 配置版本",
            [
                keep,
                ("migrate", "迁移至 Schema v2"),
            ],
            "仅生成迁移请求，必须经过独立确认。",
        ),

        make_select(
            select,
            "service",
            "Gateway 服务状态",
            enable_disable,
            "独立控制 Gateway，不修改 NAS 地址。",
        ),

        make_select(
            select,
            "address_action",
            "NAS 地址管理",
            [
                keep,
                ("auto", "自动检测 NAS 地址"),
                ("manual", "手动指定 NAS 地址"),
            ],
            "仅在明确选择修改地址时生效。",
        ),

        make_text(
            fields["ip"],
            "host",
            "NAS IP 地址",
            "192.168.100.9",
            "仅在手动指定模式下读取。",
        ),

        make_select(
            select,
            "https_action",
            "HTTPS 端口操作",
            change_port,
        ),

        make_text(
            fields["https_port"],
            "https_port",
            "HTTPS 管理端口",
            "5667",
            "仅选择修改端口时生效。",
        ),

        make_select(
            select,
            "http_port_action",
            "HTTP 端口操作",
            change_port,
        ),

        make_text(
            fields["http_port"],
            "http_port",
            "HTTP 管理端口",
            "5666",
            "关闭 HTTP 后仍保留此端口。",
        ),

        make_select(
            select,
            "http_policy",
            "局域网 HTTP 访问",
            [
                keep,
                ("enable", "允许 HTTP"),
                ("disable", "禁止 HTTP"),
            ],
            "HTTP 仅允许受支持的局域网地址。",
        ),

        make_select(
            select,
            "custom_action",
            "自定义 HTTPS 地址操作",
            [
                keep,
                ("append", "追加地址"),
                ("replace", "替换已分类地址"),
                ("clear", "清空已分类地址"),
            ],
            "不会自动删除历史未分类地址。",
        ),

        make_text(
            fields["origins"],
            "custom_origins",
            "自定义 HTTPS 地址",
            "https://nas.example.com:4443",
            "支持逗号或换行分隔多个地址。",
        ),

        make_select(
            select,
            "debug",
            "Debug 调试日志",
            enable_disable,
        ),
    ]

    # Preserve non-field elements in the Gateway page.

    updated = []

    inserted = False

    for field in container:

        if field_key(field, V2_PREFIX):

            if not inserted:

                updated.extend(generated)
                inserted = True

        else:

            updated.append(field)

    container[:] = updated

    validate(result)

    require(
        document == original,
        "Original template mutated",
    )

    return result


def validate(document):

    adapter = runpy.run_path(str(ADAPTER))

    container = gateway_container(
        document,
        V3_PREFIX,
    )

    fields = field_index(
        container,
        V3_PREFIX,
    )

    require(
        set(fields)
        == set(adapter["DEFAULTS"]),
        "Wizard V3 field mismatch",
    )

    for name, (_, field) in fields.items():

        actual = field[
            default_key(field)
        ]

        require(
            actual == adapter["DEFAULTS"][name],
            "Unsafe default: " + name,
        )

        if name in adapter["ACTIONS"]:

            options = field[
                option_key(field)
            ]

            values = [
                item["value"]
                for item in options
            ]

            require(
                len(values) == len(set(values)),
                "Duplicate select value",
            )

            require(
                set(values)
                == adapter["ACTIONS"][name],
                "Action contract mismatch: " + name,
            )

    # Reject remnants of previous Gateway field
    # identifiers anywhere in the generated document.

    for item in walk(document):

        if isinstance(item, str):

            require(
                V2_PREFIX not in item,
                "Residual V2 Gateway reference",
            )

    defaults = {
        V3_PREFIX + name:
            field[default_key(field)]
        for name, (_, field) in fields.items()
    }

    require(
        adapter["build_gateway_request"](
            defaults
        ) == {},
        "Default submission is not a no-op",
    )

    return document


def serialize(document):

    return json.dumps(
        document,
        ensure_ascii=False,
        indent=4,
        allow_nan=False,
    ) + "\n"


def main():

    parser = argparse.ArgumentParser(
        description="Generate inactive Wizard V3"
    )

    mode = parser.add_mutually_exclusive_group(
        required=True
    )

    mode.add_argument(
        "--write",
        action="store_true",
    )

    mode.add_argument(
        "--check",
        action="store_true",
    )

    args = parser.parse_args()

    source = locate_v2()

    raw = source.read_bytes()

    result = generate(load_json(source))

    content = serialize(result)

    if args.write:

        with OUTPUT.open(
            "x",
            encoding="utf-8",
        ) as stream:

            stream.write(content)

        print("[OK] Inactive Wizard V3 generated")

    else:

        require(
            OUTPUT.is_file()
            and not OUTPUT.is_symlink(),
            "Missing or unsafe V3 candidate",
        )

        require(
            OUTPUT.read_text() == content,
            "Generated V3 template differs",
        )

        print("[OK] Wizard V3 candidate matches generator")

    require(
        source.read_bytes() == raw,
        "V2 source template changed",
    )

    print("Source:", source)
    print("Output:", OUTPUT)
    print("Gateway fields: 12")


if __name__ == "__main__":

    try:

        main()

    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
    ) as exc:

        print(
            "[FAIL]",
            type(exc).__name__,
            str(exc),
            file=sys.stderr,
        )

        sys.exit(1)
