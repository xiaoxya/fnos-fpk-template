#!/usr/bin/env python3

import hashlib
import sys
from pathlib import Path

if len(sys.argv) != 3:
    print("Usage: compare-builds.py OLD_PROJECT NEW_PROJECT")
    sys.exit(2)

def sha256(path):
    digest = hashlib.sha256()

    with path.open("rb") as f:
        for data in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(data)

    return digest.hexdigest()

def scan(root):
    base = (
        Path(root)
        / "package"
        / "transmission-ee"
        / "app"
    )

    if not base.is_dir():
        raise SystemExit(f"目录不存在: {base}")

    result = {}

    for path in sorted(base.rglob("*")):
        name = str(path.relative_to(base))

        if path.is_symlink():
            result[name] = ("symlink", str(path.readlink()))

        elif path.is_file():
            result[name] = ("file", sha256(path))

    return result

old = scan(sys.argv[1])
new = scan(sys.argv[2])

categories = {}

for name in sorted(set(old) | set(new)):

    category = name.split("/", 1)[0]

    stats = categories.setdefault(category, {
        "same": 0,
        "changed": 0,
        "added": 0,
        "removed": 0
    })

    if name not in old:
        print("[ADDED]  ", name)
        stats["added"] += 1

    elif name not in new:
        print("[REMOVED]", name)
        stats["removed"] += 1

    elif old[name] != new[name]:
        print("[CHANGED]", name)
        stats["changed"] += 1

    else:
        stats["same"] += 1

print("\n===== 构建产物对比汇总 =====")

print(
    f'{"目录":15}'
    f'{"一致":>8}'
    f'{"变化":>8}'
    f'{"新增":>8}'
    f'{"移除":>8}'
)

different = 0

for category, stats in sorted(categories.items()):

    print(
        f'{category:15}'
        f'{stats["same"]:8}'
        f'{stats["changed"]:8}'
        f'{stats["added"]:8}'
        f'{stats["removed"]:8}'
    )

    different += (
        stats["changed"]
        + stats["added"]
        + stats["removed"]
    )

if different:
    print(f"\n[DIFF] 共发现 {different} 个文件差异")
    sys.exit(1)

print("\n[OK] 应用文件内容完全一致")
