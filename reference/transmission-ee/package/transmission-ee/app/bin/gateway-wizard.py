#!/usr/bin/env python3

import ipaddress
import json
import os
import runpy
import sys

from pathlib import Path
from urllib.parse import urlsplit


os.umask(0o077)

BASE = Path(__file__).resolve().parent

reader = runpy.run_path(
    str(BASE / "gateway-config.py")
)

network = runpy.run_path(
    str(BASE / "network-discovery.py")
)

normalize = reader["normalize"]
to_standard = reader["to_standard"]
atomic_write = reader["atomic_write"]
load_json = reader["load_json"]
rpc_port = reader["rpc_port"]


def env(name, default=""):

    return os.environ.get(
        name, default
    ).strip()


def parse_port(value):

    if not value.isascii() or not value.isdigit():
        raise ValueError("Invalid gateway port")

    port = int(value)

    if not 1 <= port <= 65535:
        raise ValueError("Invalid gateway port")

    return port


def parse_switch(name, default="disabled"):

    value = env(name, default)

    if value not in ("enabled", "disabled"):
        raise ValueError("Invalid gateway switch")

    return value == "enabled"


def canonical_https(value):

    parsed = urlsplit(value)

    if parsed.scheme != "https":
        raise ValueError("Custom origin must use HTTPS")

    if (
        not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path not in ("", "/")
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("Invalid HTTPS origin")

    if any(
        ord(c) <= 32 or ord(c) >= 127
        for c in value
    ):
        raise ValueError("Invalid HTTPS origin")

    if any(c in value for c in "\\,?#"):
        raise ValueError("Invalid HTTPS origin")

    host = parsed.hostname.lower()
    port = parsed.port

    if port is not None and not 1 <= port <= 65535:
        raise ValueError("Invalid HTTPS port")

    if ":" in host:
        host = "[" + str(
            ipaddress.IPv6Address(host)
        ) + "]"

    suffix = (
        f":{port}"
        if port is not None and port != 443
        else ""
    )

    return f"https://{host}{suffix}"


def make_origin(scheme, address, port):

    ip = ipaddress.ip_address(address)

    host = str(ip)

    if ip.version == 6:
        host = f"[{host}]"

    default = 443 if scheme == "https" else 80

    suffix = (
        "" if port == default
        else f":{port}"
    )

    return f"{scheme}://{host}{suffix}"


def build_config(discover=None):

    mode = env("wizard_gateway_mode", "auto")

    if mode not in ("auto", "manual", "skip"):
        raise ValueError("Invalid gateway mode")

    if mode == "skip":

        return {
            "enabled": False,
            "allow_http": False,
            "public_origins": [],
            "debug": False,
        }

    allow_http = parse_switch(
        "wizard_gateway_http"
    )

    debug = parse_switch(
        "wizard_gateway_debug"
    )

    https_port = parse_port(
        env("wizard_gateway_https_port") or "5667"
    )

    http_port = (
        parse_port(
            env("wizard_gateway_http_port") or "5666"
        )
        if allow_http else 5666
    )

    address = env("wizard_gateway_ip")

    if not address and mode == "auto":

        detector = discover or network["discover"]

        result = detector()

        address = result.get("selected") or ""

    if mode == "manual" and not address:

        raise ValueError("Manual mode requires NAS IP")

    origins = []

    if address:

        ip = ipaddress.ip_address(address)

        if (
            ip.is_loopback
            or ip.is_multicast
            or ip.is_link_local
            or ip.is_unspecified
        ):
            raise ValueError("Invalid NAS address")

        origins.append(
            make_origin("https", address, https_port)
        )

        if allow_http:

            if not network["private_ipv4"](address):
                raise ValueError(
                    "HTTP requires private IPv4"
                )

            origins.append(
                make_origin("http", address, http_port)
            )

    for value in env(
        "wizard_gateway_origins"
    ).split(","):

        value = value.strip()

        if value:

            origins.append(
                canonical_https(value)
            )

    origins = list(dict.fromkeys(origins))

    cfg = normalize({
        "enabled": bool(origins),
        "allow_http": allow_http,
        "public_origins": origins,
        "debug": debug,
    })

    return cfg


def main():

    root = Path(os.environ["TRIM_PKGVAR"])

    config = root / "config/gateway.json"
    settings = root / "config/settings.json"

    args = sys.argv[1:]

    if args not in (
        ["validate-install"],
        ["install"],
    ):
        raise ValueError("Invalid wizard operation")

    # Never overwrite configuration from an earlier
    # installation or an application upgrade.

    if config.exists():

        print("[OK] Existing Gateway configuration retained")
        return

    cfg = build_config()

    if args == ["validate-install"]:

        print("[OK] Gateway wizard input validated")
        return

    port = rpc_port(load_json(settings))

    config.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    atomic_write(
        config,
        to_standard(cfg, port),
    )

    if cfg["enabled"]:

        print("[OK] Gateway configuration initialized")

    else:

        print("[INFO] Gateway will start in Setup Mode")


if __name__ == "__main__":

    try:

        main()

    except Exception as exc:

        message = (
            "Gateway配置失败: "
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
                Path(logfile).write_text(
                    message + "\n"
                )
            except OSError:
                pass

        sys.exit(1)
