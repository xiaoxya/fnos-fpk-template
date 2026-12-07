#!/usr/bin/env python3

import sys
import io
import tarfile
import gzip
import hashlib
import struct

from pathlib import Path

if len(sys.argv) != 3:
    print("Usage: compare-fpk.py A.fpk B.fpk")
    sys.exit(2)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def gzip_info(data):
    if data[:2] != b"\x1f\x8b":
        return None

    return {
        "flags": data[3],
        "mtime": struct.unpack("<I", data[4:8])[0],
        "xfl": data[8],
        "os": data[9]
    }


def scan(data):
    result = {}
    order = []
    payloads = {}

    with tarfile.open(
        fileobj=io.BytesIO(data),
        mode="r:*"
    ) as archive:

        for member in archive:

            name = member.name
            order.append(name)

            if name in result:
                raise RuntimeError(
                    f"Duplicate archive member: {name}"
                )

            info = {
                "type": member.type,
                "mode": oct(member.mode),
                "uid": member.uid,
                "gid": member.gid,
                "uname": member.uname,
                "gname": member.gname,
                "mtime": member.mtime,
                "size": member.size,
                "linkname": member.linkname,
                "pax": member.pax_headers
            }

            if member.isfile():

                content = archive.extractfile(member).read()

                info["sha256"] = digest(content)

                if Path(name).name in (
                    "manifest",
                    "app.tgz"
                ):
                    payloads[Path(name).name] = content

            result[name] = info

    return result, order, payloads


def compare(title, a, b):

    print(f"\n===== {title} =====")

    aa, order_a, payload_a = scan(a)
    bb, order_b, payload_b = scan(b)

    print("Gzip A:", gzip_info(a))
    print("Gzip B:", gzip_info(b))

    if order_a == order_b:
        print("[OK] 归档顺序一致")
    else:
        print("[DIFF] 归档顺序不同")

    counters = {}

    for name in sorted(set(aa) | set(bb)):

        if name not in aa:
            print("[ADDED]", name)
            continue

        if name not in bb:
            print("[REMOVED]", name)
            continue

        changed = []

        for key in sorted(set(aa[name]) | set(bb[name])):

            va = aa[name].get(key)
            vb = bb[name].get(key)

            if va != vb:

                changed.append(key)

                counters[key] = counters.get(key, 0) + 1

                if key != "sha256":
                    print(
                        f"[DIFF] {name}: "
                        f"{key}: {va} -> {vb}"
                    )
                else:
                    print(f"[CONTENT] {name}")

        if changed:
            continue

    print("\n===== 差异字段汇总 =====")

    if not counters:
        print("[OK] 所有共同成员的内容及元数据一致")

    for key, count in sorted(counters.items()):
        print(f"{key:20} {count}")

    return payload_a, payload_b


a = Path(sys.argv[1]).read_bytes()
b = Path(sys.argv[2]).read_bytes()

print("FPK A:", digest(a))
print("FPK B:", digest(b))

pa, pb = compare("FPK 外层归档", a, b)

if "manifest" in pa and "manifest" in pb:

    import difflib

    print("\n===== Manifest 差异 =====")

    print("".join(difflib.unified_diff(
        pa["manifest"].decode().splitlines(True),
        pb["manifest"].decode().splitlines(True),
        fromfile="manifest-A",
        tofile="manifest-B"
    )) or "[OK] Manifest一致")

if "app.tgz" in pa and "app.tgz" in pb:

    compare(
        "app.tgz 内层归档",
        pa["app.tgz"],
        pb["app.tgz"]
    )

    print("\n===== app.tgz 压缩前内容 =====")

    raw_a = gzip.decompress(pa["app.tgz"])
    raw_b = gzip.decompress(pb["app.tgz"])

    if raw_a == raw_b:
        print("[OK] 内层未压缩tar字节一致")
    else:
        print("[DIFF] 内层未压缩tar存在差异")

print("\n===== FPK分析完成 =====")
