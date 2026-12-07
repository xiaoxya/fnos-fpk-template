#!/usr/bin/env python3

import ipaddress
import json
import os
import sys
import tempfile
import runpy

from pathlib import Path
from urllib.parse import urlsplit
from datetime import datetime


def load_json(path):

    data = json.loads(
        path.read_text(encoding="utf-8")
    )

    if not isinstance(data, dict):
        raise ValueError("Invalid JSON object")

    return data


def validate_origin(origin, allow_http):

    if not isinstance(origin, str) or not origin:
        raise ValueError("Invalid Origin")

    if any(ord(c) <= 32 or ord(c) >= 127 for c in origin):
        raise ValueError("Invalid Origin characters")

    if any(c in origin for c in "\\,?#"):
        raise ValueError("Invalid Origin characters")

    u = urlsplit(origin)

    if (
        not u.hostname
        or u.username is not None
        or u.password is not None
        or u.path
        or u.query
        or u.fragment
    ):
        raise ValueError("Invalid Origin URL")

    if u.port is not None and not 1 <= u.port <= 65535:
        raise ValueError("Invalid Origin port")

    if u.scheme == "https":
        return origin

    if u.scheme != "http" or not allow_http:
        raise ValueError("HTTP requires explicit enablement")

    addr = ipaddress.IPv4Address(u.hostname)

    networks = (
        ipaddress.IPv4Network("10.0.0.0/8"),
        ipaddress.IPv4Network("172.16.0.0/12"),
        ipaddress.IPv4Network("192.168.0.0/16"),
    )

    if not any(addr in network for network in networks):
        raise ValueError("HTTP requires a private LAN address")

    return origin


def bool_value(data, key, default=False):

    value = data.get(key, default)

    if type(value) is not bool:
        raise ValueError("Invalid boolean setting")

    return value


def normalize(data):

    if "schema_version" in data:

        if type(data["schema_version"]) is not int:
            raise ValueError("Invalid schema version")

        if data["schema_version"] != 1:
            raise ValueError("Unsupported schema version")

        application = data["application"]
        gateway = data["gateway"]
        upstream = data["upstream"]
        auth = data["authentication"]
        logging = data["logging"]

        # Do not allow a configuration file to override
        # the package identity or expose other services.

        if application["appname"] != "transmission-ee":
            raise ValueError("Invalid application identity")

        if gateway["prefix"] != "/app/transmission-ee":
            raise ValueError("Invalid gateway prefix")

        if gateway["socket"] != "transmission-gateway.sock":
            raise ValueError("Invalid socket name")

        if upstream["host"] != "127.0.0.1":
            raise ValueError("Invalid upstream host")

        if upstream["entry"] != "/transmission/web/":
            raise ValueError("Invalid upstream entry")

        if upstream["adapter"] != "transmission":
            raise ValueError("Invalid adapter")

        if auth["mode"] != "basic-session":
            raise ValueError("Invalid authentication mode")

        enabled = bool_value(gateway, "enabled")
        allow_http = bool_value(gateway, "allow_http")
        debug = bool_value(logging, "debug")

        origins = gateway.get("public_origins", [])

    else:

        enabled = bool_value(data, "enabled")
        allow_http = bool_value(data, "allow_http")
        debug = bool_value(data, "debug")

        origins = data.get("public_origins")

        if origins is None:
            legacy = data.get("public_origin", "")
            origins = [legacy] if legacy else []

    if not isinstance(origins, list):
        raise ValueError("Invalid public_origins")

    if len(origins) > 32:
        raise ValueError("Too many public origins")

    origins = list(dict.fromkeys(
        validate_origin(origin, allow_http)
        for origin in origins
    ))

    return {
        "enabled": enabled,
        "allow_http": allow_http,
        "public_origins": origins,
        "debug": debug,
    }


def read_runtime_config(path):

    """Read either schema without modifying persistent
    address management metadata.

    Existing configuration writers intentionally retain
    their Schema v1-only normalization contract.
    """

    def unique_pairs(pairs):

        result = {}

        for key, value in pairs:

            if key in result:
                raise ValueError("Duplicate JSON property")

            result[key] = value

        return result

    def reject_constant(value):

        raise ValueError("Invalid JSON constant")

    # Read a bounded document and reject ambiguous JSON
    # before selecting the configuration schema.

    with Path(path).open("rb") as stream:

        payload = stream.read(1024 * 1024 + 1)

    if len(payload) > 1024 * 1024:

        raise ValueError("Gateway configuration too large")

    data = json.loads(
        payload.decode("utf-8"),
        object_pairs_hook=unique_pairs,
        parse_constant=reject_constant,
    )

    if type(data) is not dict:

        raise ValueError("Invalid Gateway configuration")

    if "schema_version" not in data:

        return normalize(data)

    version = data["schema_version"]

    if type(version) is not int:

        raise ValueError("Invalid schema version")

    if version == 1:

        # Preserve the established v1 runtime contract.

        return normalize(data)

    if version != 2:

        raise ValueError("Unsupported schema version")

    base = Path(__file__).resolve().parent

    compat = runpy.run_path(
        str(base / "config-compat.py")
    )

    runtime = compat["runtime_projection"](data)

    # Retain Transmission-specific application identity,
    # socket, authentication and upstream restrictions.

    return normalize(runtime)


def rpc_port(settings):

    port = settings.get("rpc-port")

    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("Invalid RPC port")

    if settings.get("rpc-authentication-required") is not True:
        raise ValueError("RPC authentication must remain enabled")

    return port


def to_standard(cfg, port):

    return {
        "schema_version": 1,
        "application": {
            "appname": "transmission-ee",
            "title": "Transmission EE",
        },
        "gateway": {
            "enabled": cfg["enabled"],
            "prefix": "/app/transmission-ee",
            "socket": "transmission-gateway.sock",
            "public_origins": cfg["public_origins"],
            "allow_http": cfg["allow_http"],
        },
        "upstream": {
            "host": "127.0.0.1",
            "port": port,
            "entry": "/transmission/web/",
            "adapter": "transmission",
        },
        "authentication": {
            "mode": "basic-session",
            "session_lifetime_seconds": 28800,
            "session_idle_seconds": 1800,
            "max_sessions": 128,
        },
        "logging": {
            "debug": cfg["debug"],
        },
    }


def atomic_write(path, data):

    path = Path(path)

    if path.name == "gateway.json":

        if path.is_symlink():

            raise ValueError(
                "Unsafe Gateway configuration path"
            )

        if path.exists():

            current = load_json(path)

            if (
                "schema_version" in current
                and (
                    type(current["schema_version"]) is not int
                    or current["schema_version"] != 1
                )
            ):

                raise ValueError(
                    "Legacy writer cannot overwrite "
                    "this Gateway schema"
                )

        if data.get("schema_version", 1) != 1:

            raise ValueError(
                "Legacy writer supports Schema v1 only"
            )

    fd, tmp = tempfile.mkstemp(
        prefix=".gateway-config-",
        dir=path.parent,
    )

    try:

        with os.fdopen(fd, "w") as f:

            json.dump(
                data, f,
                ensure_ascii=False,
                indent=4,
            )

            f.write("\n")
            f.flush()
            os.fsync(f.fileno())

        os.chmod(tmp, 0o600)

        os.replace(tmp, path)

        dfd = os.open(
            path.parent,
            os.O_RDONLY | os.O_DIRECTORY,
        )

        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)

    finally:

        if os.path.exists(tmp):
            os.unlink(tmp)


def setup_output(debug=False):

    print("setup")
    print("-")
    print("0")
    print("false")
    print("true" if debug else "false")


def main():

    root = Path(os.environ["TRIM_PKGVAR"])

    config = root / "config/gateway.json"
    settings = root / "config/settings.json"

    migrate = sys.argv[1:] == ["--migrate"]

    if sys.argv[1:] and not migrate:
        raise ValueError("Unsupported argument")

    if migrate:

        if os.geteuid() == 0:
            raise ValueError(
                "Run migration as the application user"
            )

        old = load_json(config)

        if old.get("schema_version") == 1:
            normalize(old)
            print("[OK] Configuration already migrated")
            return

        cfg = normalize(old)
        port = rpc_port(load_json(settings))

        if cfg["enabled"] and not cfg["public_origins"]:
            raise ValueError("No trusted origins configured")

        backup = config.with_name(
            "gateway-legacy-"
            + datetime.now().strftime("%Y%m%d-%H%M%S-%f")
            + ".json"
        )

        atomic_write(backup, old)
        atomic_write(config, to_standard(cfg, port))

        print("[OK] Legacy configuration migrated")
        print("[OK] Backup:", backup)
        return

    if not config.is_file():

        setup_output()
        return

    try:

        cfg = read_runtime_config(config)

        if not cfg["enabled"] or not cfg["public_origins"]:

            setup_output(debug=cfg["debug"])
            return

        port = rpc_port(load_json(settings))

    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
    ):

        # Never start a proxy using invalid configuration.

        print(
            "[WARN] Invalid gateway configuration; using setup mode",
            file=sys.stderr,
        )

        setup_output()
        return

    print("enabled")
    print(",".join(cfg["public_origins"]))
    print(port)
    print("true" if cfg["allow_http"] else "false")
    print("true" if cfg["debug"] else "false")


if __name__ == "__main__":

    try:
        main()

    except Exception as exc:

        print(
            "[ERROR] Gateway configuration operation failed:",
            type(exc).__name__,
            file=sys.stderr,
        )

        sys.exit(1)
