#!/usr/bin/env python3

import os
import sys
import json
import time
import base64
import socket
import secrets
import signal
import tempfile
import subprocess
import urllib.request
import urllib.error

from pathlib import Path
from html.parser import HTMLParser
from urllib.parse import urljoin

ROOT = Path(__file__).resolve().parent.parent

APP = Path(os.environ.get(
    "FPK_APP_DIR",
    str(ROOT / "package/transmission-ee/app")
)).resolve()

DAEMON = APP / "bin/transmission-daemon"


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class Assets(HTMLParser):
    def __init__(self):
        super().__init__()
        self.files = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)

        if tag == "script" and attrs.get("src"):
            self.files.append(attrs["src"])

        elif tag == "link" and attrs.get("href"):
            self.files.append(attrs["href"])


with tempfile.TemporaryDirectory(
    prefix="transmission-rpc-"
) as directory:

    temp = Path(directory)

    config = temp / "config"
    download = temp / "downloads"

    config.mkdir(mode=0o700)
    download.mkdir(mode=0o700)

    port = free_port()
    peer_port = free_port()

    while peer_port == port:
        peer_port = free_port()

    password = secrets.token_hex(16)

    settings = {
        "rpc-enabled": True,
        "rpc-bind-address": "127.0.0.1",
        "rpc-port": port,
        "rpc-url": "/transmission/",
        "rpc-authentication-required": True,
        "rpc-username": "test",
        "rpc-password": password,
        "rpc-whitelist-enabled": True,
        "rpc-whitelist": "127.0.0.1",
        "rpc-host-whitelist-enabled": True,
        "peer-port": peer_port,
        "peer-port-random-on-start": False,
        "download-dir": str(download),
        "incomplete-dir-enabled": False,
        "dht-enabled": False,
        "pex-enabled": False,
        "lpd-enabled": False,
        "port-forwarding-enabled": False
    }

    settings_file = config / "settings.json"

    settings_file.write_text(json.dumps(settings))
    settings_file.chmod(0o600)

    env = os.environ.copy()

    env.pop("LD_PRELOAD", None)

    env["TRANSMISSION_WEB_HOME"] = str(APP / "web")
    env["LD_LIBRARY_PATH"] = str(APP / "lib")

    log = (temp / "daemon.log").open("w+")

    process = subprocess.Popen(
        [
            str(DAEMON),
            "--foreground",
            "--config-dir",
            str(config)
        ],
        env=env,
        stdout=log,
        stderr=subprocess.STDOUT
    )

    base = f"http://127.0.0.1:{port}"
    web = base + "/transmission/web/"
    rpc_url = base + "/transmission/rpc"

    auth = base64.b64encode(
        f"test:{password}".encode()
    ).decode()

    def request(url, data=None, headers=None):
        req = urllib.request.Request(
            url,
            data=data,
            headers=headers or {}
        )

        try:
            with urllib.request.urlopen(
                req, timeout=5
            ) as response:
                return (
                    response.status,
                    response.headers,
                    response.read()
                )

        except urllib.error.HTTPError as e:
            return e.code, e.headers, e.read()

    try:

        for attempt in range(30):

            if process.poll() is not None:
                raise RuntimeError("Daemon异常退出")

            try:
                status, _, _ = request(web)

                if status == 401:
                    break

            except OSError:
                pass

            time.sleep(1)

        else:
            raise RuntimeError("Daemon启动超时")

        print("[OK] HTTP 401认证保护")

        headers = {
            "Authorization": "Basic " + auth
        }

        status, _, html = request(
            web,
            headers=headers
        )

        assert status == 200

        print("[OK] Web HTML")

        assets = Assets()
        assets.feed(html.decode())

        for asset in assets.files:

            url = urljoin(web, asset)

            if not url.startswith(base + "/"):
                continue

            status, _, _ = request(
                url,
                headers=headers
            )

            assert status == 200, asset

            print("[OK] Web资源", asset)

        rpc_headers = dict(headers)

        rpc_headers["Content-Type"] = "application/json"

        payload = json.dumps(
            {"method": "session-get"}
        ).encode()

        status, response_headers, _ = request(
            rpc_url,
            payload,
            rpc_headers
        )

        assert status == 409

        sid = response_headers.get(
            "X-Transmission-Session-Id"
        )

        assert sid

        rpc_headers["X-Transmission-Session-Id"] = sid

        print("[OK] RPC Session ID")

        def rpc(method, arguments=None):

            data = json.dumps({
                "method": method,
                "arguments": arguments or {}
            }).encode()

            status, _, body = request(
                rpc_url,
                data,
                rpc_headers
            )

            assert status == 200, method

            result = json.loads(body)

            assert result.get("result") == "success", result

            print("[OK]", method)

            return result.get("arguments", {})

        info = rpc("session-get")

        print("Core:", info.get("version"))
        print("RPC:", info.get("rpc-version"))
        print("RPC SemVer:", info.get("rpc-version-semver"))

        expected = os.environ.get(
            "TRANSMISSION_VERSION",
            "4.1.4"
        )

        assert info.get(
            "version", ""
        ).split()[0] == expected

        rpc(
            "torrent-get",
            {"fields": ["id", "name", "status"]}
        )

        rpc("session-stats")
        rpc("group-get")

        process.send_signal(signal.SIGTERM)

        process.wait(timeout=60)

        assert process.returncode == 0

        saved = json.loads(
            settings_file.read_text()
        )

        assert saved["rpc-port"] == port

        print("[OK] 优雅退出及配置保存")

    except Exception:

        log.flush()
        log.seek(0)

        print(log.read(), file=sys.stderr)

        raise

    finally:

        if process.poll() is None:

            process.terminate()

            try:
                process.wait(timeout=60)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()

        log.close()

print("[OK] RPC回归测试全部通过")
