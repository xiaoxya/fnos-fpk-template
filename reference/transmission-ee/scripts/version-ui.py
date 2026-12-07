#!/usr/bin/env python3

import os
import sys
import shutil
import platform
import subprocess
from pathlib import Path

from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text
from rich.align import Align
from rich.rule import Rule
from rich.columns import Columns
from rich.prompt import Prompt
from rich.theme import Theme

ROOT = Path(__file__).resolve().parent.parent

THEME = Theme({
    "primary": "bold #58a6ff",
    "accent": "bold #39d9b4",
    "success": "bold #3fb950",
    "warning": "bold #e3b341",
    "danger": "bold #f85149",
    "muted": "#8b949e",
    "purple": "bold #bc8cff",
    "body": "#e6edf3"
})


console = Console(
    theme=THEME,
    highlight=False,
    force_terminal=True,
    color_system="truecolor",
    no_color=False,
    width=min(96, shutil.get_terminal_size().columns)
)

def git_branch():
    try:
        result = subprocess.run(
            ["git", "-C", str(ROOT),
             "branch", "--show-current"],
            capture_output=True,
            text=True,
            timeout=5
        )
        return result.stdout.strip() or "detached"
    except Exception:
        return "unknown"


def os_name():
    try:
        for line in Path("/etc/os-release").read_text().splitlines():
            if line.startswith("PRETTY_NAME="):
                return line.split("=", 1)[1].strip('"')
    except OSError:
        pass

    return platform.system()


def version_card(label, value, color):
    content = Text()
    content.append(label + "\n", style="muted")
    content.append(str(value), style=f"bold {color}")

    return Panel(
        content,
        border_style=color,
        box=box.ROUNDED,
        padding=(0, 2),
        expand=True
    )


def menu_row(number, label, detail, color):
    return (
        Text(f" {number:02d} ", style=f"bold {color}"),
        Text(label, style="body"),
        Text(detail, style="muted")
    )


def menu_group(title, subtitle, color, items):
    table = Table.grid(
        expand=True,
        padding=(0, 1)
    )

    table.add_column(width=5)
    table.add_column(ratio=1)

    wide = console.width >= 72

    if wide:
        table.add_column(justify="right")

    for number, label, detail in items:
        row = menu_row(number, label, detail, color)
        table.add_row(*(row if wide else row[:2]))

    return Panel(
        table,
        title=Text(title, style=f"bold {color}"),
        subtitle=Text(subtitle, style="muted"),
        title_align="left",
        border_style=color,
        box=box.ROUNDED,
        padding=(0, 1)
    )


def dashboard(cfg):
    if console.is_terminal:
        console.clear()

    banner = Text(justify="center")

    banner.append(
        "TRANSMISSION EE\n",
        style="bold #58a6ff"
    )

    banner.append(
        "交互式版本管理中心\n",
        style="bold #39d9b4"
    )

    banner.append(
        "RC5 ENGINE  /  BUILD MANAGEMENT",
        style="muted"
    )

    console.print(
        Panel(
            banner,
            border_style="#58a6ff",
            box=box.DOUBLE,
            padding=(1, 2)
        )
    )

    cards = [
        version_card(
            "TRANSMISSION",
            cfg["TRANSMISSION_VERSION"],
            "#58a6ff"
        ),
        version_card(
            "TRGUING EE",
            cfg["TRGUING_VERSION"],
            "#bc8cff"
        ),
        version_card(
            "FPK RELEASE",
            cfg["PACKAGE_VERSION"],
            "#3fb950"
        ),
        version_card(
            "FNPACK",
            cfg["FNPACK_VERSION"],
            "#e3b341"
        )
    ]

    if console.width >= 60:
        for i in (0, 2):
            grid = Table.grid(expand=True)
            grid.add_column(ratio=1)
            grid.add_column(ratio=1)
            grid.add_row(cards[i], cards[i + 1])
            console.print(grid)
    else:
        for card in cards:
            console.print(card)

    info = Text(justify="center")

    info.append(os_name(), style="muted")
    info.append("  |  ", style="muted")
    info.append(platform.machine(), style="primary")
    info.append("  |  ", style="muted")
    info.append("Git: " + git_branch(), style="purple")
    info.append("  |  ", style="muted")
    info.append(
        cfg.get("RELEASE_CHANNEL", "candidate").upper(),
        style="warning"
    )

    console.print(info)
    console.print()

    console.print(menu_group(
        "组件更新",
        "COMPONENTS",
        "#58a6ff",
        [
            (1, "检查上游组件更新", "CHECK"),
            (2, "更新 Transmission 核心", "CORE"),
            (3, "更新 TrguiNG EE 前端", "WEB"),
            (4, "更新 fnpack 打包工具", "TOOL")
        ]
    ))

    console.print(menu_group(
        "版本管理",
        "MANAGEMENT",
        "#bc8cff",
        [
            (5, "修改 FPK 修订版本", "VERSION"),
            (6, "查看版本变更历史", "HISTORY"),
            (7, "恢复历史版本配置", "ROLLBACK")
        ]
    ))

    console.print(menu_group(
        "构建工具",
        "BUILD TOOLS",
        "#3fb950",
        [
            (8, "校验当前版本配置", "VERIFY"),
            (9, "执行独立完整构建", "BUILD")
        ]
    ))

    console.print(
        Text(" [00] 退出版本管理中心", style="danger")
    )

    console.print(
        Rule(style="#30363d")
    )

    console.print(
        Align.center(
            Text(
                "Transmission EE · RC5 · Debian 12 / 13",
                style="muted"
            )
        )
    )


ACTION_NAMES = {
    "1": "检查上游组件更新",
    "2": "更新 Transmission 核心",
    "3": "更新 TrguiNG EE 前端",
    "4": "更新 fnpack 打包工具",
    "5": "修改 FPK 修订版本",
    "6": "查看版本变更历史",
    "7": "恢复历史版本配置",
    "8": "校验当前版本配置",
    "9": "执行独立完整构建"
}


def success(message):
    console.print(
        Text(f"  ✓ {message}", style="success")
    )


def warning(message):
    console.print(
        Text(f"  ! {message}", style="warning")
    )


def error(message):
    console.print(
        Panel(
            Text(str(message), style="danger"),
            title="[danger]操作失败[/danger]",
            border_style="#f85149",
            box=box.ROUNDED
        )
    )


def ask_value(message, default=""):
    prompt = Text(
        "❯ " + message,
        style="accent"
    )

    return Prompt.ask(
        prompt,
        default=str(default) if default else None,
        console=console
    ).strip()


def confirm_value(message):
    value = Prompt.ask(
        Text("❯ " + message + " [y/N]", style="warning"),
        default="n",
        console=console,
        show_default=False
    )

    return value.strip().lower() in ("y", "yes")


def wait_return():
    console.print()
    console.input(
        Text("按 Enter 返回版本管理中心...", style="muted")
    )


def run_menu(config_reader, actions):
    while True:
        try:
            dashboard(config_reader())

            choice = Prompt.ask(
                Text("❯ 请选择操作", style="accent"),
                default="00",
                console=console
            ).strip()

            if choice.isdigit():
                choice = str(int(choice))

            if choice == "0":
                console.print(
                    Panel(
                        Text(
                            "已退出版本管理中心",
                            style="accent",
                            justify="center"
                        ),
                        border_style="#39d9b4"
                    )
                )
                return

            if choice not in actions:
                warning("请输入 00-09 之间的选项")
                wait_return()
                continue

            if console.is_terminal:
                console.clear()

            console.print(
                Panel(
                    Text(
                        ACTION_NAMES[choice],
                        style="bold #58a6ff",
                        justify="center"
                    ),
                    border_style="#58a6ff",
                    subtitle=f"OPERATION {int(choice):02d}"
                )
            )

            console.print()

            try:
                actions[choice]()
            except KeyboardInterrupt:
                warning("操作已取消")
            except Exception as exc:
                error(exc)

            wait_return()

        except (KeyboardInterrupt, EOFError):
            console.print()
            warning("已退出版本管理中心")
            return
