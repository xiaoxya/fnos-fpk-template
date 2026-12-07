#!/usr/bin/env python3

import argparse
import ipaddress
import json
import re
import sys

from pathlib import Path
from urllib.parse import urlsplit


APPNAME = re.compile(
    r"[a-zA-Z0-9][a-zA-Z0-9._-]{1,63}"
)

DNS_LABEL = re.compile(
    r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
)

PRIVATE_IPV4 = (
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
)

MAX_CONFIG_SIZE = 256 * 1024


class ConfigError(ValueError):
    pass


def require(condition, message):

    if not condition:
        raise ConfigError(message)


def unique_object(items):

    result = {}

    for key, value in items:

        require(
            key not in result,
            "Duplicate JSON property",
        )

        result[key] = value

    return result


def reject_constant(value):

    raise ConfigError("Invalid JSON numeric constant")


def load_config(path):

    path = Path(path)

    with path.open("rb") as f:

        raw = f.read(MAX_CONFIG_SIZE + 1)

    require(
        len(raw) <= MAX_CONFIG_SIZE,
        "Configuration file too large",
    )

    return json.loads(
        raw.decode("utf-8"),
        object_pairs_hook=unique_object,
        parse_constant=reject_constant,
    )


def check_object(value, fields, name):

    require(
        type(value) is dict,
        f"{name}: expected object",
    )

    require(
        set(value) == set(fields),
        f"{name}: missing or unknown properties",
    )

    return value


def check_bool(value, name):

    require(
        type(value) is bool,
        f"{name}: expected boolean",
    )


def check_integer(value, minimum, maximum, name):

    require(
        type(value) is int
        and minimum <= value <= maximum,
        f"{name}: invalid integer",
    )


def check_constant(value, expected, name):

    require(
        type(value) is type(expected)
        and value == expected,
        f"{name}: unsupported value",
    )


def expected_socket(appname, adapter):

    if (
        appname == "transmission-ee"
        and adapter == "transmission"
    ):

        return "transmission-gateway.sock"

    return appname + "-gateway.sock"


def canonical_origin(value, allow_http=False):

    require(
        type(value) is str
        and 1 <= len(value) <= 1024,
        "Invalid Origin length",
    )

    require(
        all(32 < ord(c) < 127 for c in value),
        "Invalid Origin characters",
    )

    require(
        not any(c in value for c in "\\,?#%"),
        "Invalid Origin characters",
    )

    parsed = urlsplit(value)

    require(
        parsed.scheme in ("https", "http"),
        "Unsupported Origin scheme",
    )

    require(
        parsed.hostname is not None,
        "Missing Origin host",
    )

    require(
        parsed.username is None
        and parsed.password is None
        and parsed.path in ("", "/")
        and not parsed.query
        and not parsed.fragment,
        "Origin must not contain credentials or paths",
    )

    host = parsed.hostname.lower()
    port = parsed.port

    if port is not None:

        check_integer(
            port, 1, 65535, "Origin port"
        )

    address = None

    try:

        address = ipaddress.ip_address(host)

    except ValueError:

        labels = host.split(".")

        require(
            len(host) <= 253
            and all(
                DNS_LABEL.fullmatch(label)
                for label in labels
            ),
            "Invalid DNS hostname",
        )

        require(
            bool(re.search(r"[a-z]", labels[-1])),
            "Ambiguous numeric hostname",
        )

    else:

        require(
            not address.is_loopback
            and not address.is_unspecified
            and not address.is_multicast
            and not address.is_link_local,
            "Unsupported Origin address",
        )

        host = str(address)

        if address.version == 6:

            host = "[" + host + "]"

    if parsed.scheme == "http":

        require(
            allow_http is True,
            "HTTP requires explicit enablement",
        )

        require(
            isinstance(
                address,
                ipaddress.IPv4Address,
            )
            and any(
                address in network
                for network in PRIVATE_IPV4
            ),
            "HTTP requires private IPv4",
        )

    default_port = (
        443 if parsed.scheme == "https" else 80
    )

    suffix = (
        f":{port}"
        if port is not None and port != default_port
        else ""
    )

    return f"{parsed.scheme}://{host}{suffix}"


def validate_config(data):

    check_object(
        data,
        (
            "schema_version",
            "application",
            "gateway",
            "upstream",
            "authentication",
            "logging",
        ),
        "configuration",
    )

    check_constant(
        data["schema_version"], 1, "schema_version"
    )

    application = check_object(
        data["application"],
        ("appname", "title"),
        "application",
    )

    appname = application["appname"]
    title = application["title"]

    require(
        type(appname) is str
        and APPNAME.fullmatch(appname) is not None,
        "Invalid application name",
    )

    require(
        type(title) is str
        and 1 <= len(title) <= 128
        and bool(title.strip())
        and all(
            ord(c) >= 32 and ord(c) != 127
            for c in title
        ),
        "Invalid application title",
    )

    gateway = check_object(
        data["gateway"],
        (
            "enabled",
            "prefix",
            "socket",
            "public_origins",
            "allow_http",
        ),
        "gateway",
    )

    upstream = check_object(
        data["upstream"],
        ("host", "port", "entry", "adapter"),
        "upstream",
    )

    auth = check_object(
        data["authentication"],
        (
            "mode",
            "session_lifetime_seconds",
            "session_idle_seconds",
            "max_sessions",
        ),
        "authentication",
    )

    logging = check_object(
        data["logging"],
        ("debug",),
        "logging",
    )

    for obj, key in (
        (gateway, "enabled"),
        (gateway, "allow_http"),
        (logging, "debug"),
    ):

        check_bool(obj[key], key)

    check_constant(
        gateway["prefix"],
        "/app/" + appname,
        "gateway.prefix",
    )

    check_constant(
        upstream["host"],
        "127.0.0.1",
        "upstream.host",
    )

    check_integer(
        upstream["port"],
        1, 65535,
        "upstream.port",
    )

    adapter = upstream["adapter"]

    require(
        adapter in ("generic", "transmission"),
        "Unsupported adapter",
    )

    check_constant(
        gateway["socket"],
        expected_socket(appname, adapter),
        "gateway.socket",
    )

    entry = upstream["entry"]

    require(
        type(entry) is str
        and 1 <= len(entry) <= 1024
        and entry.startswith("/")
        and not entry.startswith("//")
        and not any(c in entry for c in "\\?#%")
        and all(32 < ord(c) < 127 for c in entry)
        and not any(
            part in (".", "..")
            for part in entry.split("/")
        ),
        "Invalid upstream entry",
    )

    check_constant(
        auth["session_lifetime_seconds"],
        28800,
        "session_lifetime_seconds",
    )

    check_constant(
        auth["session_idle_seconds"],
        1800,
        "session_idle_seconds",
    )

    check_constant(
        auth["max_sessions"],
        128,
        "max_sessions",
    )

    if adapter == "transmission":

        check_constant(
            entry,
            "/transmission/web/",
            "Transmission entry",
        )

        check_constant(
            auth["mode"],
            "basic-session",
            "Transmission authentication",
        )

    else:

        check_constant(
            auth["mode"],
            "none",
            "Generic authentication",
        )

        # Generic proxy authentication has not yet
        # been integrated and reviewed.

        require(
            gateway["enabled"] is False,
            "Generic proxy is not runtime-ready",
        )

    origins = gateway["public_origins"]

    require(
        type(origins) is list
        and len(origins) <= 32,
        "Invalid public_origins",
    )

    normalized = []

    for origin in origins:

        canonical = canonical_origin(
            origin,
            gateway["allow_http"],
        )

        require(
            canonical == origin,
            "Origin is not canonical",
        )

        require(
            canonical not in normalized,
            "Duplicate Origin",
        )

        normalized.append(canonical)

    if gateway["enabled"]:

        require(
            bool(normalized),
            "Enabled proxy requires trusted Origins",
        )

    return data


def runtime_mode(data):

    validate_config(data)

    return (
        "proxy"
        if data["gateway"]["enabled"]
        else "setup"
    )


def main():

    parser = argparse.ArgumentParser(
        description="fnOS Gateway strict configuration validator"
    )

    parser.add_argument("config")

    args = parser.parse_args()

    data = validate_config(
        load_config(args.config)
    )

    print(json.dumps({
        "valid": True,
        "schema_version": data["schema_version"],
        "appname": data["application"]["appname"],
        "adapter": data["upstream"]["adapter"],
        "mode": runtime_mode(data),
    }, indent=4, ensure_ascii=False))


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
            "[FAIL]", str(exc),
            file=sys.stderr,
        )

        sys.exit(1)
