#!/bin/bash
set -euo pipefail

if python3 -c 'import rich' 2>/dev/null; then
    echo "[OK] Rich终端组件已经安装"
    exit 0
fi

if [ "$EUID" -ne 0 ]; then
    echo "请使用root或sudo执行"
    exit 1
fi

apt-get update

apt-get install -y python3 python3-rich

python3 -c 'import rich'

echo "[OK] Rich终端组件安装完成"
