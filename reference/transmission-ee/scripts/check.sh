#!/bin/bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"

cd "${FPK_PACKAGE_DIR:-$ROOT/package/transmission-ee}"

echo "===== JSON ====="

for F in \
    wizard/install \
    wizard/config \
    config/resource \
    config/privilege \
    app/ui/config
do
    python3 -m json.tool "$F" >/dev/null
    echo "[OK] $F"
done

echo "===== Bash ====="

for F in \
    cmd/* \
    app/bin/service-control \
    app/bin/config-transaction \
    app/bin/gateway-control \
    app/bin/restore-config
do
    bash -n "$F"
    echo "[OK] $F"
done

echo "===== Python ====="

python3 - <<'PY'
import ast
from pathlib import Path

for f in Path("app/bin").glob("*.py"):
    ast.parse(f.read_text())
    print("[OK]", f)
PY

echo "===== Runtime ====="

test -x app/bin/transmission-daemon
test -x app/bin/transmission-remote
test -s app/web/index.html
test -s ICON.PNG
test -s ICON_256.PNG

echo "[OK] 基础检查全部通过"
