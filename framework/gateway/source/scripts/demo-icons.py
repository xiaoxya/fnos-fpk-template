#!/usr/bin/env python3

import struct
import sys
import zlib

from pathlib import Path


def chunk(kind, data):

    return (
        struct.pack(">I", len(data))
        + kind
        + data
        + struct.pack(
            ">I",
            zlib.crc32(kind + data) & 0xffffffff,
        )
    )


def create_icon(size, target):

    raw = bytearray()

    for y in range(size):

        raw.append(0)

        for x in range(size):

            u = (x + 0.5) / size
            v = (y + 0.5) / size

            r = 0.18

            cx = min(max(u, r), 1-r)
            cy = min(max(v, r), 1-r)

            if (u-cx)**2 + (v-cy)**2 > r*r:

                color = (0, 0, 0, 0)

            else:

                color = (
                    14,
                    95 + int(v * 60),
                    110 + int(v * 40),
                    255,
                )

                # Horizontal network connections.

                if (
                    0.25 < u < 0.75
                    and abs(v - 0.5) < 0.025
                ):
                    color = (220, 255, 245, 255)

                # Three independent network nodes.

                for nx in (0.25, 0.5, 0.75):

                    if (
                        (u-nx)**2
                        + (v-0.5)**2
                        < 0.085**2
                    ):

                        color = (255, 255, 255, 255)

            raw.extend(color)

    png = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(
            b"IHDR",
            struct.pack(
                ">IIBBBBB",
                size, size, 8, 6, 0, 0, 0,
            ),
        )
        + chunk(
            b"IDAT", zlib.compress(raw, 9)
        )
        + chunk(b"IEND", b"")
    )

    target.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    target.write_bytes(png)

    print("[OK] Icon:", target.name)


root = Path(sys.argv[1])

for size in (32, 48, 64, 72, 96, 128, 144, 256):

    create_icon(
        size,
        root / f"app/ui/images/icon_{size}.png",
    )

create_icon(64, root / "ICON.PNG")
create_icon(256, root / "ICON_256.PNG")
