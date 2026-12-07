#!/usr/bin/env python3

import ipaddress
import json
import os
import re
import runpy
import sys

from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

os.umask(0o077)

BASE = Path(__file__).resolve().parent

wizard = runpy.run_path(
    str(BASE / "gateway-wizard.py")
)

reader = wizard["reader"]
network = wizard["network"]

normalize = reader["normalize"]
to_standard = reader["to_standard"]
atomic_write = reader["atomic_write"]
load_json = reader["load_json"]
rpc_port = reader["rpc_port"]

parse_port = wizard["parse_port"]
make_origin = wizard["make_origin"]
canonical_https = wizard["canonical_https"]


def env(name, default=""):
    return os.environ.get(name, default).strip()


def empty_config():
    return {
        "enabled": False,
        "allow_http": False,
        "public_origins": [],
        "debug": False,
    }


def read_current(path):

    if not path.exists():
        return None, empty_config()

    raw = load_json(path)

    return raw, normalize(raw)


def switch(name, previous):

    value = env(name, "keep") or "keep"

    if value == "keep":
        return previous

    if value == "enabled":
        return True

    if value == "disabled":
        return False

    raise ValueError("无效的开关配置")


def local_origin(origin):

    parsed = urlsplit(origin)

    return network["private_ipv4"](
        parsed.hostname or ""
    )


def previous_port(origins, scheme, default):

    ports = set()

    for origin in origins:

        parsed = urlsplit(origin)

        if (
            parsed.scheme == scheme
            and local_origin(origin)
        ):
            ports.add(
                parsed.port or (
                    443 if scheme == "https" else 80
                )
            )

    if len(ports) > 1:
        raise ValueError(
            "存在多个原有管理端口，请明确填写端口"
        )

    return next(iter(ports), default)


def validate_custom_origin(value):

    origin = canonical_https(value)

    host = urlsplit(origin).hostname

    try:
        addr = ipaddress.ip_address(host)
    except ValueError:

        labels = host.rstrip(".").split(".")

        if not all(
            re.fullmatch(
                r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?",
                label
            )
            for label in labels
        ):
            raise ValueError("无效的HTTPS域名")

        if not re.search(r"[a-z]", labels[-1]):
            raise ValueError("无效的HTTPS域名")

    else:

        if (
            addr.is_loopback
            or addr.is_unspecified
            or addr.is_multicast
            or addr.is_link_local
        ):
            raise ValueError("无效的HTTPS地址")

        if "%" in host:
            raise ValueError("不支持带区域标识的IPv6地址")

    return origin


def custom_origins(value):

    origins = []

    for item in re.split(r"[,\r\n]+", value):

        item = item.strip()

        if item:
            origins.append(
                validate_custom_origin(item)
            )

    return list(dict.fromkeys(origins))


def build_config(old, discover=None):

    """Apply explicit Gateway changes without resetting
    unrelated runtime or address configuration.
    """

    mode = env(
        "wizard_gateway_mode", "keep"
    ) or "keep"

    if mode not in (
        "keep", "auto", "manual",
        "disable", "enable",
    ):
        raise ValueError("无效的网关配置模式")

    result = dict(old)

    origins = list(old["public_origins"])

    result["debug"] = switch(
        "wizard_gateway_debug",
        old["debug"],
    )

    allow_http = switch(
        "wizard_gateway_http",
        old["allow_http"],
    )

    https_input = env(
        "wizard_gateway_https_port"
    )

    http_input = env(
        "wizard_gateway_http_port"
    )

    # Explicit inputs must be validated even when
    # the Gateway mode remains unchanged.

    https_port = (
        parse_port(https_input)
        if https_input else None
    )

    http_port = (
        parse_port(http_input)
        if http_input else None
    )

    domain_mode = env(
        "wizard_gateway_domain_mode", "keep"
    ) or "keep"

    if domain_mode not in (
        "keep", "append", "replace", "clear"
    ):
        raise ValueError("无效的自定义地址管理模式")

    additions = []

    if domain_mode in ("append", "replace"):

        additions = custom_origins(
            env("wizard_gateway_origins")
        )

        if not additions:
            raise ValueError(
                "请填写自定义HTTPS地址，或使用清除模式"
            )

        # Schema v1 cannot persist the distinction
        # between custom private IPs and LAN addresses.

        if any(local_origin(x) for x in additions):

            raise ValueError(
                "当前版本无法区分自定义私有IPv4与NAS地址，"
                "请使用HTTPS域名或其他明确的HTTPS地址"
            )

    lan = [
        origin for origin in origins
        if local_origin(origin)
    ]

    lan_hosts = {
        urlsplit(origin).hostname
        for origin in lan
    }

    lan_https = [
        origin for origin in lan
        if urlsplit(origin).scheme == "https"
    ]

    lan_http = [
        origin for origin in lan
        if urlsplit(origin).scheme == "http"
    ]

    address_change = mode in ("auto", "manual")

    lan_change = (
        address_change
        or https_port is not None
        or http_port is not None
        or allow_http != old["allow_http"]
    )

    # Removing or rebuilding existing addresses
    # must not guess which private IP belongs to NAS.

    destructive = (
        address_change
        or https_port is not None
        or http_port is not None
        or domain_mode in ("replace", "clear")
        or (
            allow_http
            and not old["allow_http"]
        )
    )

    if destructive and len(lan_hosts) > 1:

        raise ValueError(
            "存在多个私有IPv4地址，无法安全区分NAS地址"
        )

    if domain_mode in ("replace", "clear"):

        if len(lan_https) > 1 or len(lan_http) > 1:

            raise ValueError(
                "存在多个局域网访问地址，"
                "无法安全执行域名替换或清空"
            )

    if mode == "enable":

        result["enabled"] = True

    elif mode == "disable":

        result["enabled"] = False

    elif address_change:

        result["enabled"] = True

    if http_port is not None and not allow_http:

        raise ValueError(
            "请先启用HTTP访问，再修改HTTP端口"
        )

    if address_change:

        address = env("wizard_gateway_ip")

        if not address and mode == "auto":

            detector = discover or network["discover"]

            address = detector().get("selected") or ""

            if not address:
                raise ValueError(
                    "无法唯一确定NAS地址，请手动配置"
                )

        if not address:
            raise ValueError("请填写NAS地址")

        ip = ipaddress.ip_address(address)

        if (
            ip.is_loopback
            or ip.is_multicast
            or ip.is_link_local
            or ip.is_unspecified
            or "%" in address
        ):
            raise ValueError("无效的NAS地址")

        if https_port is None:

            https_port = previous_port(
                origins, "https", 5667
            )

        new_lan = [
            make_origin(
                "https", str(ip), https_port
            )
        ]

        if allow_http:

            if not network["private_ipv4"](address):

                raise ValueError(
                    "HTTP仅允许私有IPv4地址"
                )

            if http_port is None:

                http_port = previous_port(
                    origins, "http", 5666
                )

            new_lan.append(
                make_origin(
                    "http", str(ip), http_port
                )
            )

        # A public IPv4 or IPv6 manual address is
        # explicitly selected for this operation.
        # Schema v1 cannot remember its provenance.

        preserved = [
            origin for origin in origins
            if not local_origin(origin)
        ]

        if domain_mode in ("replace", "clear"):

            preserved = []

        origins = new_lan + preserved

    else:

        # Do not rebuild existing addresses for
        # Debug-only or mode-only requests.

        host = next(iter(lan_hosts), None)

        if https_port is not None:

            if not host or not lan_https:

                raise ValueError(
                    "无法确定局域网HTTPS地址，"
                    "请使用自动或手动地址配置"
                )

            if len(lan_https) != 1:

                raise ValueError(
                    "存在多个HTTPS地址，无法安全修改端口"
                )

            replacement = make_origin(
                "https", host, https_port
            )

            origins = [
                replacement
                if origin == lan_https[0]
                else origin
                for origin in origins
            ]

        if not allow_http:

            origins = [
                origin for origin in origins
                if urlsplit(origin).scheme != "http"
            ]

        elif (
            http_port is not None
            or not old["allow_http"]
        ):

            if not host:

                raise ValueError(
                    "启用HTTP需要明确的私有IPv4地址"
                )

            if len(lan_http) > 1:

                raise ValueError(
                    "存在多个HTTP地址，无法安全修改端口"
                )

            port = (
                http_port
                if http_port is not None
                else previous_port(
                    origins, "http", 5666
                )
            )

            target = make_origin(
                "http", host, port
            )

            if lan_http:

                origins = [
                    target
                    if origin == lan_http[0]
                    else origin
                    for origin in origins
                ]

            else:

                origins.append(target)

        if domain_mode in ("replace", "clear"):

            origins = [
                origin for origin in origins
                if local_origin(origin)
            ]

    if domain_mode in ("append", "replace"):

        origins.extend(additions)

    result["allow_http"] = allow_http

    result["public_origins"] = list(
        dict.fromkeys(origins)
    )

    if result["enabled"] and not result["public_origins"]:

        raise ValueError(
            "启用网关至少需要一个有效访问地址"
        )

    return normalize(result)


def create_plan(path, port, discover=None):

    raw, old = read_current(path)

    new = build_config(old, discover)

    changed = old != new

    migration = (
        raw is not None
        and raw.get("schema_version") != 1
    )

    target = to_standard(new, port)

    # A missing configuration with keep mode is
    # intentionally left untouched.

    missing_unchanged = (
        raw is None and not changed
    )

    write_required = (
        not missing_unchanged
        and raw != target
    )

    return {
        "changed": changed,
        "migration_required": migration,
        "write_required": write_required,
        "restart_required": (
            old["enabled"] != new["enabled"]
            or old["debug"] != new["debug"]
            or (
                (old["enabled"] or new["enabled"])
                and changed
            )
        ),
        "target": target,
    }


def save_config(path, target):

    path.parent.mkdir(
        parents=True, exist_ok=True
    )

    if path.exists():

        raw = load_json(path)

        stamp = datetime.now().strftime(
            "%Y%m%d-%H%M%S-%f"
        )

        backup = path.with_name(
            f"gateway-backup-{stamp}.json"
        )

        atomic_write(backup, raw)

        print(
            "[OK] 已备份原有网关配置",
            file=sys.stderr,
        )

    atomic_write(path, target)

    # Retain the ten newest routine configuration backups.
    # Never remove transaction recovery directories.

    try:

        backups = sorted(
            (
                item
                for item in path.parent.glob(
                    "gateway-backup-*.json"
                )
                if item.is_file()
                and not item.is_symlink()
            ),
            key=lambda item: item.name,
            reverse=True,
        )

        for expired in backups[10:]:
            expired.unlink()

    except OSError:

        print(
            "[WARN] Gateway backup cleanup failed",
            file=sys.stderr,
        )



def main():

    root = Path(
        os.environ["TRIM_PKGVAR"]
    )

    path = root / "config/gateway.json"
    settings = root / "config/settings.json"

    if len(sys.argv) != 2:
        raise ValueError("缺少配置操作参数")

    operation = sys.argv[1]

    if operation not in (
        "validate-config",
        "plan",
        "apply",
        "migrate",
        "status",
    ):
        raise ValueError("无效的配置操作")

    if operation == "status":

        raw, current = read_current(path)

        print(json.dumps({
            "exists": raw is not None,
            "configuration": current,
        }, ensure_ascii=False, indent=4))

        return

    port = rpc_port(load_json(settings))

    if operation == "migrate":

        if os.geteuid() == 0:
            raise ValueError(
                "请使用应用运行用户迁移配置"
            )

        raw, current = read_current(path)

        if raw is None:
            print("[INFO] 没有需要迁移的配置")
            return

        if raw.get("schema_version") == 1:
            print("[OK] 已是Schema v1")
            return

        save_config(
            path,
            to_standard(current, port),
        )

        print("[OK] 旧版网关配置迁移完成")

        return

    plan = create_plan(path, port)

    if operation == "validate-config":

        print("[OK] Gateway配置验证通过")

        return

    if operation == "plan":

        print(json.dumps(
            plan,
            ensure_ascii=False,
            indent=4,
        ))

        return

    if operation == "apply":

        if os.geteuid() == 0:
            raise ValueError(
                "请使用应用运行用户修改配置"
            )

        if plan["write_required"]:

            save_config(
                path,
                plan["target"],
            )

            print("[OK] Gateway配置已写入")

        else:

            print("[OK] Gateway配置无变化")


if __name__ == "__main__":

    try:

        main()

    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
    ) as exc:

        message = "Gateway配置操作失败"

        if isinstance(exc, ValueError):
            message += ": " + str(exc)[:200]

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
