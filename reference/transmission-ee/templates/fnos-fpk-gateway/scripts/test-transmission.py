#!/usr/bin/env python3

import base64
import html
import http.client
import json
import os
import re
import secrets
import socket
import subprocess
import tempfile
import time

from pathlib import Path
from urllib.parse import urljoin

ROOT = Path(__file__).resolve().parents[3]

APP = Path(
    os.environ.get(
        "FPK_APP",
        ROOT / "package/transmission-ee/app"
    )
)

GATEWAY = Path(
    os.environ.get(
        "GATEWAY_BIN",
        ROOT / "templates/fnos-fpk-gateway/dist/amd64/fnos-fpk-gateway"
    )
)

PREFIX = "/app/transmission-ee"

USERNAME = "gateway-test"

PASSWORD = secrets.token_urlsafe(24)

AUTH = "Basic " + base64.b64encode(
    f"{USERNAME}:{PASSWORD}".encode()
).decode()


def require(condition, message):

    if not condition:
        raise RuntimeError(message)


def passed(message):
    print(f"[OK] {message}", flush=True)


def free_port():

    with socket.socket() as sock:

        sock.bind(("127.0.0.1", 0))

        return sock.getsockname()[1]


class UnixHTTPConnection(http.client.HTTPConnection):

    def __init__(self, socket_path):

        super().__init__(
            "localhost",
            timeout=10
        )

        self.socket_path = str(socket_path)

    def connect(self):

        self.sock = socket.socket(
            socket.AF_UNIX,
            socket.SOCK_STREAM
        )

        self.sock.settimeout(10)

        self.sock.connect(self.socket_path)


def request(
    socket_path,
    path,
    method="GET",
    body=None,
    authenticated=True,
    headers=None,
):

    req_headers = dict(headers or {})

    if authenticated:
        req_headers[
            "X-FPK-Transmission-Authorization"
        ] = AUTH

    conn = UnixHTTPConnection(socket_path)

    try:

        conn.request(
            method,
            path,
            body=body,
            headers=req_headers,
        )

        response = conn.getresponse()

        return (
            response.status,
            dict(
                (k.lower(), v)
                for k, v in response.getheaders()
            ),
            response.read(),
        )

    finally:

        conn.close()


def wait_backend(process, port):

    for _ in range(100):

        if process.poll() is not None:
            raise RuntimeError(
                "Transmission exited during startup"
            )

        conn = http.client.HTTPConnection(
            "127.0.0.1",
            port,
            timeout=1
        )

        try:

            conn.request(
                "GET",
                "/transmission/web/"
            )

            response = conn.getresponse()

            if response.status == 401:
                return

        except OSError:

            pass

        finally:

            conn.close()

        time.sleep(0.1)

    raise RuntimeError(
        "Transmission startup timeout"
    )


def stop_process(process):

    if process is None:
        return

    if process.poll() is None:

        process.terminate()

        try:

            process.wait(timeout=20)

        except subprocess.TimeoutExpired:

            process.kill()
            process.wait()
            raise RuntimeError(
                "Process graceful shutdown failed"
            )


def main():

    print("===== Real Transmission Gateway Test =====")

    require(
        (APP / "bin/transmission-daemon").is_file(),
        "Missing Transmission daemon"
    )

    require(
        (APP / "web/index.html").is_file(),
        "Missing TrguiNG Web resources"
    )

    with tempfile.TemporaryDirectory(
        prefix="tr-gateway-"
    ) as temp:

        root = Path(temp)

        config = root / "config"
        downloads = root / "downloads"

        config.mkdir(mode=0o700)

        downloads.mkdir(mode=0o700)

        socket_path = root / "app.sock"

        rpc_port = free_port()

        peer_port = free_port()

        while peer_port == rpc_port:
            peer_port = free_port()

        settings = {
            "rpc-enabled": True,
            "rpc-bind-address": "127.0.0.1",
            "rpc-port": rpc_port,
            "rpc-authentication-required": True,
            "rpc-username": USERNAME,
            "rpc-password": PASSWORD,
            "rpc-whitelist-enabled": False,
            "rpc-host-whitelist-enabled": False,
            "peer-port": peer_port,
            "peer-port-random-on-start": False,
            "download-dir": str(downloads),
            "incomplete-dir-enabled": False,
            "port-forwarding-enabled": False,
            "dht-enabled": False,
            "pex-enabled": False,
            "lpd-enabled": False,
            "start-added-torrents": False,
        }

        config_file = config / "settings.json"

        config_file.write_text(
            json.dumps(settings)
        )

        config_file.chmod(0o600)

        env = os.environ.copy()

        env["TRANSMISSION_WEB_HOME"] = str(
            APP / "web"
        )

        daemon = None
        gateway = None

        try:

            with (
                (root / "daemon.log").open("w") as daemon_log,
                (root / "gateway.log").open("w") as gateway_log
            ):

                daemon = subprocess.Popen(
                    [
                        str(
                            APP / "bin/transmission-daemon"
                        ),
                        "--foreground",
                        "--config-dir",
                        str(config),
                    ],
                    env=env,
                    stdout=daemon_log,
                    stderr=subprocess.STDOUT,
                )

                wait_backend(daemon, rpc_port)

                passed("Transmission temporary backend")

                gateway = subprocess.Popen(
                    [
                        str(GATEWAY),
                        "--mode", "proxy",
                        "--adapter", "transmission",
                        "--socket", str(socket_path),
                        "--prefix", PREFIX,
                        "--upstream",
                        f"http://127.0.0.1:{rpc_port}",
                        "--entry", "/transmission/web/",
                        "--title", "Transmission EE",
                    ],
                    stdout=gateway_log,
                    stderr=subprocess.STDOUT,
                )

                for _ in range(100):

                    require(
                        gateway.poll() is None,
                        "Gateway exited during startup"
                    )

                    if socket_path.is_socket():
                        break

                    time.sleep(0.1)

                require(
                    socket_path.is_socket(),
                    "Gateway socket startup failed"
                )

                passed("Transmission Gateway startup")

                status, headers, body = request(
                    socket_path,
                    PREFIX + "/health",
                    authenticated=False,
                )

                require(
                    status == 200,
                    "Gateway health failed"
                )

                passed("Gateway health")

                status, headers, body = request(
                    socket_path,
                    PREFIX + "/",
                    authenticated=False,
                )

                require(
                    status == 307,
                    "Gateway entry redirect failed"
                )

                require(
                    headers.get("location")
                    == PREFIX + "/transmission/web/",
                    "Gateway redirect path mismatch"
                )

                passed("Gateway Web entry redirect")

                status, headers, body = request(
                    socket_path,
                    PREFIX + "/transmission/web/",
                    authenticated=False,
                    headers={
                        "Authorization":
                            "Bearer dummy-fnos-token",
                        "Cookie":
                            "fnos-session=dummy"
                    },
                )

                require(
                    status == 401,
                    "Unauthenticated request not rejected"
                )

                passed("Unauthenticated access rejected")

                status, headers, body = request(
                    socket_path,
                    PREFIX + "/transmission/web/",
                )

                require(
                    status == 200,
                    f"Authenticated Web returned {status}"
                )

                page = body.decode(
                    "utf-8",
                    errors="replace"
                )

                require(
                    "TrguiNG" in page,
                    "Unexpected Web page"
                )

                passed("Authenticated TrguiNG HTML")

                assets = re.findall(
                    r'(?:src|href)="([^"]+)"',
                    page
                )

                for asset in assets:

                    asset = html.unescape(asset)

                    if asset.startswith(
                        ("http:", "https:", "data:", "#")
                    ):
                        continue

                    uri = urljoin(
                        PREFIX + "/transmission/web/",
                        asset
                    )

                    require(
                        uri.startswith(
                            PREFIX + "/transmission/web/"
                        ),
                        f"Asset escaped Web prefix: {asset}"
                    )

                    status, _, body = request(
                        socket_path,
                        uri
                    )

                    require(
                        status == 200 and bool(body),
                        f"Asset failed: {asset}, HTTP {status}"
                    )

                    passed(f"Web asset: {asset}")

                rpc_path = urljoin(
                    PREFIX + "/transmission/web/",
                    "../rpc"
                )

                require(
                    rpc_path
                    == PREFIX + "/transmission/rpc",
                    "Relative RPC resolution failed"
                )

                passed("Relative RPC URL resolution")

                rpc_body = json.dumps({
                    "method": "session-get",
                    "arguments": {}
                })

                status, headers, body = request(
                    socket_path,
                    rpc_path,
                    method="POST",
                    body=rpc_body,
                    headers={
                        "Content-Type":
                            "application/json"
                    }
                )

                require(
                    status == 409,
                    f"Expected RPC 409, got {status}"
                )

                session = headers.get(
                    "x-transmission-session-id"
                )

                require(
                    bool(session),
                    "Missing RPC Session ID"
                )

                passed("Real Transmission HTTP 409 handshake")

                methods = [
                    "session-get",
                    "torrent-get",
                    "session-stats",
                    "group-get",
                ]

                for method in methods:

                    arguments = {}

                    if method == "torrent-get":
                        arguments["fields"] = [
                            "id",
                            "name",
                            "status",
                        ]

                    payload = json.dumps({
                        "method": method,
                        "arguments": arguments,
                    })

                    status, headers, body = request(
                        socket_path,
                        rpc_path,
                        method="POST",
                        body=payload,
                        headers={
                            "Content-Type":
                                "application/json",
                            "X-Transmission-Session-Id":
                                session,
                        },
                    )

                    require(
                        status == 200,
                        f"{method}: HTTP {status}"
                    )

                    result = json.loads(body)

                    require(
                        result.get("result") == "success",
                        f"{method}: RPC failed"
                    )

                    passed(f"RPC {method}")

                    if method == "session-get":

                        args = result.get(
                            "arguments", {}
                        )

                        print(
                            "Core:",
                            args.get("version")
                        )

                        print(
                            "RPC:",
                            args.get("rpc-version")
                        )

                status, _, _ = request(
                    socket_path,
                    PREFIX + "/admin"
                )

                require(
                    status == 404,
                    "Unexpected backend path allowed"
                )

                passed("Unrelated backend path rejected")

                status, _, _ = request(
                    socket_path,
                    rpc_path,
                    method="GET"
                )

                require(
                    status == 405,
                    "RPC method restriction failed"
                )

                passed("RPC method restriction")

                stop_process(gateway)

                require(
                    gateway.returncode == 0,
                    "Gateway returned nonzero status"
                )

                gateway = None

                require(
                    not socket_path.exists(),
                    "Gateway socket not removed"
                )

                passed("Gateway graceful shutdown")

                stop_process(daemon)

                require(
                    daemon.returncode == 0,
                    "Transmission returned nonzero status"
                )

                daemon = None

                passed("Transmission graceful shutdown")

        except Exception:

            for name in (
                "daemon.log",
                "gateway.log",
            ):

                logfile = root / name

                if logfile.is_file():

                    print(f"\n===== {name} =====")

                    content = logfile.read_text(
                        errors="replace"
                    )

                    print(
                        content.replace(
                            PASSWORD,
                            "[REDACTED]"
                        )
                    )

            raise

        finally:

            try:
                stop_process(gateway)
            finally:
                stop_process(daemon)

    print()
    passed("All real Transmission Gateway tests passed")


if __name__ == "__main__":
    main()
