#!/usr/bin/env python3

import runpy
from pathlib import Path

root = Path(__file__).resolve().parents[1]

module = runpy.run_path(
    str(root / "templates/network-discovery.py")
)

detect = module["detect"]


def interface(name, address, kind="", up=True):

    return {
        "ifname": name,
        "flags": ["UP"] if up else [],
        "operstate": "UP" if up else "DOWN",
        "linkinfo": {
            "info_kind": kind,
        },
        "addr_info": [
            {
                "family": "inet",
                "local": address,
                "scope": "global",
            }
        ],
    }


def check(name, interfaces, routes, expected):

    result = detect(interfaces, routes)

    assert result["selected"] == expected, (
        name,
        result,
    )

    print("[OK]", name)


check(
    "Single physical interface",
    [interface("eth0", "192.168.1.20")],
    [],
    "192.168.1.20",
)

check(
    "Default route interface",
    [
        interface("eth0", "192.168.1.20"),
        interface("eth1", "10.0.0.20"),
    ],
    [{"dev": "eth1"}],
    "10.0.0.20",
)

check(
    "Docker interface excluded",
    [
        interface("eth0", "192.168.1.20"),
        interface("docker0", "172.17.0.1", "bridge"),
    ],
    [],
    "192.168.1.20",
)

check(
    "Container bridge excluded",
    [
        interface("eth0", "192.168.1.20"),
        interface(
            "br-0123456789ab",
            "172.18.0.1",
            "bridge",
        ),
    ],
    [],
    "192.168.1.20",
)

check(
    "Physical bridge supported",
    [
        interface(
            "br0",
            "192.168.1.20",
            "bridge",
        ),
    ],
    [{"dev": "br0"}],
    "192.168.1.20",
)

check(
    "Bond interface supported",
    [
        interface(
            "bond0",
            "192.168.1.20",
            "bond",
        ),
    ],
    [{"dev": "bond0"}],
    "192.168.1.20",
)

check(
    "VLAN interface supported",
    [
        interface(
            "eth0.100",
            "10.100.0.20",
            "vlan",
        ),
    ],
    [{"dev": "eth0.100"}],
    "10.100.0.20",
)

check(
    "Down interface excluded",
    [
        interface(
            "eth0", "192.168.1.20", up=False
        ),
    ],
    [],
    None,
)

check(
    "Tunnel excluded",
    [
        interface("tun0", "10.8.0.2", "tun"),
    ],
    [{"dev": "tun0"}],
    None,
)

check(
    "Multiple interfaces without default route",
    [
        interface("eth0", "192.168.1.20"),
        interface("eth1", "10.0.0.20"),
    ],
    [],
    None,
)

check(
    "Multiple default route candidates",
    [
        interface("eth0", "192.168.1.20"),
        interface("eth1", "10.0.0.20"),
    ],
    [
        {"dev": "eth0"},
        {"dev": "eth1"},
    ],
    None,
)

check(
    "Public IPv4 not automatically trusted",
    [
        interface("eth0", "203.0.113.20"),
    ],
    [{"dev": "eth0"}],
    None,
)

check(
    "No available interfaces",
    [],
    [],
    None,
)

print()
print("[OK] All network discovery tests passed")
