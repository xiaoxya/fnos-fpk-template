#!/usr/bin/env python3

import ipaddress
import json
import re
import subprocess


PRIVATE_NETWORKS = (
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
)

EXCLUDED_NAMES = re.compile(
    r"^(lo$|docker|veth|virbr|"
    r"cni|flannel|cali|podman|"
    r"tun|tap|wg|tailscale|zt|"
    r"br-[0-9a-f]{12}$)",
    re.IGNORECASE,
)

EXCLUDED_KINDS = {
    "veth",
    "tun",
    "wireguard",
    "dummy",
    "vxlan",
    "geneve",
    "ipip",
    "sit",
    "gre",
    "gretap",
    "macvlan",
    "ipvlan",
}


def private_ipv4(value):

    try:
        ip = ipaddress.IPv4Address(value)
    except ValueError:
        return False

    return any(
        ip in network
        for network in PRIVATE_NETWORKS
    )


def read_ip_json(*args):

    result = subprocess.run(
        ["ip", "-j", *args],
        capture_output=True,
        text=True,
        timeout=5,
        check=True,
    )

    data = json.loads(result.stdout)

    if not isinstance(data, list):
        raise ValueError("Invalid network response")

    return data


def detect(interfaces, routes):

    candidates = []

    route_devices = {
        route.get("dev")
        for route in routes
        if route.get("dev")
        and route.get("type", "unicast") == "unicast"
    }

    for interface in interfaces:

        name = interface.get("ifname", "")

        if not name or EXCLUDED_NAMES.search(name):
            continue

        if "UP" not in interface.get("flags", []):
            continue

        kind = interface.get(
            "linkinfo", {}
        ).get("info_kind", "")

        if kind in EXCLUDED_KINDS:
            continue

        if interface.get("operstate") in (
            "DOWN", "LOWERLAYERDOWN"
        ):
            continue

        for addr in interface.get("addr_info", []):

            if addr.get("scope") != "global":
                continue

            if addr.get("tentative") or addr.get("dadfailed"):
                continue

            if addr.get("deprecated"):
                continue

            value = addr.get("local", "")

            try:
                ip = ipaddress.ip_address(value)
            except ValueError:
                continue

            if (
                ip.is_loopback
                or ip.is_link_local
                or ip.is_multicast
                or ip.is_unspecified
            ):
                continue

            if ip.version == 4 and not private_ipv4(value):
                continue

            candidates.append({
                "interface": name,
                "address": str(ip),
                "family": ip.version,
                "default_route": name in route_devices,
            })

    # Deduplicate addresses while preserving interface details.
    unique = {}

    for candidate in candidates:

        key = (
            candidate["interface"],
            candidate["address"],
        )

        unique[key] = candidate

    candidates = sorted(
        unique.values(),
        key=lambda item: (
            not item["default_route"],
            item["family"],
            item["interface"],
            item["address"],
        ),
    )

    ipv4 = [
        c for c in candidates
        if c["family"] == 4
    ]

    preferred = [
        c for c in ipv4
        if c["default_route"]
    ]

    selected = None
    reason = "no_candidate"

    # Never guess between multiple usable addresses.
    if len(preferred) == 1:

        selected = preferred[0]["address"]
        reason = "unique_default_route_address"

    elif len(preferred) > 1:

        reason = "multiple_default_route_addresses"

    elif len(ipv4) == 1:

        selected = ipv4[0]["address"]
        reason = "unique_lan_address"

    elif len(ipv4) > 1:

        reason = "multiple_lan_addresses"

    return {
        "selected": selected,
        "reason": reason,
        "candidates": candidates,
    }


def discover():

    try:

        interfaces = read_ip_json(
            "-details", "address", "show"
        )

        routes = read_ip_json(
            "-4", "route", "show", "default"
        )

        return detect(interfaces, routes)

    except (
        OSError,
        ValueError,
        subprocess.SubprocessError,
    ):

        return {
            "selected": None,
            "reason": "discovery_unavailable",
            "candidates": [],
        }


if __name__ == "__main__":

    print(json.dumps(
        discover(),
        ensure_ascii=False,
        indent=4,
    ))
