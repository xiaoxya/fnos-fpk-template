#!/usr/bin/env python3

import os
import sys
import re
import json
import time
import shlex
import shutil
import hashlib
import tempfile
import subprocess
import urllib.request
import urllib.parse
from pathlib import Path
from datetime import datetime

ROOT = Path(__file__).resolve().parent.parent

ENV = ROOT / "versions.env"
MANIFEST = ROOT / "package/transmission-ee/manifest"
LOCKS = ROOT / "locks"
FNPACK_LOCK = LOCKS / "fnpack.sha256"
FNPACK_URL = LOCKS / "fnpack.url"
FNPACK = ROOT / "tools/fnpack"
SOURCES = ROOT / "sources"
BACKUPS = ROOT / "backup/versions"
HISTORY = ROOT / "versions/history.json"

FILES = {
    "versions.env": ENV,
    "manifest": MANIFEST,
    "fnpack.sha256": FNPACK_LOCK,
    "fnpack.url": FNPACK_URL
}

CORE_REPO = "transmission/transmission"
WEB_REPO = "ManuZhu0728/TrguiNG"

COLOR = sys.stdout.isatty() and not os.getenv("NO_COLOR")

GREEN = "\033[32m" if COLOR else ""
RED = "\033[31m" if COLOR else ""
CYAN = "\033[36m" if COLOR else ""
YELLOW = "\033[33m" if COLOR else ""
RESET = "\033[0m" if COLOR else ""


def ok(message):
    print(f"{GREEN}[OK]{RESET} {message}")


def warn(message):
    print(f"{YELLOW}[WARN]{RESET} {message}")


def fail(message):
    raise RuntimeError(message)


def ask(message, default=""):
    suffix = f" [{default}]" if default else ""
    value = input(f"{message}{suffix}: ").strip()
    return value or default


def confirm(message):
    return input(f"{message} [y/N]: ").strip().lower() in (
        "y", "yes"
    )


def pause():
    input("\n按回车返回菜单...")


def sha256(path):
    h = hashlib.sha256()

    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1048576), b""):
            h.update(chunk)

    return h.hexdigest()


def atomic_write(path, content):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    mode = path.stat().st_mode & 0o777 if path.exists() else 0o644

    fd, name = tempfile.mkstemp(dir=path.parent)

    try:
        with os.fdopen(fd, "wb") as f:
            if isinstance(content, str):
                content = content.encode()

            f.write(content)
            f.flush()
            os.fsync(f.fileno())

        os.chmod(name, mode)
        os.replace(name, path)

    finally:
        if os.path.exists(name):
            os.unlink(name)


def config():
    result = {}

    for line in ENV.read_text().splitlines():

        line = line.strip()

        if not line or line.startswith("#"):
            continue

        if "=" not in line:
            fail(f"无效配置行: {line}")

        key, value = line.split("=", 1)

        values = shlex.split(value, comments=True)

        if len(values) != 1:
            fail(f"无效配置字段: {key}")

        result[key.strip()] = values[0]

    return result


def update_env(changes):
    text = ENV.read_text()

    for key, value in changes.items():

        if not re.fullmatch(r"[A-Za-z0-9._:+/@-]+", str(value)):
            fail(f"不安全或不支持的配置值: {key}")

        line = f'{key}="{value}"'

        pattern = rf"(?m)^{re.escape(key)}=.*$"

        if re.search(pattern, text):
            text = re.sub(pattern, lambda _: line, text)
        else:
            text += "\n" + line + "\n"

    atomic_write(ENV, text)


def sync_manifest(version):

    if not re.fullmatch(r"\d+\.\d+\.\d+-\d+", version):
        fail("FPK版本格式必须为 x.y.z-n")

    text = MANIFEST.read_text()

    pattern = r"(?m)^version[ \t]*=.*$"

    if len(re.findall(pattern, text)) != 1:
        fail("manifest版本字段异常")

    text = re.sub(
        pattern,
        f"version = {version}",
        text
    )

    atomic_write(MANIFEST, text)


def read_history():
    if not HISTORY.exists():
        return []

    return json.loads(HISTORY.read_text())


def record(action, before, after, backup):
    records = read_history()

    records.append({
        "time": datetime.now().astimezone().isoformat(),
        "action": action,
        "before": before,
        "after": after,
        "backup": str(backup.relative_to(ROOT))
    })

    atomic_write(
        HISTORY,
        json.dumps(
            records,
            indent=2,
            ensure_ascii=False
        ) + "\n"
    )


def backup_config():

    BACKUPS.mkdir(parents=True, exist_ok=True)

    name = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    target = BACKUPS / name
    target.mkdir(mode=0o700)

    present = []

    for filename, path in FILES.items():

        if path.is_file():
            shutil.copy2(path, target / filename)
            present.append(filename)

    atomic_write(
        target / "files.json",
        json.dumps(present)
    )

    if FNPACK.is_file():
        shutil.copy2(FNPACK, target / "fnpack")

    ok(f"配置备份: {target}")

    return target


def restore_config(target):

    present = json.loads(
        (target / "files.json").read_text()
    )

    for filename, path in FILES.items():

        if filename in present:
            atomic_write(
                path,
                (target / filename).read_bytes()
            )
        else:
            path.unlink(missing_ok=True)

    if (target / "fnpack").is_file():
        atomic_write(
            FNPACK,
            (target / "fnpack").read_bytes()
        )
        FNPACK.chmod(0o755)
    else:
        FNPACK.unlink(missing_ok=True)


def api(url):

    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "Transmission-EE-Version-Manager"
        }
    )

    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def releases(repo):
    return api(
        f"https://api.github.com/repos/{repo}/releases"
        "?per_page=30"
    )


def candidates(component):

    repo = CORE_REPO if component == "core" else WEB_REPO

    result = []

    for release in releases(repo):

        if release.get("draft"):
            continue

        tag = release["tag_name"]

        if component == "core":

            if not re.fullmatch(r"v?\d+\.\d+\.\d+", tag):
                continue

            if release.get("prerelease"):
                continue

            name = f"transmission-{tag.lstrip('v')}.tar.xz"

        else:

            if not re.fullmatch(r"v\d+\.\d+\.\d+-ee", tag):
                continue

            name = f"trguing-web-{tag}.zip"

        for asset in release.get("assets", []):

            if asset["name"] == name:

                result.append({
                    "tag": tag,
                    "asset": asset,
                    "prerelease": release.get("prerelease", False),
                    "published": release.get("published_at", "")
                })

    return result


def version_key(value):
    match = re.match(r"v?(\d+)\.(\d+)\.(\d+)", value)

    if not match:
        fail(f"无法比较版本: {value}")

    return tuple(map(int, match.groups()))


def check_updates():

    cfg = config()

    for component, field, label in (
        ("core", "TRANSMISSION_VERSION", "Transmission"),
        ("web", "TRGUING_VERSION", "TrguiNG EE")
    ):

        try:

            items = candidates(component)

            print(f"\n{label}")
            print(f"当前版本: {cfg[field]}")

            if not items:
                warn("未发现符合要求的发布资源")
                continue

            latest = max(
                items,
                key=lambda x: version_key(x["tag"])
            )

            print(f"可用版本: {latest['tag']}")

            if version_key(latest["tag"]) > version_key(cfg[field]):
                warn("发现可用更新")
            else:
                ok("没有检测到更高版本")

        except Exception as e:
            warn(f"{label} 查询失败: {e}")

    print("\nfnpack:")
    print("当前版本:", cfg["FNPACK_VERSION"])

    print("官方平台: https://developer.fnnas.com/")


def download(url, target):

    url_info = urllib.parse.urlsplit(url)

    if url_info.scheme != "https":
        fail("只允许HTTPS下载")

    subprocess.run([
        "curl",
        "-fL",
        "--proto", "=https",
        "--proto-redir", "=https",
        "--retry", "3",
        "--connect-timeout", "20",
        "--max-time", "900",
        "-o", str(target),
        url
    ], check=True)


def download_asset(asset):

    filename = asset["name"]

    if Path(filename).name != filename:
        fail("发布资源文件名异常")

    SOURCES.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(dir=SOURCES) as temp:

        path = Path(temp) / filename

        download(asset["browser_download_url"], path)

        calculated = sha256(path)

        digest = asset.get("digest") or ""

        print("计算SHA256:", calculated)

        if re.fullmatch(r"sha256:[a-fA-F0-9]{64}", digest):

            expected = digest.split(":", 1)[1].lower()

            if calculated != expected:
                fail("GitHub资源digest校验失败")

            ok("GitHub发布资源digest一致")

        else:

            expected = ask("请输入可信来源提供的SHA256")

            if expected:

                if not re.fullmatch(
                    r"[a-fA-F0-9]{64}", expected
                ):
                    fail("SHA256格式错误")

                if calculated != expected.lower():
                    fail("SHA256校验失败")

                ok("指定SHA256校验通过")

            else:

                warn("上游未提供可用的SHA256 digest")
                warn("当前哈希只能作为本次下载的本地锁定值")

                if not confirm("确认信任此发布资源并继续"):
                    fail("用户取消更新")

        target = SOURCES / filename

        if target.exists() and sha256(target) != calculated:
            fail(f"同名缓存内容不同，请检查: {target}")

        if not target.exists():
            os.replace(path, target)

        ok(f"资源已保存: {target}")

        return calculated


def revision(cfg):

    current = cfg["PACKAGE_VERSION"]

    match = re.fullmatch(
        r"\d+\.\d+\.\d+-(\d+)",
        current
    )

    if not match:
        fail("当前FPK版本格式异常")

    return int(match.group(1))


def validate():

    cfg = config()

    required = (
        "TRANSMISSION_VERSION",
        "TRANSMISSION_SHA256",
        "TRGUING_VERSION",
        "TRGUING_SHA256",
        "PACKAGE_VERSION",
        "PACKAGE_ARCH",
        "FNPACK_VERSION",
        "SOURCE_DATE_EPOCH"
    )

    for field in required:

        if not cfg.get(field):
            fail(f"缺少字段: {field}")

    core = cfg["TRANSMISSION_VERSION"]
    web = cfg["TRGUING_VERSION"]

    if not re.fullmatch(r"\d+\.\d+\.\d+", core):
        fail("Transmission版本格式错误")

    if not re.fullmatch(r"v\d+\.\d+\.\d+-ee", web):
        fail("TrguiNG EE版本格式错误")

    if not re.fullmatch(
        re.escape(core) + r"-[1-9]\d*",
        cfg["PACKAGE_VERSION"]
    ):
        fail("FPK版本与Transmission核心版本不匹配")

    if cfg["PACKAGE_ARCH"] != "x86":
        fail("当前仅支持x86架构")

    if not cfg["SOURCE_DATE_EPOCH"].isdigit():
        fail("SOURCE_DATE_EPOCH无效")

    for field in (
        "TRANSMISSION_SHA256",
        "TRGUING_SHA256"
    ):

        if not re.fullmatch(
            r"[a-fA-F0-9]{64}",
            cfg[field]
        ):
            fail(f"{field}格式错误")

    matches = re.findall(
        r"(?m)^version\s*=\s*(\S+)",
        MANIFEST.read_text()
    )

    if matches != [cfg["PACKAGE_VERSION"]]:
        fail("manifest与versions.env版本不一致")

    files = (
        (
            SOURCES / f"transmission-{core}.tar.xz",
            cfg["TRANSMISSION_SHA256"]
        ),
        (
            SOURCES / f"trguing-web-{web}.zip",
            cfg["TRGUING_SHA256"]
        )
    )

    for path, expected in files:

        if path.exists():

            if sha256(path) != expected.lower():
                fail(f"资源SHA256不匹配: {path}")

            ok(path.name)

        else:
            warn(f"资源尚未下载: {path.name}")

    expected = FNPACK_LOCK.read_text().split()[0]

    if not re.fullmatch(r"[a-fA-F0-9]{64}", expected):
        fail("fnpack锁定值格式错误")

    if FNPACK.exists():

        if sha256(FNPACK) != expected.lower():
            fail("fnpack SHA256不匹配")

        ok("fnpack")

    else:
        warn("fnpack尚未安装")

    ok("版本配置检查通过")


def commit_config(action, changes, extra=None):

    before = config()
    target = backup_config()

    try:

        update_env(changes)

        if "PACKAGE_VERSION" in changes:
            sync_manifest(changes["PACKAGE_VERSION"])

        if extra:
            extra()

        validate()

        record(action, before, config(), target)

    except BaseException:

        restore_config(target)
        warn("配置更新失败，已恢复原配置")
        raise

    ok("版本配置保存成功")

    return target


def update_component(component):

    cfg = config()
    items = candidates(component)

    if not items:
        fail("没有找到符合命名规则的发布资源")

    items.sort(
        key=lambda x: version_key(x["tag"]),
        reverse=True
    )

    items = items[:15]

    for i, item in enumerate(items, 1):

        label = " [预发行]" if item["prerelease"] else ""

        print(f"[{i:2}] {item['tag']}{label}")
        print(f"     {item['asset']['name']}")

    print("[ 0] 取消")

    selected = int(ask("选择目标版本", "0"))

    if selected == 0:
        return

    if not 1 <= selected <= len(items):
        fail("选择无效")

    item = items[selected - 1]
    tag = item["tag"]

    if component == "core":

        version = tag.lstrip("v")

        default_rev = (
            revision(cfg) + 1
            if version == cfg["TRANSMISSION_VERSION"]
            else 1
        )

        rev = int(ask("FPK修订号", str(default_rev)))

        changes = {
            "TRANSMISSION_VERSION": version,
            "PACKAGE_VERSION": f"{version}-{rev}"
        }

        hash_field = "TRANSMISSION_SHA256"

    else:

        rev = int(ask(
            "FPK修订号",
            str(revision(cfg) + 1)
        ))

        changes = {
            "TRGUING_VERSION": tag,
            "PACKAGE_VERSION":
                f"{cfg['TRANSMISSION_VERSION']}-{rev}"
        }

        hash_field = "TRGUING_SHA256"

    if rev < 1:
        fail("修订号必须大于0")

    if changes["PACKAGE_VERSION"] == cfg["PACKAGE_VERSION"]:
        fail("请使用新的FPK版本号")

    print("\n目标配置:")

    for key, value in changes.items():
        print(f"{key} = {value}")

    if not confirm("确认下载并更新"):
        return

    changes[hash_field] = download_asset(item["asset"])

    changes["SOURCE_DATE_EPOCH"] = str(
        int(time.time()) // 86400 * 86400
    )

    target = commit_config(
        f"update-{component}",
        changes
    )

    if confirm("现在执行完整构建，失败时恢复旧配置"):

        try:
            build_isolated()

        except BaseException:
            restore_config(target)

            record(
                "rollback-build-failed",
                changes,
                config(),
                target
            )

            warn("构建失败，已恢复旧版本配置")
            raise


def update_fnpack():

    cfg = config()

    version = ask("目标fnpack版本", cfg["FNPACK_VERSION"])

    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        fail("fnpack版本格式错误")

    url = ask("官方Linux amd64二进制HTTPS下载地址")

    expected = ask("可信SHA256")

    if not re.fullmatch(r"[a-fA-F0-9]{64}", expected):
        fail("必须提供可信SHA256")

    expected = expected.lower()

    info = urllib.parse.urlsplit(url)

    if info.scheme != "https" or not info.netloc:
        fail("下载地址无效")

    if info.username or info.password or info.query or info.fragment:
        fail("请使用不含凭据或临时令牌的固定URL")

    if not confirm(f"确认更新fnpack至{version}"):
        return

    with tempfile.TemporaryDirectory() as directory:

        path = Path(directory) / "fnpack"

        download(url, path)

        if sha256(path) != expected:
            fail("fnpack SHA256校验失败")

        header = path.read_bytes()[:20]

        if (
            header[:4] != b"\x7fELF"
            or len(header) < 20
            or header[4] != 2
            or header[5] != 1
            or int.from_bytes(header[18:20], "little") != 62
        ):
            fail("下载资源不是Linux amd64 ELF二进制")

        def extra():

            atomic_write(
                FNPACK_LOCK,
                f"{expected}  fnpack\n"
            )

            atomic_write(FNPACK_URL, url + "\n")

            atomic_write(FNPACK, path.read_bytes())

            FNPACK.chmod(0o755)

        commit_config(
            "update-fnpack",
            {"FNPACK_VERSION": version},
            extra
        )

    ok("fnpack更新完成，请重新验证打包兼容性")


def update_revision():

    cfg = config()

    rev = int(ask(
        "新的FPK修订号",
        str(revision(cfg) + 1)
    ))

    if rev <= revision(cfg):
        fail("新修订号必须大于当前修订号")

    version = f"{cfg['TRANSMISSION_VERSION']}-{rev}"

    if confirm(f"确认修改FPK版本为 {version}"):

        commit_config(
            "update-revision",
            {"PACKAGE_VERSION": version}
        )


def show_history():

    records = read_history()

    if not records:
        print("暂无版本更新记录")
        return

    for item in reversed(records[-30:]):

        print("\n", item["time"])
        print("操作:", item["action"])
        print("旧版本:", item["before"].get("PACKAGE_VERSION", "-"))
        print("新版本:", item["after"].get("PACKAGE_VERSION", "-"))
        print("备份:", item["backup"])


def rollback():

    if not BACKUPS.exists():
        print("没有历史备份")
        return

    items = sorted(
        p for p in BACKUPS.iterdir()
        if p.is_dir() and (p / "files.json").is_file()
    )[::-1][:20]

    if not items:
        print("没有历史备份")
        return

    for i, path in enumerate(items, 1):
        print(f"[{i}] {path.name}")

        for line in (path / "versions.env").read_text().splitlines():
            if line.startswith("PACKAGE_VERSION="):
                print("   ", line)

    print("[0] 取消")

    n = int(ask("选择恢复点", "0"))

    if n == 0:
        return

    if not 1 <= n <= len(items):
        fail("选择无效")

    if not confirm("确认恢复历史配置"):
        return

    before = config()
    current = backup_config()

    try:

        restore_config(items[n - 1])

        validate()

        record(
            "rollback",
            before,
            config(),
            current
        )

    except BaseException:

        restore_config(current)
        raise

    ok("历史版本配置已恢复")
    warn("恢复配置不会自动恢复已生成的FPK，请重新构建")


def build_isolated():

    validate()

    if os.geteuid() != 0:
        fail("完整构建需要root权限")

    cfg = config()

    base = ROOT.parent

    work = Path(tempfile.mkdtemp(
        prefix=f"transmission-build-{cfg['PACKAGE_VERSION']}-",
        dir=base
    ))

    # 仅复制构建所需文件，不复制旧chroot或编译缓存。
    subprocess.run([
        "rsync", "-a",
        "--exclude=*.fpk",
        "--exclude=__pycache__",
        "--exclude=*.pyc",
        "--exclude=/transmission-ee/app/lib/",
        "--exclude=/transmission-ee/app/web/",
        "--exclude=/transmission-ee/app/licenses/",
        "--exclude=/transmission-ee/app/bin/transmission-*",
        str(ROOT / "package") + "/",
        str(work / "package") + "/"
    ], check=True)

    for name in (
        "scripts",
        "locks"
    ):
        shutil.copytree(ROOT / name, work / name)

    for name in (
        "build.sh",
        "versions.env",
        "README.md",
        "CHANGELOG.md"
    ):
        shutil.copy2(ROOT / name, work / name)

    (work / "tools").mkdir()
    (work / "sources").mkdir()

    if FNPACK.is_file():
        shutil.copy2(FNPACK, work / "tools/fnpack")

    for name in (
        f"transmission-{cfg['TRANSMISSION_VERSION']}.tar.xz",
        f"trguing-web-{cfg['TRGUING_VERSION']}.zip"
    ):
        path = SOURCES / name

        if path.is_file():
            shutil.copy2(path, work / "sources" / name)

    print("\n独立构建目录:", work)

    env = os.environ.copy()
    env.setdefault("JOBS", "4")

    subprocess.run(
        ["bash", "./build.sh", "all"],
        cwd=work,
        env=env,
        check=True
    )

    name = (
        f"transmission-ee_{cfg['PACKAGE_VERSION']}_"
        f"{cfg['PACKAGE_ARCH']}.fpk"
    )

    output = work / "output" / name

    if not output.is_file():
        fail("构建未生成目标FPK")

    checksum = sha256(output)

    destination = (
        ROOT / "output" / "version-builds"
        / cfg["PACKAGE_VERSION"]
        / work.name
    )

    destination.mkdir(parents=True)

    shutil.copy2(output, destination / name)

    atomic_write(
        destination / (name + ".sha256"),
        f"{checksum}  {name}\n"
    )

    shutil.copy2(ENV, destination / "versions.env")

    actual = work / "locks/bookworm-packages.current"

    if actual.exists():
        shutil.copy2(actual, destination / actual.name)

    ok("独立构建完成")

    print("FPK:", destination / name)
    print("SHA256:", checksum)
    print("构建目录:", work)


def status():

    cfg = config()

    print(f"\n{CYAN}" + "=" * 48 + RESET)
    print("  Transmission EE · 版本管理中心")
    print(f"{CYAN}" + "=" * 48 + RESET)

    for label, key in (
        ("Transmission", "TRANSMISSION_VERSION"),
        ("TrguiNG EE", "TRGUING_VERSION"),
        ("fnpack", "FNPACK_VERSION"),
        ("FPK版本", "PACKAGE_VERSION"),
        ("架构", "PACKAGE_ARCH")
    ):
        print(f"{label:18} {GREEN}{cfg[key]}{RESET}")


def menu():

    actions = {
        "1": check_updates,
        "2": lambda: update_component("core"),
        "3": lambda: update_component("web"),
        "4": update_fnpack,
        "5": update_revision,
        "6": show_history,
        "7": rollback,
        "8": validate,
        "9": build_isolated
    }

    while True:

        status()

        print("""
[1] 检查上游组件更新
[2] 更新Transmission核心
[3] 更新TrguiNG EE前端
[4] 更新fnpack打包工具
[5] 修改FPK修订版本
[6] 查看版本变更历史
[7] 恢复历史版本配置
[8] 校验当前版本配置
[9] 执行独立完整构建
[0] 退出
""")

        try:

            selected = ask("请选择", "0")

            if selected == "0":
                return

            if selected not in actions:
                warn("无效选项")
            else:
                actions[selected]()

        except (KeyboardInterrupt, EOFError):
            print("\n操作已取消")
            return

        except Exception as e:
            print(f"{RED}[FAIL]{RESET} {e}")

        pause()


def main():

    actions = {
        "check-update": check_updates,
        "update-core": lambda: update_component("core"),
        "update-web": lambda: update_component("web"),
        "update-fnpack": update_fnpack,
        "revision": update_revision,
        "validate": validate,
        "history": show_history,
        "rollback": rollback,
        "build": build_isolated,
        "status": status
    }

    mode = sys.argv[1] if len(sys.argv) > 1 else "menu"

    if mode == "menu":
        menu()
    elif mode in actions:
        actions[mode]()
    else:
        fail(f"未知操作: {mode}")



# RC5-RICH-UI

_plain_menu = menu

try:
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "version_ui",
        ROOT / "scripts/version-ui.py"
    )

    version_ui = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(version_ui)

except ImportError:
    version_ui = None


if version_ui is not None:

    ok = version_ui.success
    warn = version_ui.warning
    ask = version_ui.ask_value
    confirm = version_ui.confirm_value

    def menu():

        actions = {
            "1": check_updates,
            "2": lambda: update_component("core"),
            "3": lambda: update_component("web"),
            "4": update_fnpack,
            "5": update_revision,
            "6": show_history,
            "7": rollback,
            "8": validate,
            "9": build_isolated
        }

        version_ui.run_menu(config, actions)


if __name__ == "__main__":

    try:
        main()

    except KeyboardInterrupt:
        print("\n操作已取消")
        sys.exit(130)

    except Exception as e:
        print(f"{RED}[FAIL]{RESET} {e}", file=sys.stderr)
        sys.exit(1)
