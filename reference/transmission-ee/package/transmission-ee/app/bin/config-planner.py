#!/usr/bin/env python3

import json
import os
import runpy
import subprocess
import sys

from pathlib import Path

os.umask(0o077)

BASE = Path(__file__).resolve().parent

gateway = runpy.run_path(
    str(BASE / "gateway-settings.py")
)


def transaction_type(core, proxy):

    if core["changed"]:
        return "full"

    if proxy["restart_required"]:
        return "gateway-only"

    if proxy["write_required"]:
        return "write-only"

    return "noop"


def core_plan():

    result = subprocess.run(
        [
            sys.executable,
            str(BASE / "manage-config.py"),
            "plan",
        ],
        stdout=subprocess.PIPE,
        check=True,
        text=True,
        timeout=30,
    )

    data = json.loads(result.stdout)

    if not isinstance(data, dict):
        raise ValueError("Invalid core plan")

    for key in (
        "changed",
        "restart_required",
        "credentials_changed",
    ):

        if type(data.get(key)) is not bool:
            raise ValueError("Invalid core plan flag")

    for key in ("rpc_port", "peer_port"):

        value = data.get(key)

        if (
            type(value) is not int
            or not 1 <= value <= 65535
        ):
            raise ValueError("Invalid planned port")

    if not isinstance(
        data.get("changed_keys"), list
    ):
        raise ValueError("Invalid changed keys")

    return data


def create_plan(root, gateway_request=None):

    root = Path(root)

    core = core_plan()

    gateway_path = root / "config/gateway.json"

    if gateway_request is None:

        # Preserve the established native wizard
        # and legacy configuration contract.
        proxy = gateway["create_plan"](
            gateway_path,
            core["rpc_port"],
        )

    else:

        if type(gateway_request) is not dict:
            raise ValueError(
                "Invalid structured Gateway request"
            )

        # Reject ambiguous requests that combine
        # old Gateway wizard fields with the new API.
        defaults = {
            "wizard_gateway_mode": ("", "keep"),
            "wizard_gateway_ip": ("",),
            "wizard_gateway_https_port": ("",),
            "wizard_gateway_http_port": ("",),
            "wizard_gateway_http": ("", "keep"),
            "wizard_gateway_domain_mode": ("", "keep"),
            "wizard_gateway_origins": ("",),
            "wizard_gateway_debug": ("", "keep"),
        }

        for key, allowed in defaults.items():

            if os.environ.get(key, "").strip() not in allowed:

                raise ValueError(
                    "Mixed legacy and structured Gateway input"
                )

        bridge = runpy.run_path(
            str(BASE / "gateway-planner-v2.py")
        )

        settings = gateway["load_json"](
            root / "config/settings.json"
        )

        current_port = gateway["rpc_port"](
            settings
        )

        proxy = bridge["create_plan"](
            gateway_path,
            current_port,
            core["rpc_port"],
            gateway_request,
        )

    kind = transaction_type(
        core, proxy
    )

    return {
        "transaction": kind,
        "core": core,
        "gateway": proxy,
        "actions": {
            "write_core": core["changed"],
            "write_gateway": proxy["write_required"],
            "restart_core": core["changed"],
            "restart_gateway": (
                core["changed"]
                or proxy["restart_required"]
            ),
        },
    }


def main():

    root = Path(
        os.environ["TRIM_PKGVAR"]
    )

    if sys.argv[1:] not in (
        [],
        ["plan"],
        ["plan-json"],
        ["validate"],
    ):
        raise ValueError("Unsupported operation")

    if sys.argv[1:] == ["plan-json"]:

        engine = runpy.run_path(
            str(BASE / "gateway-settings-v2.py")
        )

        payload = sys.stdin.buffer.read(65537)

        request = engine["parse_request"](payload)

        request = engine["normalize_request"](request)

        plan = create_plan(
            root,
            gateway_request=request,
        )

    else:

        plan = create_plan(root)

    if sys.argv[1:] == ["validate"]:

        print("[OK] Unified configuration validated")
        return

    print(json.dumps(
        plan,
        ensure_ascii=False,
        indent=4,
    ))


if __name__ == "__main__":

    try:
        main()

    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        subprocess.SubprocessError,
    ) as exc:

        # Do not print complete configuration or
        # credential values in failure messages.

        message = (
            "统一配置检查失败: "
            + type(exc).__name__
        )

        print(
            "[FAIL]", message,
            file=sys.stderr,
        )

        logfile = os.environ.get(
            "TRIM_TEMP_LOGFILE"
        )

        if logfile:
            try:
                path = Path(logfile)

                # Preserve more specific messages
                # generated by the core manager.
                if not path.exists() or not path.stat().st_size:
                    path.write_text(
                        message + "\n"
                    )

            except OSError:
                pass

        sys.exit(1)
