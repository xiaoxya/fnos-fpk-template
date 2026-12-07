#!/usr/bin/env python3

"""Trusted local interactive configuration client.

This client does not implement authorization itself.
Every configuration operation is delegated to config-worker.

No HTTP listener, automatic approval or service-control
operation is provided by this module.
"""

import copy
import json
import os
import re
import runpy
import subprocess
import sys

from pathlib import Path


BASE = Path(__file__).resolve().parent

MAX_REQUEST = 65536
MAX_RESPONSE = 262144
WORKER_TIMEOUT = 600

TOKEN_PATTERN = re.compile(
    r"[A-Za-z0-9_-]{43}"
)

TRANSACTIONS = {
    "noop",
    "write-only",
    "gateway-only",
    "full",
}


class ConsoleError(ValueError):
    """Safe local console error."""


def require(condition, message):

    if not condition:

        raise ConsoleError(message)


def strict_json(payload, limit):

    require(
        type(payload) is bytes
        and len(payload) <= limit,
        "JSON document too large or invalid",
    )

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

        raise ConsoleError(
            "Invalid JSON constant"
        )

    try:

        document = json.loads(
            payload.decode("utf-8"),
            object_pairs_hook=unique_pairs,
            parse_constant=reject_constant,
        )

    except (
        UnicodeError,
        ValueError,
        RecursionError,
    ):

        raise ConsoleError(
            "Invalid JSON document"
        ) from None

    require(
        type(document) is dict,
        "JSON root must be an object",
    )

    return document


def validate_preview(document):

    require(
        type(document) is dict,
        "Invalid preview request",
    )

    require(
        document.get("operation") == "preview",
        "Console accepts preview requests only",
    )

    require(
        "confirmation" not in document,
        "Pre-supplied confirmation is prohibited",
    )

    worker = runpy.run_path(
        str(BASE / "config-worker.py")
    )

    try:

        worker["validate_request"](
            copy.deepcopy(document),
            worker["native_fields"](BASE),
        )

        payload = json.dumps(
            document,
            ensure_ascii=False,
            allow_nan=False,
            separators=(",", ":"),
        ).encode("utf-8")

    except (
        ValueError,
        TypeError,
        KeyError,
        UnicodeError,
        RecursionError,
    ):

        raise ConsoleError(
            "Invalid configuration preview"
        ) from None

    require(
        len(payload) <= MAX_REQUEST,
        "Preview request too large",
    )

    return copy.deepcopy(document)


def worker_environment(source):

    require(
        type(source) is dict,
        "Invalid runtime environment",
    )

    result = {
        "PATH":
            "/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin",
        "LANG":
            "C.UTF-8",
    }

    # Preserve only the required platform runtime
    # information, never arbitrary wizard values,
    # Python import paths or dynamic loader settings.

    allowed = {
        "HOME",
        "USER",
        "LOGNAME",
        "TRIM_APPDEST",
        "TRIM_PKGVAR",
        "TRIM_DATA_SHARE_PATHS",
        "TRIM_APPNAME",
        "TRIM_USERNAME",
        "TRIM_PKGTMP",
        "TRIM_PKGDEST",
    }

    for name in allowed:

        if name in source:

            require(
                type(source[name]) is str
                and "\x00" not in source[name],
                "Invalid runtime environment value",
            )

            result[name] = source[name]

    for name in (
        "TRIM_APPDEST",
        "TRIM_PKGVAR",
    ):

        value = result.get(name, "")

        require(
            bool(value)
            and Path(value).is_absolute(),
            "Missing platform runtime directory",
        )

    return result


def invoke_worker(document, environment=None):

    require(
        os.geteuid() != 0,
        "Run the console as the application user",
    )

    env = worker_environment(
        dict(os.environ)
        if environment is None
        else environment
    )

    require(
        Path(env["TRIM_APPDEST"]).resolve()
        == BASE.parent.resolve(),
        "Application runtime directory mismatch",
    )

    worker = BASE / "config-worker"

    require(
        worker.is_file()
        and not worker.is_symlink()
        and os.access(worker, os.X_OK),
        "Missing trusted Worker launcher",
    )

    payload = json.dumps(
        document,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
    ).encode("utf-8")

    require(
        len(payload) <= MAX_REQUEST,
        "Worker request too large",
    )

    try:

        result = subprocess.run(
            [str(worker)],
            input=payload,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
            cwd=str(BASE),
            timeout=WORKER_TIMEOUT,
            check=False,
        )

    except subprocess.TimeoutExpired:

        raise ConsoleError(
            "Worker timed out; transaction outcome must "
            "be checked before retrying"
        ) from None

    except OSError:

        raise ConsoleError(
            "Unable to invoke configuration Worker"
        ) from None

    require(
        result.returncode == 0,
        "Configuration Worker rejected or failed "
        "the operation",
    )

    return strict_json(
        result.stdout,
        MAX_RESPONSE,
    )


def extract_result(response):

    require(
        type(response) is dict
        and response.get("ok") is True
        and type(response.get("result")) is dict,
        "Configuration Worker did not return success",
    )

    return response["result"]


def safe_text(value):

    # Prevent terminal control sequences in
    # displayed preview values.

    require(
        type(value) is str
        and len(value) <= 1024,
        "Invalid preview text",
    )

    require(
        all(
            ord(char) >= 32
            and ord(char) != 127
            for char in value
        ),
        "Unsafe preview text",
    )

    return value


def safe_list(value):

    require(
        type(value) is list
        and len(value) <= 128,
        "Invalid preview list",
    )

    return [
        safe_text(item)
        for item in value
    ]


def validate_summary(result):

    require(
        type(result) is dict,
        "Invalid Worker preview",
    )

    transaction = result.get(
        "transaction"
    )

    require(
        type(transaction) is str
        and transaction in TRANSACTIONS,
        "Invalid transaction type",
    )

    required = result.get(
        "confirmation_required"
    )

    require(
        type(required) is bool,
        "Invalid confirmation policy",
    )

    require(
        required == (transaction != "noop"),
        "Inconsistent confirmation policy",
    )

    token = result.get(
        "confirmation"
    )

    if required:

        require(
            type(token) is str
            and TOKEN_PATTERN.fullmatch(token),
            "Invalid confirmation token",
        )

    else:

        require(
            token is None,
            "Unexpected confirmation token",
        )

    actions = result.get("actions")

    require(
        type(actions) is dict,
        "Missing transaction actions",
    )

    required_actions = {
        "write_core",
        "write_gateway",
        "restart_core",
        "restart_gateway",
    }

    require(
        required_actions.issubset(actions),
        "Incomplete transaction actions",
    )

    require(
        all(
            type(actions[name]) is bool
            for name in required_actions
        ),
        "Invalid transaction action type",
    )

    if transaction == "noop":

        require(
            not any(
                actions[name]
                for name in required_actions
            ),
            "Inconsistent no-op actions",
        )

    return transaction, token


def render_summary(result, output):

    transaction, _ = validate_summary(
        result
    )

    labels = {
        "noop": "无配置变更",
        "write-only": "仅写入配置",
        "gateway-only": "仅 Gateway 事务",
        "full": "完整 Core / Gateway 事务",
    }

    output("")
    output("===== 配置变更预览 =====")
    output(
        "事务类型: " + labels[transaction]
    )

    actions = result["actions"]

    for key, title in (
        ("write_core", "写入 Core 配置"),
        ("write_gateway", "写入 Gateway 配置"),
        ("restart_core", "Core 重启决策"),
        ("restart_gateway", "Gateway 重启决策"),
    ):

        output(
            title + ": "
            + ("是" if actions[key] else "否")
        )

    for name in safe_list(
        result.get("core_changed_keys", [])
    ):

        output("Core 变更字段: " + name)

    gateway = result.get("gateway")

    if gateway is not None:

        require(
            type(gateway) is dict,
            "Invalid Gateway summary",
        )

        before = gateway.get(
            "source_version"
        )

        after = gateway.get(
            "target_version"
        )

        require(
            type(before) is int
            and before in (1, 2)
            and type(after) is int
            and after in (1, 2),
            "Invalid Gateway schema summary",
        )

        output(
            f"Gateway Schema: {before} -> {after}"
        )

        for name in safe_list(
            gateway.get("changed_fields", [])
        ):

            output("Gateway 变更字段: " + name)

        origins = gateway.get(
            "origin_changes"
        )

        require(
            type(origins) is dict,
            "Invalid Origin summary",
        )

        for origin in safe_list(
            origins.get("added", [])
        ):

            output("新增 Origin: " + origin)

        for origin in safe_list(
            origins.get("removed", [])
        ):

            output("移除 Origin: " + origin)

    output("========================")
    output("")


def execute(
    document,
    invoke,
    confirm,
    output=print,
):

    # Retain exactly the request that was previewed.
    # No request re-generation after confirmation.

    frozen = validate_preview(
        document
    )

    response = invoke(
        copy.deepcopy(frozen)
    )

    preview = extract_result(
        response
    )

    transaction, token = validate_summary(
        preview
    )

    render_summary(
        preview,
        output,
    )

    if transaction == "noop":

        output("[OK] 配置无变化")

        return "unchanged"

    try:

        decision = confirm()

    except (
        EOFError,
        KeyboardInterrupt,
    ):

        decision = ""

    if decision != "APPLY":

        output("[OK] 已取消配置变更")

        return "cancelled"

    request = copy.deepcopy(
        frozen
    )

    request["operation"] = "apply"

    request["confirmation"] = token

    # Exactly one apply attempt.
    # Never obtain a replacement token or retry
    # after an ambiguous failure.

    response = invoke(request)

    result = extract_result(
        response
    )

    require(
        result.get("status") == "committed",
        "Unexpected apply result; verify current "
        "configuration before retrying",
    )

    require(
        result.get("transaction") == transaction,
        "Unexpected applied transaction type",
    )

    output("[OK] 配置事务已提交")

    return "committed"


def terminal_confirm():

    # Character devices such as /dev/tty are not
    # seekable. Use separate read and write handles
    # instead of a Python buffered r+ stream.

    try:

        with open(
            "/dev/tty",
            "r",
            encoding="utf-8",
        ) as reader, open(
            "/dev/tty",
            "w",
            encoding="utf-8",
        ) as writer:

            require(
                reader.isatty()
                and writer.isatty(),
                "Interactive terminal required",
            )

            writer.write(
                "确认以上变更请输入 APPLY，"
                "其他内容取消: "
            )

            writer.flush()

            return reader.readline().rstrip(chr(13) + chr(10))

    except OSError:

        raise ConsoleError(
            "Interactive controlling terminal required"
        ) from None


def main():

    require(
        os.geteuid() != 0,
        "Root execution is not allowed",
    )

    require(
        sys.argv[1:] in (
            ["wizard"],
            ["json"],
        ),
        "Usage: config-console.py wizard|json",
    )

    if sys.argv[1] == "wizard":

        adapter = runpy.run_path(
            str(BASE / "wizard-input-v3.py")
        )

        document = adapter["build_preview"](
            dict(os.environ)
        )

    else:

        document = strict_json(
            sys.stdin.buffer.read(
                MAX_REQUEST + 1
            ),
            MAX_REQUEST,
        )

    execute(
        document,
        invoke_worker,
        terminal_confirm,
    )


if __name__ == "__main__":

    try:

        main()

    except ConsoleError as exc:

        print(
            "[FAIL] " + str(exc),
            file=sys.stderr,
        )

        sys.exit(1)

    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
    ):

        print(
            "[FAIL] Configuration console failed",
            file=sys.stderr,
        )

        sys.exit(1)
