#!/usr/bin/env python3

"""Transmission-specific Schema v2 planning bridge.

Internal planning API only.
No writes, service operations or authorization bypass.
"""

import copy
import runpy

from pathlib import Path


BASE = Path(__file__).resolve().parent

ENGINE = runpy.run_path(
    str(BASE / "gateway-settings-v2.py")
)

COMPAT = ENGINE["COMPAT"]

READER = runpy.run_path(
    str(BASE / "gateway-config.py")
)

ERROR = ENGINE["ConfigError"]


def require(condition, message):

    if not condition:
        raise ERROR(message)


def validate_target(document):

    result = COMPAT["validate_config"](
        document
    )

    runtime = COMPAT[
        "runtime_projection"
    ](result)

    READER["normalize"](runtime)

    require(
        runtime["application"]["title"]
        == "Transmission EE",
        "Invalid Transmission application title",
    )

    return result


def load_source(path, current_rpc_port):

    path = Path(path)

    require(
        not path.is_symlink(),
        "Unsafe Gateway configuration path",
    )

    if not path.exists():

        source = READER["to_standard"](
            {
                "enabled": False,
                "allow_http": False,
                "public_origins": [],
                "debug": False,
            },
            current_rpc_port,
        )

        return None, validate_target(source)

    # Use the bounded strict JSON loader shared
    # by the Schema validators.

    raw = COMPAT["V1"]["load_config"](path)

    require(
        type(raw) is dict,
        "Invalid Gateway configuration",
    )

    if "schema_version" not in raw:

        flat = READER["normalize"](raw)

        source = READER["to_standard"](
            flat,
            current_rpc_port,
        )

        return raw, validate_target(source)

    return raw, validate_target(raw)


def create_plan(
    path,
    current_rpc_port,
    target_rpc_port,
    request,
):

    for value in (
        current_rpc_port,
        target_rpc_port,
    ):

        require(
            type(value) is int
            and 1024 <= value <= 65535,
            "Invalid Transmission RPC port",
        )

    raw, source = load_source(
        path,
        current_rpc_port,
    )

    if (
        source["schema_version"] == 1
        and request
        and request.get("migrate") is not True
    ):

        # No implicit migration through ordinary
        # Schema v2 configuration requests.

        normalized = ENGINE[
            "normalize_request"
        ](request)

        require(
            not ENGINE[
                "requested_changes"
            ](normalized),
            "Explicit Schema v2 migration required",
        )

    result = ENGINE["create_plan"](
        source,
        request,
    )

    target = copy.deepcopy(
        result["target"]
    )

    # Core port changes must never reconstruct
    # a Schema v2 document using to_standard().

    target["upstream"]["port"] = (
        target_rpc_port
    )

    target = validate_target(target)

    changed_fields = ENGINE[
        "changed_fields"
    ](
        source,
        target,
    )

    restart = COMPAT[
        "restart_required"
    ](
        source,
        target,
    )

    missing_unchanged = (
        raw is None
        and source == target
    )

    write = (
        not missing_unchanged
        and raw != target
    )

    if not write:

        require(
            not restart,
            "Restart requires persistent change",
        )

    migration = (
        raw is not None
        and raw.get("schema_version")
        != target["schema_version"]
    )

    result.update({
        "changed": bool(changed_fields),
        "changed_fields": changed_fields,
        "migration_required": migration,
        "write_required": write,
        "restart_required": restart,
        "transaction": (
            "gateway-only" if restart
            else "write-only" if write
            else "noop"
        ),
        "target": target,
    })

    return result
