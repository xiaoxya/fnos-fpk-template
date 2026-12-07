#!/usr/bin/env python3

import os
import platform
import shutil
import subprocess
from pathlib import Path

from rich.console import Console
from rich.panel import Panel
from rich.columns import Columns
from rich.table import Table
from rich.text import Text
from rich.theme import Theme
from rich.prompt import Prompt, Confirm

ROOT = Path(__file__).resolve().parent.parent

THEME = Theme({
    "primary": "#58a6ff",
    "accent": "#39d9b4",
    "success": "#3fb950",
    "warning": "#e3b341",
    "danger": "#f85149",
    "muted": "#8b949e",
    "purple": "#bc8cff"
})

console = Console(
    theme=THEME,
    highlight=False,
    force_terminal=True,
    color_system="truecolor",
    no_color=False,
    width=min(
        96,
        shutil.get_terminal_size().columns
    )
)

TARGET = "amd64"

DISPATCH = ROOT / "scripts/multiarch-build.sh"


def get_version():
    for line in (ROOT / "versions.env").read_text().splitlines():
        if line.startswith("PACKAGE_VERSION="):
            return line.split(
                "=", 1
            )[1].strip().strip("\"'")

    return "unknown"


def wait():
    Prompt.ask(
        "\n[muted]按回车键返回菜单[/muted]",
        default=""
    )


def execute(action, arch):
    console.print(
        f"\n[primary]执行任务: {action} / {arch}[/primary]"
    )

    result = subprocess.run(
        [str(DISPATCH), action, arch],
        cwd=ROOT
    )

    if result.returncode == 0:
        console.print(
            "[success]✓ 操作执行完成[/success]"
        )
    else:
        console.print(
            f"[danger]✗ 执行失败: {result.returncode}[/danger]"
        )

    wait()


def state(path):
    if path.is_file():
        return "[success]● Available[/success]"

    return "[muted]○ Not ready[/muted]"


def arch_panel(arch, version):
    if arch == "amd64":
        daemon = ROOT / "runtime/bin/transmission-daemon"

        fpk = ROOT / (
            f"output/transmission-ee_{version}_x86.fpk"
        )

        color = "primary"
        title = "AMD64 / X86"

    else:
        daemon = ROOT / (
            "runtime/arm64/bin/transmission-daemon"
        )

        fpk = ROOT / (
            f"output/arm/transmission-ee_{version}_arm.fpk"
        )

        color = "accent"
        title = "ARM64 / ARM"

    table = Table.grid(
        padding=(0, 2)
    )

    table.add_column(style="muted")
    table.add_column()

    table.add_row("Core", state(daemon))
    table.add_row("FPK", state(fpk))

    host = platform.machine()

    native = (
        (arch == "amd64" and host == "x86_64")
        or
        (arch == "arm64" and host == "aarch64")
    )

    table.add_row(
        "Mode",
        "Native" if native else "QEMU"
    )

    selected = TARGET in (arch, "all")

    table.add_row(
        "Target",
        "[accent]Selected[/accent]"
        if selected else "[muted]Standby[/muted]"
    )

    return Panel(
        table,
        title=title,
        border_style=color,
        padding=(1, 2)
    )


def menu_panel(title, items, color):
    table = Table.grid(
        padding=(0, 2)
    )

    table.add_column(style=color)
    table.add_column()

    for number, name in items:
        table.add_row(number, name)

    return Panel(
        table,
        title=title,
        border_style=color
    )


def show_packages():
    table = Table(
        title="FPK 安装包列表",
        border_style="primary"
    )

    table.add_column("File")
    table.add_column("Size", justify="right")

    for path in sorted(
        (ROOT / "output").rglob("*.fpk")
    ):
        size = path.stat().st_size / 1024 / 1024

        table.add_row(
            str(path.relative_to(ROOT)),
            f"{size:.2f} MiB"
        )

    console.print(table)
    wait()


def dashboard():
    version = get_version()

    console.clear()

    banner = Text(justify="center")

    banner.append(
        "TRANSMISSION EE\n",
        style="bold primary"
    )

    banner.append(
        "多架构构建管理中心\n",
        style="accent"
    )

    banner.append(
        "RC6 ENGINE / MULTI-ARCHITECTURE",
        style="muted"
    )

    console.print(
        Panel(
            banner,
            border_style="primary",
            padding=(1, 2)
        )
    )

    cards = Table.grid(expand=True)
    cards.add_column(ratio=1)
    cards.add_column(ratio=1)

    cards.add_row(
        arch_panel("amd64", version),
        arch_panel("arm64", version)
    )

    if console.width >= 60:
        console.print(cards)
    else:
        console.print(arch_panel("amd64", version))
        console.print(arch_panel("arm64", version))

    status = Table.grid(
        padding=(0, 2)
    )

    status.add_column(style="muted")
    status.add_column()

    status.add_row(
        "Host",
        platform.machine()
    )

    status.add_row(
        "Target",
        f"[accent]{TARGET.upper()}[/accent]"
    )

    status.add_row(
        "FPK",
        f"[warning]{version}[/warning]"
    )

    status.add_row(
        "Jobs",
        os.environ.get("JOBS", "4")
    )

    console.print(
        Panel(status, border_style="purple")
    )

    console.print(
        menu_panel(
            "架构管理 / ARCHITECTURE",
            [
                ("01", "选择 AMD64"),
                ("02", "选择 ARM64"),
                ("03", "选择全部架构"),
                ("04", "查看构建环境")
            ],
            "primary"
        )
    )

    console.print(
        menu_panel(
            "构建工具 / BUILD TOOLS",
            [
                ("05", "初始化构建环境"),
                ("06", "编译目标核心"),
                ("07", "执行运行回归测试"),
                ("08", "重新打包 FPK"),
                ("09", "执行完整构建"),
                ("10", "验证 FPK 完整性"),
                ("11", "查看安装包列表")
            ],
            "success"
        )
    )

    console.print(
        menu_panel(
            "高级管理 / ADVANCED",
            [
                ("12", "进入组件版本管理中心"),
                ("13", "执行独立无缓存构建"),
                ("14", "生成双架构发布归档")
            ],
            "purple"
        )
    )

    console.print(
        "[danger]00  退出[/danger]"
    )


def main():
    global TARGET

    actions = {
        "04": "status",
        "05": "setup",
        "06": "core",
        "07": "test",
        "08": "package",
        "09": "all",
        "10": "verify"
    }

    while True:
        dashboard()

        choice = Prompt.ask(
            "[accent]❯ 请选择操作[/accent]",
            default="00"
        ).strip().zfill(2)

        if choice == "00":
            break

        if choice in ("01", "02", "03"):
            TARGET = {
                "01": "amd64",
                "02": "arm64",
                "03": "all"
            }[choice]

            continue

        if choice == "11":
            show_packages()
            continue

        if choice == "12":
            subprocess.run(
                [str(ROOT / "build.sh"), "version"],
                cwd=ROOT
            )
            continue

        if choice == "13":
            if Confirm.ask(
                f"独立完整构建 {TARGET}",
                default=False
            ):
                result = subprocess.run(
                    [
                        str(ROOT / "scripts/build-isolated-multiarch.sh"),
                        TARGET
                    ],
                    cwd=ROOT
                )

                console.print(
                    "[success]构建完成[/success]"
                    if result.returncode == 0
                    else "[danger]构建失败[/danger]"
                )

                wait()

            continue

        if choice == "14":
            directory = Prompt.ask("输入双架构构建结果目录")

            if directory.strip():
                subprocess.run(
                    [
                        str(ROOT / "scripts/release-multiarch.sh"),
                        directory
                    ],
                    cwd=ROOT,
                    check=False
                )

            wait()
            continue

        if choice not in actions:
            console.print(
                "[danger]无效操作[/danger]"
            )

            wait()
            continue

        if choice in ("05", "06", "08", "09"):
            if not Confirm.ask(
                f"确认执行 {actions[choice]} / {TARGET}",
                default=False
            ):
                continue

        execute(
            actions[choice],
            TARGET
        )


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        console.print(
            "\n[muted]已退出管理中心[/muted]"
        )
