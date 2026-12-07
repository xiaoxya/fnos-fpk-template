#!/usr/bin/env python3

"""Independent fnOS Gateway Schema v2 model.

The module does not start services, modify configuration
files or perform network discovery.

Schema v1 remains the runtime compatibility contract
until the production integration stage.
"""

import argparse
import copy
import ipaddress
import json
import runpy
import sys

from pathlib import Path


BASE = Path(__file__).resolve().parent

V1 = runpy.run_path(
    str(BASE / "config-schema.py")
)

ConfigError = V1["ConfigError"]

validate_v1 = V1["validate_config"]
canonical_origin = V1["canonical_origin"]
load_config = V1["load_config"]

V1_FIELDS = {
    "schema_version",
    "application",
    "gateway",
    "upstream",
    "authentication",
    "logging",
}

V2_FIELDS = V1_FIELDS | {
    "address_management",
}

LAN_FIELDS = {
    "mode",
    "host",
    "https_port",
    "http_port",
}

ADDRESS_FIELDS = {
    "lan",
    "custom_origins",
    "unclassified_origins",
}

PRIVATE_NETWORKS = tuple(
    ipaddress.IPv4Network(value)
    for value in (
        "10.0.0.0/8",
        "172.16.0.0/12",
        "192.168.0.0/16",
    )
)

MAX_ORIGINS = 32


def require(condition, message):

    if not condition:
        raise ConfigError(message)


def check_object(value, fields, name):

    require(
        type(value) is dict,
        f"{name}: expected object",
    )

    require(
        set(value) == set(fields),
        f"{name}: missing or unknown properties",
    )


def check_port(value):

    require(
        type(value) is int
        and 1 <= value <= 65535,
        "Invalid management port",
    )

    return value


def check_host(value):

    require(
        type(value) is str
        and 1 <= len(value) <= 64
        and "%" not in value,
        "Invalid managed NAS host",
    )

    try:

        address = ipaddress.ip_address(value)

    except ValueError as exc:

        raise ConfigError(
            "Managed NAS host must be an IP address"
        ) from exc

    require(
        not address.is_loopback
        and not address.is_unspecified
        and not address.is_multicast
        and not address.is_link_local
        and not address.is_reserved,
        "Unsafe managed NAS host",
    )

    require(
        str(address) == value,
        "Managed NAS host must be canonical",
    )

    return address


def private_ipv4(address):

    return (
        address.version == 4
        and any(
            address in network
            for network in PRIVATE_NETWORKS
        )
    )


def make_origin(scheme, host, port):

    address = check_host(host)

    check_port(port)

    require(
        scheme in ("https", "http"),
        "Invalid management scheme",
    )

    if scheme == "http":

        require(
            private_ipv4(address),
            "HTTP requires RFC1918 private IPv4",
        )

    hostname = str(address)

    if address.version == 6:
        hostname = f"[{hostname}]"

    default = 443 if scheme == "https" else 80

    suffix = (
        "" if port == default else f":{port}"
    )

    return f"{scheme}://{hostname}{suffix}"


def empty_address_management():

    return {
        "lan": {
            "mode": "unconfigured",
            "host": "",
            "https_port": 5667,
            "http_port": 5666,
        },
        "custom_origins": [],
        "unclassified_origins": [],
    }


def validate_origin_list(
    values,
    allow_http,
    https_only=False,
):

    require(
        type(values) is list
        and len(values) <= MAX_ORIGINS,
        "Invalid address list",
    )

    seen = set()

    for origin in values:

        require(
            type(origin) is str,
            "Invalid address type",
        )

        canonical = canonical_origin(
            origin,
            allow_http=allow_http,
        )

        require(
            canonical == origin,
            "Address must be canonical",
        )

        if https_only:

            require(
                origin.startswith("https://"),
                "Custom origins must use HTTPS",
            )

        require(
            origin not in seen,
            "Duplicate address",
        )

        seen.add(origin)

    return list(values)


def validate_address_management(metadata):

    check_object(
        metadata,
        ADDRESS_FIELDS,
        "address_management",
    )

    lan = metadata["lan"]

    check_object(
        lan,
        LAN_FIELDS,
        "address_management.lan",
    )

    require(
        type(lan["mode"]) is str
        and lan["mode"] in (
            "unconfigured",
            "auto",
            "manual",
        ),
        "Invalid LAN management mode",
    )

    check_port(lan["https_port"])
    check_port(lan["http_port"])

    if lan["mode"] == "unconfigured":

        require(
            lan["host"] == ""
            and type(lan["host"]) is str,
            "Unconfigured LAN must not have a host",
        )

    else:

        check_host(lan["host"])

    custom = validate_origin_list(
        metadata["custom_origins"],
        allow_http=False,
        https_only=True,
    )

    # Historical HTTP origins are retained even when
    # currently inactive. The effective policy filters
    # them out unless HTTP has explicitly been enabled.

    historical = validate_origin_list(
        metadata["unclassified_origins"],
        allow_http=True,
    )

    require(
        not set(custom).intersection(historical),
        "An address cannot have multiple sources",
    )

    managed = []

    if lan["mode"] != "unconfigured":

        managed.append(
            make_origin(
                "https",
                lan["host"],
                lan["https_port"],
            )
        )

        if private_ipv4(
            check_host(lan["host"])
        ):

            managed.append(
                make_origin(
                    "http",
                    lan["host"],
                    lan["http_port"],
                )
            )

    require(
        not set(managed).intersection(
            custom + historical
        ),
        "Managed LAN address has multiple sources",
    )

    require(
        len(managed)
        + len(custom)
        + len(historical)
        <= MAX_ORIGINS,
        "Too many configured addresses",
    )

    return copy.deepcopy(metadata)


def effective_origins(
    metadata,
    allow_http,
):

    require(
        type(allow_http) is bool,
        "Invalid HTTP policy",
    )

    metadata = validate_address_management(
        metadata
    )

    lan = metadata["lan"]

    origins = []

    if lan["mode"] != "unconfigured":

        origins.append(
            make_origin(
                "https",
                lan["host"],
                lan["https_port"],
            )
        )

        if allow_http:

            origins.append(
                make_origin(
                    "http",
                    lan["host"],
                    lan["http_port"],
                )
            )

    origins.extend(
        metadata["custom_origins"]
    )

    origins.extend(
        origin
        for origin in
        metadata["unclassified_origins"]
        if (
            allow_http
            or origin.startswith("https://")
        )
    )

    require(
        len(origins) <= MAX_ORIGINS,
        "Too many effective origins",
    )

    require(
        len(origins) == len(set(origins)),
        "Duplicate effective origin",
    )

    return origins


def runtime_projection(document):

    check_object(
        document,
        V2_FIELDS,
        "configuration",
    )

    require(
        type(document["schema_version"]) is int
        and document["schema_version"] == 2,
        "Unsupported Schema v2 version",
    )

    result = copy.deepcopy(document)

    result.pop("address_management")

    result["schema_version"] = 1

    validate_v1(result)

    return result


def validate_config(document):

    runtime = runtime_projection(document)

    metadata = document["address_management"]

    actual = effective_origins(
        metadata,
        runtime["gateway"]["allow_http"],
    )

    expected = runtime["gateway"]["public_origins"]

    require(
        len(actual) == len(expected)
        and set(actual) == set(expected),
        "Effective origins do not match address metadata",
    )

    return copy.deepcopy(document)


def rebuild_origins(document):

    result = copy.deepcopy(document)

    result["gateway"]["public_origins"] = (
        effective_origins(
            result["address_management"],
            result["gateway"]["allow_http"],
        )
    )

    return validate_config(result)


def migrate_v1(document):

    # Refuse malformed or noncanonical configurations
    # instead of silently changing security settings.

    validate_v1(document)

    result = copy.deepcopy(document)

    metadata = empty_address_management()

    metadata["unclassified_origins"] = list(
        document["gateway"]["public_origins"]
    )

    result["schema_version"] = 2

    result["address_management"] = metadata

    result = validate_config(result)

    require(
        runtime_projection(result) == document,
        "Migration changed runtime configuration",
    )

    return result


def classify_lan(
    document,
    host,
    https_port,
    http_port,
    mode="manual",
):

    """Explicitly classify existing NAS origins.

    This operation does not guess ownership and does
    not remove unrelated historical origins.
    """

    result = validate_config(document)

    require(
        mode in ("manual", "auto"),
        "Invalid explicit LAN classification mode",
    )

    address = check_host(host)

    check_port(https_port)
    check_port(http_port)

    metadata = result["address_management"]

    require(
        metadata["lan"]["mode"] == "unconfigured",
        "LAN address already classified",
    )

    https = make_origin(
        "https", host, https_port
    )

    claimed = {https}

    require(
        https in metadata["unclassified_origins"],
        "Managed HTTPS origin is not historical",
    )

    if private_ipv4(address):

        http = make_origin(
            "http", host, http_port
        )

        if result["gateway"]["allow_http"]:

            require(
                http in metadata["unclassified_origins"],
                "Managed HTTP origin is not historical",
            )

        if http in metadata["unclassified_origins"]:

            claimed.add(http)

    metadata["lan"] = {
        "mode": mode,
        "host": host,
        "https_port": https_port,
        "http_port": http_port,
    }

    metadata["unclassified_origins"] = [
        origin
        for origin in
        metadata["unclassified_origins"]
        if origin not in claimed
    ]

    # Classification must preserve the original runtime
    # document exactly, including Origin ordering.

    return validate_config(result)


def classify_custom(document, origins):

    result = validate_config(document)

    selected = validate_origin_list(
        origins,
        allow_http=False,
        https_only=True,
    )

    metadata = result["address_management"]

    historical = metadata[
        "unclassified_origins"
    ]

    require(
        set(selected).issubset(historical),
        "Selected origin is not historical",
    )

    metadata["custom_origins"].extend(
        selected
    )

    metadata["unclassified_origins"] = [
        origin
        for origin in historical
        if origin not in selected
    ]

    return validate_config(result)


def effective_runtime(document):

    validated = validate_config(document)

    projected = runtime_projection(validated)

    gateway = projected["gateway"]

    # Changes to inactive trusted addresses do not
    # require restarting the Setup process.

    if not gateway["enabled"]:

        return {
            "mode": "setup",
            "appname": projected[
                "application"
            ]["appname"],
            "prefix": gateway["prefix"],
            "socket": gateway["socket"],
            "debug": projected["logging"]["debug"],
        }

    return {
        "mode": "proxy",
        "application": projected["application"],
        "gateway": {
            **gateway,
            "public_origins": sorted(
                gateway["public_origins"]
            ),
        },
        "upstream": projected["upstream"],
        "authentication": projected["authentication"],
        "logging": projected["logging"],
    }


def restart_required(before, after):

    return (
        effective_runtime(before)
        != effective_runtime(after)
    )


def main():

    parser = argparse.ArgumentParser(
        description="fnOS Gateway Schema v2 model"
    )

    parser.add_argument(
        "operation",
        choices=(
            "validate",
            "migrate-preview",
            "runtime-projection",
        ),
    )

    parser.add_argument("config")

    args = parser.parse_args()

    data = load_config(args.config)

    if args.operation == "migrate-preview":

        result = migrate_v1(data)

    elif args.operation == "runtime-projection":

        result = runtime_projection(
            validate_config(data)
        )

    else:

        result = validate_config(data)

    print(
        json.dumps(
            result,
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
        KeyError,
        TypeError,
    ) as exc:

        print(
            "[FAIL] Schema v2 operation:",
            str(exc),
            file=sys.stderr,
        )

        sys.exit(1)
