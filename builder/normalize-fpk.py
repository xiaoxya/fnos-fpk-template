#!/usr/bin/env python3

import argparse
import copy
import gzip
import hashlib
import io
import os
import re
import tarfile
import tempfile

from pathlib import Path


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def md5(data):
    return hashlib.md5(data).hexdigest()


def fail(message):
    raise RuntimeError(message)


def read_archive(data):

    members = []
    names = set()

    with tarfile.open(
        fileobj=io.BytesIO(data),
        mode="r:*"
    ) as archive:

        for member in archive:

            name = member.name

            if name in names:
                fail(f"重复归档成员: {name}")

            names.add(name)

            path = Path(name)

            if path.is_absolute() or ".." in path.parts:
                fail(f"不安全的归档路径: {name}")

            if not (
                member.isfile()
                or member.isdir()
                or member.issym()
                or member.islnk()
            ):
                fail(f"不支持的归档成员类型: {name}")

            if member.sparse:
                fail(f"不支持稀疏归档文件: {name}")

            content = None

            if member.isfile():

                stream = archive.extractfile(member)

                if stream is None:
                    fail(f"无法读取文件: {name}")

                content = stream.read()

            members.append(
                (copy.copy(member), content)
            )

    return members


def pack_archive(members, epoch):

    output = io.BytesIO()

    with gzip.GzipFile(
        filename="",
        mode="wb",
        fileobj=output,
        compresslevel=9,
        mtime=0
    ) as compressed:

        with tarfile.open(
            fileobj=compressed,
            mode="w|",
            format=tarfile.PAX_FORMAT
        ) as archive:

            for original, content in members:

                member = copy.copy(original)

                member.mtime = epoch

                member.pax_headers = dict(
                    original.pax_headers
                )

                for key in (
                    "mtime",
                    "atime",
                    "ctime"
                ):
                    member.pax_headers.pop(key, None)

                if member.isfile():

                    member.size = len(content)

                    if "size" in member.pax_headers:
                        member.pax_headers["size"] = str(
                            member.size
                        )

                    archive.addfile(
                        member,
                        io.BytesIO(content)
                    )

                else:
                    archive.addfile(member)

    return output.getvalue()


CHECKSUM_PATTERN = re.compile(
    rb"(?m)^([ \t]*checksum[ \t]*=[ \t]*)"
    rb"([0-9a-fA-F]{32})([ \t\r]*)$"
)


def get_checksum(manifest):

    matches = list(
        CHECKSUM_PATTERN.finditer(manifest)
    )

    if len(matches) != 1:
        fail("Manifest checksum字段不存在或不唯一")

    return matches[0].group(2).decode().lower()


def replace_checksum(manifest, checksum):

    get_checksum(manifest)

    return CHECKSUM_PATTERN.sub(
        lambda m: (
            m.group(1)
            + checksum.encode()
            + m.group(3)
        ),
        manifest,
        count=1
    )


def get_member(members, name):

    matches = [
        content
        for member, content in members
        if member.name == name
    ]

    if len(matches) != 1:
        fail(f"归档成员不存在或不唯一: {name}")

    if matches[0] is None:
        fail(f"归档成员不是普通文件: {name}")

    return matches[0]


def verify_unsigned_layout(members):

    # 仅接受当前已经观察到的未签名FPK结构。
    allowed_files = {
        "manifest",
        "app.tgz",
        "ICON.PNG",
        "ICON_256.PNG"
    }

    allowed_dirs = {
        "cmd",
        "config",
        "wizard"
    }

    for member, _ in members:

        name = member.name
        top = name.split("/", 1)[0]

        if name in allowed_files:
            continue

        if top in allowed_dirs:
            continue

        fail(f"发现未知外层归档成员: {name}")

    manifest = get_member(
        members, "manifest"
    )

    if re.search(
        rb"(?im)^\s*(signature|sign|certificate|"
        rb"cert|signer|signature[-_]type)\s*=",
        manifest
    ):
        fail("检测到签名相关字段，拒绝后处理")


def member_metadata(member):

    pax = dict(member.pax_headers)

    for key in (
        "mtime",
        "atime",
        "ctime",
        "size"
    ):
        pax.pop(key, None)

    return (
        member.name,
        member.type,
        member.mode,
        member.uid,
        member.gid,
        member.uname,
        member.gname,
        member.linkname,
        pax
    )


def verify_members(
    before,
    after,
    epoch,
    allowed_changes=()
):

    if len(before) != len(after):
        fail("归档成员数量发生变化")

    for (old, old_data), (new, new_data) in zip(
        before, after
    ):

        if member_metadata(old) != member_metadata(new):
            fail(f"文件元数据异常变化: {old.name}")

        if new.mtime != epoch:
            fail(f"时间戳未正确标准化: {new.name}")

        if old.name not in allowed_changes:

            if old_data != new_data:
                fail(f"文件内容异常变化: {old.name}")


def normalize(data, epoch):

    print("===== 解析官方FPK =====")

    outer = read_archive(data)

    verify_unsigned_layout(outer)

    manifest = get_member(
        outer, "manifest"
    )

    original_app = get_member(
        outer, "app.tgz"
    )

    declared = get_checksum(manifest)

    calculated = md5(original_app)

    print("Manifest checksum:", declared)
    print("app.tgz MD5:", calculated)

    if declared != calculated:
        fail("原始checksum与app.tgz MD5不匹配")

    print("[OK] 原始FPK内部校验通过")

    print("\n===== 标准化app.tgz =====")

    inner = read_archive(original_app)

    normalized_app = pack_archive(
        inner, epoch
    )

    verify_members(
        inner,
        read_archive(normalized_app),
        epoch
    )

    print("[OK] 应用文件内容及关键元数据保持一致")

    normalized_manifest = replace_checksum(
        manifest,
        md5(normalized_app)
    )

    print("\n===== 标准化外层FPK =====")

    new_outer = []

    for member, content in outer:

        if member.name == "app.tgz":
            content = normalized_app

        elif member.name == "manifest":
            content = normalized_manifest

        new_outer.append(
            (member, content)
        )

    result = pack_archive(
        new_outer, epoch
    )

    checked = read_archive(result)

    verify_members(
        outer,
        checked,
        epoch,
        allowed_changes=(
            "manifest",
            "app.tgz"
        )
    )

    final_manifest = get_member(
        checked, "manifest"
    )

    final_app = get_member(
        checked, "app.tgz"
    )

    if get_checksum(final_manifest) != md5(final_app):
        fail("新FPK内部checksum校验失败")

    if replace_checksum(
        final_manifest,
        declared
    ) != manifest:
        fail("Manifest存在非checksum内容变化")

    verify_members(
        inner,
        read_archive(final_app),
        epoch
    )

    print("[OK] 外层归档完整性检查通过")
    print("[OK] 新Manifest checksum校验通过")
    print("[OK] 全部应用文件内容保持不变")

    return result


def main():

    parser = argparse.ArgumentParser(
        description="Normalize unsigned fnOS FPK archives"
    )

    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)

    parser.add_argument(
        "--epoch",
        type=int,
        default=os.environ.get("SOURCE_DATE_EPOCH")
    )

    parser.add_argument(
        "--unsigned",
        action="store_true",
        required=True,
        help="Explicitly confirm input is unsigned"
    )

    args = parser.parse_args()

    if args.epoch is None or args.epoch < 0:
        fail("必须指定有效的SOURCE_DATE_EPOCH")

    if args.source.resolve() == args.destination.resolve():
        fail("禁止覆盖原始官方FPK")

    if args.destination.exists():
        fail("输出文件已存在，拒绝覆盖")

    original = args.source.read_bytes()

    result = normalize(
        original, args.epoch
    )

    args.destination.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    temporary = None

    try:

        with tempfile.NamedTemporaryFile(
            dir=args.destination.parent,
            prefix=".fpk-",
            delete=False
        ) as f:

            temporary = Path(f.name)

            f.write(result)
            f.flush()

            os.fsync(f.fileno())

        os.chmod(temporary, 0o644)

        # 原子创建目标，不覆盖既有文件。
        os.link(temporary, args.destination)

    finally:

        if temporary is not None:
            temporary.unlink(missing_ok=True)

    print("\n===== 确定性FPK生成完成 =====")

    print("SOURCE_DATE_EPOCH:", args.epoch)
    print("原始SHA256:", sha256(original))
    print("输出SHA256:", sha256(result))
    print("输出大小:", len(result), "bytes")
    print("输出文件:", args.destination)


if __name__ == "__main__":
    main()
