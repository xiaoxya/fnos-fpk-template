#!/usr/bin/env python3

import argparse
import fcntl
import hashlib
import json
import os
import re
import runpy
import shutil
import stat
import sys
import tempfile

from contextlib import contextmanager
from pathlib import Path


BASE = Path(__file__).resolve().parent
ROOT = BASE.parent

runtime = runpy.run_path(
    str(BASE / "gateway-runtime.py")
)

schema = runpy.run_path(
    str(BASE / "config-schema.py")
)

METADATA = ".fnos-gateway-integration.json"

PLATFORMS = {
    "x86": "amd64",
    "amd64": "amd64",
    "x86_64": "amd64",
    "arm": "arm64",
    "arm64": "arm64",
    "aarch64": "arm64",
}

MANAGED_FILES = (
    "app/bin/fnos-fpk-gateway",
    "app/bin/config-schema.py",
    "app/bin/config-schema-v2.py",
    "app/bin/config-compat.py",
    "app/bin/gateway-runtime.py",
    "app/bin/gateway-control.py",
    "app/bin/network-discovery.py",
    "app/gateway/defaults.json",
    "app/gateway/wizard-install.json",
    "app/gateway/wizard-config.json",
    "app/gateway/INTEGRATION.txt",
)

SHA256 = re.compile(r"[a-f0-9]{64}")

os.umask(0o077)


class IntegrationError(RuntimeError):
    pass


def require(condition, message):

    if not condition:
        raise IntegrationError(message)


def read_manifest(package):

    path = Path(package) / "manifest"

    require(
        path.is_file() and not path.is_symlink(),
        "FPK manifest missing or unsafe",
    )

    result = {}

    for line in path.read_text(
        encoding="utf-8"
    ).splitlines():

        line = line.strip()

        if (
            not line
            or line.startswith("#")
            or "=" not in line
        ):
            continue

        key, value = line.split("=", 1)

        key = key.strip()
        value = value.strip()

        if (
            len(value) >= 2
            and value[0] in ("'", '"')
            and value[-1] == value[0]
        ):
            value = value[1:-1]

        require(
            key not in result,
            "Duplicate manifest property",
        )

        result[key] = value

    return result


def digest(path):

    sha = hashlib.sha256()

    with Path(path).open("rb") as f:

        for block in iter(
            lambda: f.read(1024 * 1024),
            b"",
        ):

            sha.update(block)

    return sha.hexdigest()


def exists(path):

    return path.exists() or path.is_symlink()


def safe_path(root, relative):

    root = Path(root)

    path = Path(relative)

    require(
        not path.is_absolute()
        and ".." not in path.parts
        and bool(path.parts),
        "Unsafe relative path",
    )

    current = root

    for part in path.parts:

        current = current / part

        require(
            not current.is_symlink(),
            "Symbolic link rejected: " + str(relative),
        )

    return current


def regular_file(path):

    return (
        path.is_file()
        and not path.is_symlink()
        and path.stat().st_nlink == 1
    )


@contextmanager
def output_lock(parent):

    path = Path(parent)

    fd = os.open(
        path,
        os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
    )

    try:

        fcntl.flock(fd, fcntl.LOCK_EX)

        yield

    finally:

        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def write_json(path, data, mode=0o600):

    with path.open(
        "x", encoding="utf-8"
    ) as f:

        json.dump(
            data,
            f,
            indent=4,
            ensure_ascii=False,
        )

        f.write("\n")
        f.flush()

        os.fsync(f.fileno())

    path.chmod(mode)


def copy_component(source, target, mode):

    source = Path(source)

    require(
        source.is_file()
        and not source.is_symlink(),
        "Invalid component source: " + str(source),
    )

    require(
        not exists(target),
        "Target already exists: " + str(target),
    )

    with source.open("rb") as incoming:

        with target.open("xb") as outgoing:

            shutil.copyfileobj(
                incoming, outgoing
            )

    target.chmod(mode)


def validate_inputs(package, config, binary):

    schema["validate_config"](config)

    require(
        config["gateway"]["enabled"] is False,
        "Integration requires disabled proxy configuration",
    )

    manifest = read_manifest(package)

    require(
        manifest.get("appname")
        == config["application"]["appname"],
        "FPK application identity mismatch",
    )

    architecture = PLATFORMS.get(
        manifest.get("platform", "")
    )

    require(
        architecture is not None,
        "Unsupported FPK platform",
    )

    actual = runtime[
        "validate_binary"
    ](
        Path(binary).absolute(),
        architecture=architecture,
    )

    require(
        actual == architecture,
        "Gateway architecture mismatch",
    )

    require(
        not exists(package / METADATA),
        "Package already has an integration manifest",
    )

    for relative in MANAGED_FILES:

        target = safe_path(
            package, relative
        )

        require(
            not exists(target),
            "Existing application file conflicts: "
            + relative,
        )

        for parent in target.parents:

            if parent == package:
                break

            if exists(parent):

                require(
                    parent.is_dir(),
                    "Invalid component parent directory",
                )

    return architecture


def create_components(root, config, binary):

    created_dirs = []

    for relative in MANAGED_FILES:

        target = safe_path(root, relative)

        missing = []

        parent = target.parent

        while parent != root:

            if not parent.exists():
                missing.append(parent)

            parent = parent.parent

        for directory in reversed(missing):

            directory.mkdir(mode=0o755)

            created_dirs.append(
                str(directory.relative_to(root))
            )

    sources = {
        "app/bin/fnos-fpk-gateway": Path(binary),
        "app/bin/config-schema.py":
            BASE / "config-schema.py",
        "app/bin/config-schema-v2.py":
            BASE / "config-schema-v2.py",
        "app/bin/config-compat.py":
            BASE / "config-compat.py",
        "app/bin/gateway-runtime.py":
            BASE / "gateway-runtime.py",
        "app/bin/gateway-control.py":
            BASE / "gateway-control.py",
        "app/bin/network-discovery.py":
            ROOT / "templates/network-discovery.py",
        "app/gateway/wizard-config.json":
            ROOT / "templates/wizard-config.json",
    }

    for relative, source in sources.items():

        mode = (
            0o755
            if relative.startswith("app/bin/")
            else 0o644
        )

        copy_component(
            source,
            safe_path(root, relative),
            mode,
        )

    write_json(
        safe_path(
            root,
            "app/gateway/defaults.json",
        ),
        config,
    )

    install = schema["load_config"](
        ROOT / "templates/wizard-install.json"
    )

    for item in install["items"]:

        if item["field"] == "wizard_gateway_mode":

            item["initValue"] = "skip"

    write_json(
        safe_path(
            root,
            "app/gateway/wizard-install.json",
        ),
        install,
        0o644,
    )

    info = safe_path(
        root,
        "app/gateway/INTEGRATION.txt",
    )

    with info.open(
        "x", encoding="utf-8"
    ) as f:

        f.write(
            "fnOS Gateway managed runtime components\n"
            "\n"
            "Proxy mode is disabled by default.\n"
            "Native UI and lifecycle hooks are not registered.\n"
            "Review application authentication before deployment.\n"
            "Do not treat this scaffold as a complete FPK.\n"
        )

    info.chmod(0o644)

    return created_dirs


def integrate(package, output, config, binary):

    package = Path(package).resolve(strict=True)
    output = Path(output).absolute()
    binary = Path(binary).absolute()

    require(
        package.is_dir(),
        "Package directory required",
    )

    require(
        output.parent.is_dir(),
        "Output parent must exist",
    )

    output = output.parent.resolve() / output.name

    require(
        output != package
        and not output.is_relative_to(package),
        "Output must be outside source package",
    )

    with output_lock(output.parent):

        require(
            not exists(output),
            "Output directory already exists",
        )

        architecture = validate_inputs(
            package, config, binary
        )

        staging = Path(
            tempfile.mkdtemp(
                prefix=".gateway-integrate-",
                dir=output.parent,
            )
        )

        try:

            target = staging / "package"

            shutil.copytree(
                package,
                target,
                symlinks=True,
            )

            validate_inputs(
                target, config, binary
            )

            directories = create_components(
                target, config, binary
            )

            files = {
                relative: {
                    "sha256": digest(
                        safe_path(target, relative)
                    ),
                    "mode": stat.S_IMODE(
                        safe_path(
                            target, relative
                        ).stat().st_mode
                    ),
                }
                for relative in MANAGED_FILES
            }

            metadata = {
                "version": 1,
                "appname": config["application"]["appname"],
                "architecture": architecture,
                "template_version": (
                    ROOT / "TEMPLATE_VERSION"
                ).read_text().strip(),
                "engine_version": (
                    ROOT / "VERSION"
                ).read_text().strip(),
                "state": "components-integrated",
                "runtime_ready": False,
                "native_ui_registered": False,
                "lifecycle_registered": False,
                "created_directories": directories,
                "files": files,
            }

            write_json(
                target / METADATA,
                metadata,
            )

            verify(target)

            require(
                not exists(output),
                "Output appeared during integration",
            )

            target.rename(output)

        finally:

            shutil.rmtree(staging)

    return {
        "output": str(output),
        "architecture": architecture,
        "state": "components-integrated",
        "runtime_ready": False,
        "managed_files": len(MANAGED_FILES),
    }


def load_metadata(package):

    path = safe_path(
        package, METADATA
    )

    require(
        regular_file(path),
        "Integration manifest missing or unsafe",
    )

    data = schema["load_config"](path)

    require(
        type(data) is dict
        and type(data.get("version")) is int
        and data["version"] == 1,
        "Invalid integration manifest",
    )

    require(
        data.get("appname")
        == read_manifest(package).get("appname"),
        "Integration identity mismatch",
    )

    files = data.get("files")

    require(
        type(files) is dict
        and set(files) == set(MANAGED_FILES),
        "Invalid managed file inventory",
    )

    directories = data.get(
        "created_directories"
    )

    allowed_dirs = {
        "app",
        "app/bin",
        "app/gateway",
    }

    require(
        type(directories) is list
        and all(
            type(item) is str
            and item in allowed_dirs
            for item in directories
        )
        and len(directories) == len(set(directories)),
        "Invalid directory inventory",
    )

    for relative, record in files.items():

        require(
            type(record) is dict
            and set(record) == {"sha256", "mode"},
            "Invalid managed file record",
        )

        require(
            type(record["sha256"]) is str
            and SHA256.fullmatch(record["sha256"]),
            "Invalid managed file checksum",
        )

        require(
            type(record["mode"]) is int
            and record["mode"] in (
                0o600, 0o644, 0o755
            ),
            "Invalid managed file permissions",
        )

        safe_path(package, relative)

    return data


def verify(package):

    package = Path(package).resolve(strict=True)

    data = load_metadata(package)

    for relative, record in data["files"].items():

        path = safe_path(package, relative)

        require(
            regular_file(path),
            "Managed file missing or unsafe: "
            + relative,
        )

        require(
            digest(path) == record["sha256"],
            "Managed file modified: " + relative,
        )

        require(
            stat.S_IMODE(path.stat().st_mode)
            == record["mode"],
            "Managed permissions modified: "
            + relative,
        )

    config = schema["load_config"](
        package / "app/gateway/defaults.json"
    )

    schema["validate_config"](config)

    manifest = read_manifest(package)

    architecture = PLATFORMS.get(
        manifest.get("platform", "")
    )

    require(
        architecture == data["architecture"],
        "Integration platform mismatch",
    )

    runtime["validate_binary"](
        package / "app/bin/fnos-fpk-gateway",
        architecture=architecture,
    )

    return {
        "valid": True,
        "appname": data["appname"],
        "architecture": architecture,
        "managed_files": len(data["files"]),
        "runtime_ready": False,
    }


def remove(package, apply=False):

    package = Path(package).resolve(strict=True)

    with output_lock(package.parent):

        # Validate every managed file before removing any.

        verify(package)

        metadata = load_metadata(package)

        result = {
            "package": str(package),
            "action": "remove",
            "dry_run": not apply,
            "files": list(metadata["files"]),
        }

        if not apply:
            return result

        # Preserve files added or maintained by the
        # original application.

        for relative in metadata["files"]:

            safe_path(
                package, relative
            ).unlink()

        directories = sorted(
            metadata["created_directories"],
            key=lambda item: len(Path(item).parts),
            reverse=True,
        )

        for relative in directories:

            path = safe_path(
                package, relative
            )

            if (
                path.is_dir()
                and not any(path.iterdir())
            ):

                path.rmdir()

        (package / METADATA).unlink()

        result["removed"] = True

        return result


def main(argv=None):

    parser = argparse.ArgumentParser(
        description="fnOS Gateway package integration manager"
    )

    sub = parser.add_subparsers(
        dest="command",
        required=True,
    )

    add = sub.add_parser("integrate")

    add.add_argument("package")
    add.add_argument("--config", required=True)
    add.add_argument("--binary", required=True)
    add.add_argument("--output", required=True)

    check = sub.add_parser("verify-integration")

    check.add_argument("package")

    delete = sub.add_parser("remove")

    delete.add_argument("package")
    delete.add_argument(
        "--apply",
        action="store_true",
    )

    args = parser.parse_args(argv)

    if args.command == "integrate":

        data = integrate(
            args.package,
            args.output,
            schema["load_config"](args.config),
            args.binary,
        )

    elif args.command == "verify-integration":

        data = verify(args.package)

    else:

        data = remove(
            args.package,
            apply=args.apply,
        )

    print(json.dumps(
        data,
        indent=4,
        ensure_ascii=False,
    ))


if __name__ == "__main__":

    try:

        main()

    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        IntegrationError,
    ) as exc:

        print(
            "[FAIL]", str(exc),
            file=sys.stderr,
        )

        sys.exit(1)
