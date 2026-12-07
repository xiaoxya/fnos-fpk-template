#!/bin/bash
set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

APP_ID="${1:?Usage: init-project.sh app-id destination}"
DEST="${2:?Missing destination directory}"

python3 - "$ROOT" "$APP_ID" "$DEST" <<'PYTHON'
import json
import re
import shutil
import sys

from pathlib import Path

root = Path(sys.argv[1]).resolve()
app_id = sys.argv[2]
destination = Path(sys.argv[3]).resolve()

if re.fullmatch(r"[a-z][a-z0-9-]{0,62}", app_id) is None:
    raise SystemExit("Invalid application ID")

if destination.exists():
    raise SystemExit("Destination already exists")

if destination == root or root in destination.parents:
    raise SystemExit("Create application outside template repository")

destination.mkdir(parents=True)

for name in (
    "framework",
    "builder",
    "docs",
    "adapter",
    "reference",
    "tests",
):
    shutil.copytree(
        root / name,
        destination / name,
    )

for name in (
    "package",
    "sources",
    "tools",
    "locks",
    "scripts",
    "output",
    "releases",
):
    (destination / name).mkdir(exist_ok=True)

package = destination / "package" / app_id

for name in (
    "cmd",
    "config",
    "wizard",
    "app/bin",
    "app/ui",
    "app/web",
):
    (package / name).mkdir(parents=True, exist_ok=True)

definition = destination / "adapter/app.toml"

source = definition.read_text()

source = source.replace(
    'id = "example-app"',
    f'id = "{app_id}"',
    1,
)

source = source.replace(
    'name = "Example Application"',
    f'name = "{app_id}"',
    1,
)

source = source.replace(
    'executable = "bin/example-app"',
    f'executable = "bin/{app_id}"',
    1,
)

definition.write_text(source)

(package / "manifest").write_text(
    f"appname = {app_id}\n"
    "version = 0.1.0-1\n"
    f"display_name = {app_id}\n"
    "desc = Native fnOS application\n"
    "platform = x86\n"
    "source = thirdparty\n"
    "maintainer = Miaoist\n"
    "distributor = Miaoist\n"
    "os_min_version = 1.1.3100\n"
)

(package / "config/privilege").write_text(
    json.dumps(
        {"defaults": {"run-as": "package"}},
        indent=4,
    ) + "\n"
)

(destination / "PROJECT-STATUS.env").write_text(
    f"APP_ID={app_id}\n"
    "TEMPLATE_VERSION=0.1.0-dev\n"
    "ADAPTER_IMPLEMENTED=NO\n"
    "PACKAGE_READY=NO\n"
    "NATIVE_FNOS_TEST=PENDING\n"
)

shutil.copy2(
    root / "TEMPLATE-ORIGIN.env",
    destination / "TEMPLATE-ORIGIN.env",
)

shutil.copy2(
    root / ".gitignore",
    destination / ".gitignore",
)

(destination / "README.md").write_text(
    f"# {app_id}\n\n"
    "Generated from fnos-fpk-template.\n\n"
    "Application adapter implementation is required.\n"
    "Do not package or install this scaffold as-is.\n\n"
    "See docs/ADAPTER-CONTRACT.md.\n"
)

(destination / "build.sh").write_text(
    "#!/bin/bash\n"
    "set -euo pipefail\n"
    'echo "[FAIL] Application adapter not implemented" >&2\n'
    "exit 1\n"
)

(destination / "build.sh").chmod(0o755)

print("[OK] Application scaffold:", destination)
print("[INFO] Implement application adapter before packaging")
PYTHON

git -C "$DEST" init -b main

echo "[OK] Independent application repository initialized"
