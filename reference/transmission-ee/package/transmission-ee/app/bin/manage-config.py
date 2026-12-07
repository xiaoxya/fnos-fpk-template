#!/usr/bin/env python3

import json
import runpy
import os
import re
import sys
import socket
import tempfile
import shutil
from pathlib import Path
from datetime import datetime

os.umask(0o077)

MODE = sys.argv[1] if len(sys.argv) > 1 else "validate"

VAR = Path(os.environ["TRIM_PKGVAR"])
CONFIG = VAR / "config"
SETTINGS = CONFIG / "settings.json"
BACKUPS = VAR / "backups"

PROFILES = {
    "low": {
        "cache-size-mb": 32,
        "peer-limit-global": 200,
        "peer-limit-per-torrent": 50,
        "download-queue-size": 3,
        "upload-slots-per-torrent": 4
    },
    "balanced": {
        "cache-size-mb": 128,
        "peer-limit-global": 500,
        "peer-limit-per-torrent": 100,
        "download-queue-size": 5,
        "upload-slots-per-torrent": 8
    },
    "high": {
        "cache-size-mb": 512,
        "peer-limit-global": 1000,
        "peer-limit-per-torrent": 150,
        "download-queue-size": 10,
        "upload-slots-per-torrent": 16
    }
}

def fail(message):
    print("[FAIL]", message, file=sys.stderr)
    logfile = os.environ.get("TRIM_TEMP_LOGFILE")
    if logfile:
        try:
            Path(logfile).write_text(message + "\n")
        except OSError:
            pass
    raise SystemExit(1)

def env(name, default=""):
    return os.environ.get(name, default).strip()

def number(name, value, minimum, maximum):
    try:
        value = int(value)
    except (ValueError, TypeError):
        fail(f"{name}必须为整数")

    if not minimum <= value <= maximum:
        fail(f"{name}必须在{minimum}-{maximum}之间")

    return value

def load():
    if not SETTINGS.exists():
        return {}

    try:
        data = json.loads(SETTINGS.read_text())
    except Exception:
        fail("settings.json读取失败")

    if not isinstance(data, dict):
        fail("settings.json格式错误")

    return data

def port_available(port, udp=False):

    """Check whether a stopped Core can bind its listeners.

    TCP uses SO_REUSEADDR to permit normal restarts when
    closed connections remain in TIME_WAIT.

    An actual listening socket must still be acquired.

    UDP deliberately retains exclusive bind semantics.
    SO_REUSEPORT is never enabled.
    """

    kinds = [socket.SOCK_STREAM]

    if udp:
        kinds.append(socket.SOCK_DGRAM)

    for kind in kinds:

        try:

            with socket.socket(
                socket.AF_INET, kind
            ) as probe:

                if kind == socket.SOCK_STREAM:

                    probe.setsockopt(
                        socket.SOL_SOCKET,
                        socket.SO_REUSEADDR,
                        1,
                    )

                probe.bind(
                    ("0.0.0.0", port)
                )

                if kind == socket.SOCK_STREAM:

                    probe.listen(1)

        except OSError:

            return False

    return True

def atomic_write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)

    fd, temp = tempfile.mkstemp(
        dir=path.parent,
        prefix=".settings-"
    )

    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, ensure_ascii=False, indent=4)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())

        os.chmod(temp, 0o600)
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)

def backup():
    if not SETTINGS.exists():
        return

    BACKUPS.mkdir(parents=True, exist_ok=True)
    os.chmod(BACKUPS, 0o700)

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    target = BACKUPS / f"settings-{stamp}.json"

    shutil.copy2(SETTINGS, target)
    os.chmod(target, 0o600)

    files = sorted(BACKUPS.glob("settings-*.json"))

    for old in files[:-10]:
        old.unlink()

    print("[OK] 已备份原配置")

def build_config(old):
    cfg = dict(old)

    rpc = number(
        "Web端口",
        env("wizard_rpc_port") or cfg.get("rpc-port", 9091),
        1024, 65535
    )

    peer = number(
        "BT端口",
        env("wizard_peer_port") or cfg.get("peer-port", 51413),
        1024, 65535
    )

    if rpc == peer:
        fail("Web端口和BT端口不能相同")

    if MODE == "install" or (
        MODE in ("validate", "apply", "plan") and rpc != old.get("rpc-port")
    ):
        if not port_available(rpc):
            fail(f"Web端口{rpc}已被占用")

    if MODE == "install" or (
        MODE in ("validate", "apply", "plan") and peer != old.get("peer-port")
    ):
        if not port_available(peer, udp=True):
            fail(f"BT端口{peer}已被占用")

    username = env("wizard_rpc_username") or cfg.get(
        "rpc-username", "admin"
    )

    if not re.fullmatch(r"[a-zA-Z0-9_.-]{1,64}", username):
        fail("用户名格式无效")

    password = os.environ.get("wizard_rpc_password", "")

    if password:
        if len(password) < 8:
            fail("密码不能少于8位")

        if password.startswith("{"):
            fail("新密码不能以左花括号开头")

        cfg["rpc-password"] = password

    elif not cfg.get("rpc-password"):
        fail("必须设置登录密码")

    shares = env("TRIM_DATA_SHARE_PATHS").split(":")

    download = (
        env("wizard_download_dir")
        or cfg.get("download-dir")
        or shares[0]
    )

    if not download:
        fail("无法获取下载目录")

    directory = Path(download)

    if not directory.is_absolute():
        fail("下载目录必须为绝对路径")

    if not directory.is_dir():
        fail("下载目录不存在")

    if not os.access(directory, os.R_OK | os.W_OK | os.X_OK):
        fail("应用没有下载目录读写权限")

    cfg.update({
        "rpc-enabled": True,
        "rpc-bind-address": "0.0.0.0",
        "rpc-port": rpc,
        "rpc-url": "/transmission/",
        "rpc-authentication-required": True,
        "rpc-username": username,
        "rpc-whitelist-enabled": False,
        "anti-brute-force-enabled": True,
        "anti-brute-force-threshold": 10,
        "peer-port": peer,
        "peer-port-random-on-start": False,
        "download-dir": str(directory),
        "download-queue-enabled": True
    })

    cfg.setdefault("rpc-host-whitelist-enabled", True)
    cfg.setdefault("rpc-host-whitelist", "")
    cfg.setdefault("incomplete-dir-enabled", True)
    cfg.setdefault("port-forwarding-enabled", False)
    cfg.setdefault("message-level", 2)

    # 临时下载目录管理
    storage_mode = env(
        "wizard_incomplete_mode",
        "auto" if not old else "keep"
    ) or ("auto" if not old else "keep")

    if storage_mode not in (
        "keep", "auto", "custom", "disabled"
    ):
        fail("无效的临时目录模式")

    old_enabled = old.get("incomplete-dir-enabled", False)
    old_incomplete = old.get("incomplete-dir", "")

    if storage_mode == "auto":
        cfg["incomplete-dir"] = str(directory / "incomplete")
        cfg["incomplete-dir-enabled"] = True

    elif storage_mode == "custom":
        custom = env("wizard_incomplete_dir")

        if not custom:
            fail("请填写自定义临时目录")

        if not Path(custom).is_absolute():
            fail("临时目录必须使用绝对路径")

        cfg["incomplete-dir"] = custom
        cfg["incomplete-dir-enabled"] = True

    elif storage_mode == "disabled":
        cfg["incomplete-dir-enabled"] = False

    elif not old:
        cfg["incomplete-dir"] = str(directory / "incomplete")
        cfg["incomplete-dir-enabled"] = True

    # 新版安全配置，keep模式不覆盖原有安全设置。
    security = env("wizard_security", "keep") or "keep"

    if security == "enabled":
        cfg["anti-brute-force-enabled"] = True
        cfg["anti-brute-force-threshold"] = 10

    elif security == "disabled":
        cfg["anti-brute-force-enabled"] = False

    elif security == "keep":
        cfg["anti-brute-force-enabled"] = old.get(
            "anti-brute-force-enabled", True
        )
        cfg["anti-brute-force-threshold"] = old.get(
            "anti-brute-force-threshold", 10
        )

    else:
        fail("无效的安全配置模式")

    # 存储位置改变时，保守检查旧临时目录。
    # 不自动迁移或删除其中的任何文件。
    storage_changed = (
        old_incomplete != cfg.get("incomplete-dir", "")
        or old_enabled != cfg.get("incomplete-dir-enabled", False)
        or old.get("download-dir") != cfg.get("download-dir")
    )

    if old and storage_changed:
        if old_enabled and old_incomplete:
            previous = Path(old_incomplete)

            if not previous.is_dir():
                fail("旧临时目录不可访问，请先检查存储空间")

            try:
                if any(previous.iterdir()):
                    fail(
                        "旧临时目录存在文件或子目录，"
                        "请先确认未完成任务并手动处理"
                    )
            except OSError:
                fail("无法检查旧临时目录")

    if cfg.get("incomplete-dir-enabled"):
        incomplete = Path(cfg["incomplete-dir"])

        if not incomplete.is_absolute():
            fail("临时目录必须使用绝对路径")

        if incomplete.resolve() == directory.resolve():
            fail("临时下载目录不能与下载根目录相同")

        # 允许目录尚未创建，但其现有父目录必须可写。
        parent = incomplete

        while not parent.exists():
            parent = parent.parent

        if not parent.is_dir():
            fail("临时目录父路径无效")

        if not os.access(parent, os.W_OK | os.X_OK):
            fail("临时目录没有写入权限")

        if directory.stat().st_dev != parent.stat().st_dev:
            print(
                "[WARN] 下载目录与临时目录位于不同文件系统，"
                "完成下载时可能产生额外复制操作",
                file=sys.stderr
            )

    profile = env("wizard_profile", "keep") or "keep"

    if profile in PROFILES:
        cfg.update(PROFILES[profile])

    elif profile == "custom":
        fields = [
            ("wizard_cache", "cache-size-mb", 4, 4096),
            ("wizard_global_peers", "peer-limit-global", 10, 5000),
            ("wizard_torrent_peers", "peer-limit-per-torrent", 5, 1000),
            ("wizard_queue", "download-queue-size", 1, 100),
            ("wizard_slots", "upload-slots-per-torrent", 1, 100)
        ]

        for source, key, minimum, maximum in fields:
            value = env(source)

            if value:
                cfg[key] = number(key, value, minimum, maximum)

    elif profile != "keep":
        fail("无效性能模式")

    if cfg.get("peer-limit-per-torrent", 50) > cfg.get(
        "peer-limit-global", 200
    ):
        fail("单种连接数不能大于全局连接数")

    return cfg


def build_incremental_config(old):
    """Modify only explicitly requested settings."""

    if not old:
        fail("现有配置不存在或为空")

    cfg = dict(old)

    # Runtime security requirements are validated,
    # never silently repaired.

    if old.get("rpc-enabled") is not True:
        fail("RPC服务必须保持启用")

    if old.get("rpc-authentication-required") is not True:
        fail("RPC认证必须保持启用")

    if old.get("rpc-url") != "/transmission/":
        fail("RPC路径与应用运行要求不一致")

    for key in ("rpc-username", "rpc-password"):
        value = old.get(key)

        if not isinstance(value, str) or not value:
            fail("现有RPC账户配置无效")

    # Network configuration.

    rpc_input = env("wizard_rpc_port")
    peer_input = env("wizard_peer_port")

    rpc = old.get("rpc-port")
    peer = old.get("peer-port")

    for key, value in (
        ("rpc-port", rpc),
        ("peer-port", peer),
    ):
        if type(value) is not int:
            fail("现有端口配置无效: " + key)

        if not 1024 <= value <= 65535:
            fail("现有端口超出允许范围: " + key)

    if rpc_input:
        rpc = number(
            "Web端口", rpc_input, 1024, 65535
        )

        if rpc != old["rpc-port"]:
            if not port_available(rpc):
                fail(f"Web端口{rpc}已被占用")

        cfg["rpc-port"] = rpc

    if peer_input:
        peer = number(
            "BT端口", peer_input, 1024, 65535
        )

        if peer != old["peer-port"]:
            if not port_available(peer, udp=True):
                fail(f"BT端口{peer}已被占用")

        cfg["peer-port"] = peer

        # An explicitly selected fixed BT port requires
        # disabling random port selection.

        cfg["peer-port-random-on-start"] = False

    if rpc == peer:
        fail("Web端口和BT端口不能相同")

    # Legacy account management remains compatible.
    # V2 authorization rejects these fields separately.

    username = env("wizard_rpc_username")
    password = os.environ.get(
        "wizard_rpc_password", ""
    )

    if username:
        if not re.fullmatch(
            r"[a-zA-Z0-9_.-]{1,64}", username
        ):
            fail("用户名格式无效")

        cfg["rpc-username"] = username

    if password:
        if len(password) < 8:
            fail("密码不能少于8位")

        if password.startswith("{"):
            fail("新密码不能以左花括号开头")

        cfg["rpc-password"] = password

    # Storage configuration.
    # Unrelated operations do not inspect unavailable
    # mounts or create missing directories.

    download_input = env("wizard_download_dir")

    storage_mode = (
        env("wizard_incomplete_mode", "keep")
        or "keep"
    )

    if storage_mode not in (
        "keep", "auto", "custom", "disabled"
    ):
        fail("无效的临时目录模式")

    if download_input:
        cfg["download-dir"] = download_input

    if storage_mode == "auto":

        value = cfg.get("download-dir")

        if not isinstance(value, str) or not value:
            fail("无法获取下载目录")

        cfg["incomplete-dir"] = str(
            Path(value) / "incomplete"
        )

        cfg["incomplete-dir-enabled"] = True

    elif storage_mode == "custom":

        custom = env("wizard_incomplete_dir")

        if not custom:
            fail("请填写自定义临时目录")

        cfg["incomplete-dir"] = custom
        cfg["incomplete-dir-enabled"] = True

    elif storage_mode == "disabled":

        cfg["incomplete-dir-enabled"] = False

    storage_keys = (
        "download-dir",
        "incomplete-dir",
        "incomplete-dir-enabled",
    )

    storage_changed = any(
        cfg.get(key) != old.get(key)
        or (key in cfg) != (key in old)
        for key in storage_keys
    )

    if storage_changed:

        value = cfg.get("download-dir")

        if not isinstance(value, str) or not value:
            fail("无法获取下载目录")

        directory = Path(value)

        if not directory.is_absolute():
            fail("下载目录必须为绝对路径")

        if not directory.is_dir():
            fail("下载目录不存在")

        if not os.access(
            directory,
            os.R_OK | os.W_OK | os.X_OK,
        ):
            fail("应用没有下载目录读写权限")

        if (
            old.get("incomplete-dir-enabled")
            and old.get("incomplete-dir")
        ):

            previous = Path(old["incomplete-dir"])

            if not previous.is_dir():
                fail("旧临时目录不可访问")

            try:
                if any(previous.iterdir()):
                    fail("旧临时目录存在未处理文件")
            except OSError:
                fail("无法检查旧临时目录")

        if cfg.get("incomplete-dir-enabled"):

            value = cfg.get("incomplete-dir")

            if not isinstance(value, str) or not value:
                fail("临时目录配置无效")

            incomplete = Path(value)

            if not incomplete.is_absolute():
                fail("临时目录必须使用绝对路径")

            if incomplete.resolve() == directory.resolve():
                fail("临时目录不能与下载根目录相同")

            parent = incomplete

            while not parent.exists():
                parent = parent.parent

            if not parent.is_dir():
                fail("临时目录父路径无效")

            if not os.access(
                parent, os.W_OK | os.X_OK
            ):
                fail("临时目录没有写入权限")

            if directory.stat().st_dev != parent.stat().st_dev:
                print(
                    "[WARN] 下载目录与临时目录位于不同文件系统",
                    file=sys.stderr,
                )

    # Security configuration.

    security = (
        env("wizard_security", "keep")
        or "keep"
    )

    if security == "enabled":

        cfg["anti-brute-force-enabled"] = True

        # Preserve a valid existing threshold.
        # Initialize only when explicitly enabling security
        # and no threshold exists.

        if "anti-brute-force-threshold" not in cfg:
            cfg["anti-brute-force-threshold"] = 10

    elif security == "disabled":

        cfg["anti-brute-force-enabled"] = False

    elif security != "keep":

        fail("无效的安全配置模式")

    # Performance configuration.

    profile = env(
        "wizard_profile", "keep"
    ) or "keep"

    if profile in PROFILES:

        cfg.update(PROFILES[profile])

    elif profile == "custom":

        fields = (
            ("wizard_cache", "cache-size-mb", 4, 4096),
            ("wizard_global_peers", "peer-limit-global", 10, 5000),
            ("wizard_torrent_peers", "peer-limit-per-torrent", 5, 1000),
            ("wizard_queue", "download-queue-size", 1, 100),
            ("wizard_slots", "upload-slots-per-torrent", 1, 100),
        )

        for source, key, minimum, maximum in fields:

            value = env(source)

            if value:
                cfg[key] = number(
                    key, value, minimum, maximum
                )

    elif profile != "keep":

        fail("无效性能模式")

    if any(
        cfg.get(key) != old.get(key)
        for key in (
            "peer-limit-global",
            "peer-limit-per-torrent",
        )
    ):

        global_peers = cfg.get(
            "peer-limit-global", 200
        )

        torrent_peers = cfg.get(
            "peer-limit-per-torrent", 50
        )

        if (
            type(global_peers) is not int
            or type(torrent_peers) is not int
            or torrent_peers > global_peers
        ):
            fail("单任务连接数不能大于全局连接数")

    return cfg




def dispatch():

    old = load()

    if MODE == "backup":
        backup()
        raise SystemExit(0)

    if MODE not in ("install", "validate", "apply", "plan"):
        fail("未知操作")

    if MODE == "install" and SETTINGS.exists():
        print("[OK] 已存在配置，跳过初始化")
        raise SystemExit(0)

    if MODE == "install" or not old:

        if MODE == "plan" and not old:
            fail("现有配置不存在或为空")

        new = build_config(old)

    else:

        new = build_incremental_config(old)

    if MODE == "plan":

        patch_module = runpy.run_path(
            str(
                Path(__file__).resolve().parent
                / "core-patch.py"
            )
        )

        changed_keys = patch_module[
            "changed_keys"
        ](old, new)

        try:

            patch_result = patch_module[
                "build_patch"
            ](old, new)

        except patch_module["CorePatchError"]:

            # Preserve the legacy planning contract for
            # configurations that are not yet eligible for
            # frozen execution.

            patch_result = {
                "patch": {},
                "patch_complete": False,
            }

        result = {
            "changed": bool(changed_keys),
            "restart_required": bool(changed_keys),
            "changed_keys": changed_keys,
            "rpc_port": new["rpc-port"],
            "peer_port": new["peer-port"],
            "credentials_changed": any(
                key in changed_keys
                for key in (
                    "rpc-username",
                    "rpc-password",
                )
            ),
        }

        # Expose reviewed ordinary changes only.
        # Never expose complete settings or credential values.

        result.update(patch_result)

        print(json.dumps(result, ensure_ascii=False))

        raise SystemExit(0)


    if MODE == "validate":
        print("[OK] 配置检查通过")
        raise SystemExit(0)

    storage_changed = MODE == "install" or any(
        old.get(key) != new.get(key)
        or (key in old) != (key in new)
        for key in (
            "download-dir",
            "incomplete-dir",
            "incomplete-dir-enabled",
        )
    )

    if storage_changed and new.get("incomplete-dir-enabled"):
        incomplete = Path(new["incomplete-dir"])

        try:
            incomplete.mkdir(parents=True, exist_ok=True)
        except OSError:
            fail("无法创建临时下载目录")

        if not os.access(incomplete, os.W_OK | os.X_OK):
            fail("临时下载目录不可写")

    if MODE == "apply" and old == new:
        print("[OK] Transmission配置没有变化")
        raise SystemExit(0)

    CONFIG.mkdir(parents=True, exist_ok=True)
    os.chmod(CONFIG, 0o700)

    backup()
    atomic_write(SETTINGS, new)

    print("[OK] Transmission配置更新成功")


def main():

    # Planning and validation remain read-only.

    if MODE in ("validate", "plan"):

        return dispatch()

    if MODE not in (
        "install",
        "apply",
        "backup",
    ):

        fail("未知操作")

    try:

        locking = runpy.run_path(
            str(
                Path(__file__).resolve().parent
                / "config-writer-lock.py"
            )
        )

        with locking["writer_lock"](
            VAR,
            MODE,
        ):

            return dispatch()

    except Exception as exc:

        fail(
            "配置写入失败: "
            + type(exc).__name__
        )


main()
