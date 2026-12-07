#!/usr/bin/env python3

"""Pure Schema v2 Gateway configuration planner.

No persistent writes, service operations or automatic
network discovery are performed by this module.

Legacy migration must be explicitly requested.
"""

import argparse
import copy
import json
import runpy
import sys

from pathlib import Path


BASE = Path(__file__).resolve().parent

COMPAT = runpy.run_path(
    str(BASE / "config-compat.py")
)

MODEL = COMPAT["V2"]

ConfigError = COMPAT["ConfigError"]

VALIDATE = COMPAT["validate_config"]
MIGRATE = COMPAT["migration_preview"]
PROJECT = COMPAT["runtime_projection"]
RESTART = COMPAT["restart_required"]

REBUILD = MODEL["rebuild_origins"]
CLASSIFY_LAN = MODEL["classify_lan"]
CLASSIFY_CUSTOM = MODEL["classify_custom"]

MAX_ORIGINS = 32

REQUEST_FIELDS = {
    "migrate",
    "service",
    "lan",
    "https_port",
    "http_port",
    "allow_http",
    "custom",
    "classify_lan",
    "classify_custom",
    "debug",
}

LAN_REQUEST_FIELDS = {
    "mode",
    "host",
}

CLASSIFY_LAN_FIELDS = {
    "mode",
    "host",
    "https_port",
    "http_port",
}


def require(condition, message):

    if not condition:
        raise ConfigError(message)


def check_enum(value, allowed, name):

    require(
        type(value) is str
        and value in allowed,
        f"Invalid {name}",
    )

    return value


def check_bool(value, name):

    require(
        type(value) is bool,
        f"Invalid {name}",
    )

    return value


def check_object(value, keys, name):

    require(
        type(value) is dict,
        f"{name} must be an object",
    )

    require(
        set(value) == set(keys),
        f"Invalid {name} properties",
    )


def origin_list(values):

    require(
        type(values) is list
        and len(values) <= MAX_ORIGINS,
        "Invalid custom origin list",
    )

    result = []

    for value in values:

        require(
            type(value) is str
            and 1 <= len(value) <= 1024,
            "Invalid origin value",
        )

        canonical = MODEL[
            "canonical_origin"
        ](
            value,
            allow_http=False,
        )

        require(
            canonical.startswith("https://"),
            "Custom origins require HTTPS",
        )

        if canonical not in result:

            result.append(canonical)

    return result


def normalize_request(request):

    require(
        type(request) is dict,
        "Request must be an object",
    )

    require(
        set(request).issubset(REQUEST_FIELDS),
        "Unknown configuration request field",
    )

    result = copy.deepcopy(request)

    for key in (
        "migrate",
        "allow_http",
        "debug",
    ):

        if key in result:

            check_bool(result[key], key)

    if "service" in result:

        check_enum(
            result["service"],
            ("keep", "enable", "disable"),
            "Gateway service action",
        )

    for key in (
        "https_port",
        "http_port",
    ):

        if key in result:

            MODEL["check_port"](
                result[key]
            )

    if "lan" in result:

        lan = result["lan"]

        check_object(
            lan,
            LAN_REQUEST_FIELDS,
            "LAN request",
        )

        check_enum(
            lan["mode"],
            ("auto", "manual"),
            "LAN mode",
        )

        MODEL["check_host"](
            lan["host"]
        )

    if "classify_lan" in result:

        classification = result[
            "classify_lan"
        ]

        check_object(
            classification,
            CLASSIFY_LAN_FIELDS,
            "LAN classification",
        )

        check_enum(
            classification["mode"],
            ("auto", "manual"),
            "LAN classification mode",
        )

        MODEL["check_host"](
            classification["host"]
        )

        MODEL["check_port"](
            classification["https_port"]
        )

        MODEL["check_port"](
            classification["http_port"]
        )

    if "classify_custom" in result:

        result["classify_custom"] = (
            origin_list(
                result["classify_custom"]
            )
        )

        require(
            bool(result["classify_custom"]),
            "Select historical origins to classify",
        )

    if "custom" in result:

        custom = result["custom"]

        check_object(
            custom,
            {"action", "origins"},
            "Custom address request",
        )

        action = check_enum(
            custom["action"],
            ("keep", "append", "replace", "clear"),
            "Custom address action",
        )

        custom["origins"] = origin_list(
            custom["origins"]
        )

        if action in ("append", "replace"):

            require(
                bool(custom["origins"]),
                "Custom HTTPS addresses required",
            )

        else:

            require(
                not custom["origins"],
                "Unexpected custom address values",
            )

    # Classification is a distinct metadata-only action.
    # Do not combine it with address replacement.

    if (
        "classify_lan" in result
        or "classify_custom" in result
    ):

        require(
            set(result).issubset({
                "migrate",
                "classify_lan",
                "classify_custom",
            }),
            "Classification must be submitted separately",
        )

    return result


def requested_changes(request):

    return {
        key: value
        for key, value in request.items()
        if not (
            (key == "migrate" and value is False)
            or (key == "service" and value == "keep")
            or (
                key == "custom"
                and value["action"] == "keep"
            )
        )
    }


def build_config(document, request):

    source = VALIDATE(document)

    request = normalize_request(request)

    changes = requested_changes(request)

    if not changes:

        return source

    if source["schema_version"] == 1:

        require(
            request.get("migrate") is True,
            "Explicit Schema v2 migration required",
        )

        target = MIGRATE(source)

    else:

        target = copy.deepcopy(source)

    if "classify_lan" in request:

        value = request["classify_lan"]

        target = CLASSIFY_LAN(
            target,
            value["host"],
            value["https_port"],
            value["http_port"],
            mode=value["mode"],
        )

    if "classify_custom" in request:

        target = CLASSIFY_CUSTOM(
            target,
            request["classify_custom"],
        )

    if (
        "classify_lan" in request
        or "classify_custom" in request
    ):

        require(
            PROJECT(target) == PROJECT(source),
            "Classification changed runtime settings",
        )

        return VALIDATE(target)

    metadata = target["address_management"]

    gateway = target["gateway"]

    lan = metadata["lan"]

    service = request.get(
        "service", "keep"
    )

    if service == "enable":

        gateway["enabled"] = True

    elif service == "disable":

        gateway["enabled"] = False

    if "debug" in request:

        target["logging"]["debug"] = (
            request["debug"]
        )

    if "allow_http" in request:

        gateway["allow_http"] = (
            request["allow_http"]
        )

    if "lan" in request:

        selected = request["lan"]

        # A discovery result must be supplied by a
        # separate trusted discovery layer.
        # No network discovery occurs here.

        lan["mode"] = selected["mode"]
        lan["host"] = selected["host"]

    for key in (
        "https_port",
        "http_port",
    ):

        if key in request:

            lan[key] = request[key]

    if "custom" in request:

        custom = request["custom"]

        action = custom["action"]

        values = custom["origins"]

        if action == "append":

            metadata["custom_origins"] = list(
                dict.fromkeys(
                    metadata["custom_origins"]
                    + values
                )
            )

        elif action == "replace":

            metadata["custom_origins"] = list(
                values
            )

        elif action == "clear":

            metadata["custom_origins"] = []

    # Historical origins remain untouched unless
    # the user explicitly classifies them.

    rebuilt = REBUILD(target)

    # Preserve existing effective Origin order when
    # only metadata or unrelated policy has changed.

    old_origins = target["gateway"][
        "public_origins"
    ]

    new_origins = rebuilt["gateway"][
        "public_origins"
    ]

    if (
        len(old_origins) == len(new_origins)
        and set(old_origins) == set(new_origins)
    ):

        rebuilt["gateway"][
            "public_origins"
        ] = list(old_origins)

    return VALIDATE(rebuilt)


def changed_fields(before, after, prefix=""):

    if type(before) is dict and type(after) is dict:

        result = []

        for key in sorted(
            set(before) | set(after)
        ):

            name = (
                f"{prefix}.{key}"
                if prefix
                else key
            )

            if key not in before or key not in after:

                result.append(name)

            else:

                result.extend(
                    changed_fields(
                        before[key],
                        after[key],
                        name,
                    )
                )

        return result

    if (
        type(before) is not type(after)
        or before != after
    ):

        return [prefix]

    return []


def create_plan(document, request):

    source = VALIDATE(document)

    target = build_config(
        source,
        request,
    )

    fields = changed_fields(
        source,
        target,
    )

    changed = bool(fields)

    restart = RESTART(
        source,
        target,
    )

    require(
        not restart or changed,
        "Inconsistent restart decision",
    )

    # The Gateway planner is not allowed to change
    # Core, authentication or application identity.

    before_runtime = PROJECT(source)
    after_runtime = PROJECT(target)

    for key in (
        "application",
        "upstream",
        "authentication",
    ):

        require(
            before_runtime[key]
            == after_runtime[key],
            f"Unexpected {key} modification",
        )

    for key in (
        "prefix",
        "socket",
    ):

        require(
            before_runtime["gateway"][key]
            == after_runtime["gateway"][key],
            f"Unexpected Gateway {key} modification",
        )

    if not changed:

        transaction = "noop"

    elif restart:

        transaction = "gateway-only"

    else:

        transaction = "write-only"

    old_origins = set(
        before_runtime["gateway"]["public_origins"]
    )

    new_origins = set(
        after_runtime["gateway"]["public_origins"]
    )

    return {
        "source_version": source["schema_version"],
        "target_version": target["schema_version"],
        "migration_required": (
            source["schema_version"]
            != target["schema_version"]
        ),
        "changed": changed,
        "changed_fields": fields,
        "write_required": changed,
        "restart_required": restart,
        "transaction": transaction,
        "origin_changes": {
            "added": sorted(
                new_origins - old_origins
            ),
            "removed": sorted(
                old_origins - new_origins
            ),
        },
        "target": target,
    }


def parse_request(payload):

    def unique_pairs(pairs):

        result = {}

        for key, value in pairs:

            require(
                key not in result,
                "Duplicate request property",
            )

            result[key] = value

        return result

    def reject_constant(value):

        raise ConfigError(
            "Invalid request JSON constant"
        )

    require(
        len(payload) <= 65536,
        "Configuration request too large",
    )

    return json.loads(
        payload.decode("utf-8"),
        object_pairs_hook=unique_pairs,
        parse_constant=reject_constant,
    )


def main():

    parser = argparse.ArgumentParser(
        description="Schema v2 Gateway settings planner"
    )

    parser.add_argument(
        "operation",
        choices=("plan",),
    )

    parser.add_argument("config")

    args = parser.parse_args()

    document = COMPAT[
        "load_config"
    ](args.config)

    payload = sys.stdin.buffer.read(
        65536 + 1
    )

    request = parse_request(payload)

    plan = create_plan(
        document,
        request,
    )

    print(
        json.dumps(
            plan,
            ensure_ascii=False,
            indent=4,
        )
    )


if __name__ == "__main__":

    try:

        main()

    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
    ) as exc:

        print(
            "[FAIL] Gateway settings:",
            type(exc).__name__,
            str(exc),
            file=sys.stderr,
        )

        sys.exit(1)
