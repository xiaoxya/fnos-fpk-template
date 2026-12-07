#!/usr/bin/env python3

import http.client
import json
from html.parser import HTMLParser
import re
import os
import secrets
import socket
import subprocess
import tempfile
import time

from pathlib import Path
from http.cookies import SimpleCookie
from urllib.parse import urlencode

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

ORIGIN = "https://nas.example.test"

USER = "gateway-test"

PASSWORD = secrets.token_urlsafe(24)

LOGIN = PREFIX + "/_auth/login"

LOGOUT = PREFIX + "/_auth/logout"

STATUS = PREFIX + "/_auth/status"

WEB = PREFIX + "/transmission/web/"

RPC = PREFIX + "/transmission/rpc"


def check(condition, message):

    if not condition:
        raise RuntimeError(message)

    print("[OK]", message, flush=True)


def free_port():

    with socket.socket() as sock:

        sock.bind(("127.0.0.1", 0))

        return sock.getsockname()[1]


class UnixHTTP(http.client.HTTPConnection):

    def __init__(self, socket_path):

        super().__init__("localhost", timeout=10)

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
    headers=None,
    cookie=None,
):

    headers = dict(headers or {})

    if cookie:
        headers["Cookie"] = cookie

    conn = UnixHTTP(socket_path)

    try:

        conn.request(
            method,
            path,
            body=body,
            headers=headers,
        )

        response = conn.getresponse()

        return (
            response.status,
            {
                k.lower(): v
                for k, v in response.getheaders()
            },
            response.read(),
        )

    finally:

        conn.close()


def wait_backend(process, port):

    for _ in range(100):

        if process.poll() is not None:
            raise RuntimeError(
                "Transmission terminated unexpectedly"
            )

        conn = http.client.HTTPConnection(
            "127.0.0.1",
            port,
            timeout=1,
        )

        try:

            conn.request(
                "GET",
                "/transmission/web/",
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


def wait_gateway(process, socket_path):

    for _ in range(100):

        if process.poll() is not None:
            raise RuntimeError(
                "Gateway terminated unexpectedly"
            )

        if socket_path.is_socket():

            try:

                code, _, _ = request(
                    socket_path,
                    PREFIX + "/health",
                )

                if code == 200:
                    return

            except OSError:

                pass

        time.sleep(0.1)

    raise RuntimeError(
        "Gateway startup timeout"
    )


def stop(process):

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
                "Graceful shutdown failed"
            )



class LoginFormParser(HTMLParser):

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tokens = []

    def handle_starttag(self, tag, attrs):

        if tag.lower() != "input":
            return

        attrs = dict(attrs)

        if attrs.get("name") == "csrf_token":
            self.tokens.append(attrs.get("value", ""))


def extract_csrf_token(body):

    parser = LoginFormParser()

    parser.feed(body.decode("utf-8", errors="replace"))
    parser.close()

    if len(parser.tokens) != 1:
        raise RuntimeError(
            "Expected exactly one CSRF input; "
            f"found {len(parser.tokens)}"
        )

    token = parser.tokens[0]

    if len(token) != 43:
        raise RuntimeError(
            f"Invalid CSRF token length: {len(token)}"
        )

    return token


def main():

    print(
        "===== Gateway v0.5.0 Authentication Test ====="
    )

    with tempfile.TemporaryDirectory(
        prefix="tr-session-"
    ) as tmp:

        root = Path(tmp)

        config = root / "config"

        downloads = root / "downloads"

        socket_path = root / "gateway.sock"

        config.mkdir(mode=0o700)

        downloads.mkdir(mode=0o700)

        rpc_port = free_port()

        peer_port = free_port()

        while peer_port == rpc_port:
            peer_port = free_port()

        settings = {
            "rpc-enabled": True,
            "rpc-bind-address": "127.0.0.1",
            "rpc-port": rpc_port,
            "rpc-authentication-required": True,
            "rpc-username": USER,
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

        with (
            (root / "daemon.log").open("w") as dl,
            (root / "gateway.log").open("w") as gl
        ):

            def start_gateway():

                process = subprocess.Popen(
                    [
                        str(GATEWAY),
                        "--mode", "proxy",
                        "--adapter", "transmission",
                        "--auth", "basic-session",
                        "--public-origin", ORIGIN,
                        "--socket", str(socket_path),
                        "--prefix", PREFIX,
                        "--upstream",
                        f"http://127.0.0.1:{rpc_port}",
                        "--entry",
                        "/transmission/web/",
                        "--title",
                        "Transmission EE",
                    ],
                    stdout=gl,
                    stderr=subprocess.STDOUT,
                )

                return process

            try:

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
                    stdout=dl,
                    stderr=subprocess.STDOUT,
                )

                wait_backend(daemon, rpc_port)

                check(
                    True,
                    "Real Transmission backend",
                )

                gateway = start_gateway()

                wait_gateway(
                    gateway,
                    socket_path,
                )

                check(
                    True,
                    "Authenticated gateway startup",
                )

                def req(path, **kwargs):

                    return request(
                        socket_path,
                        path,
                        **kwargs,
                    )

                def login(
                    password,
                    origin=ORIGIN,
                ):

                    from urllib.parse import urlsplit

                    host = urlsplit(ORIGIN).netloc

                    challenge_path = LOGIN + "?" + urlencode({
                        "gateway_origin": ORIGIN,
                    })

                    code, challenge_headers, body = req(
                        challenge_path,
                        headers={
                            "Host": host,
                            "X-Forwarded-Proto": "http",
                        },
                    )

                    check(
                        code == 200,
                        "Login challenge page",
                    )

                    challenge_token = extract_csrf_token(body)

                    check(
                        len(challenge_token) == 43,
                        "CSRF challenge token",
                    )

                    challenge_cookie = SimpleCookie()

                    challenge_cookie.load(
                        challenge_headers.get(
                            "set-cookie", ""
                        )
                    )

                    check(
                        len(challenge_cookie) == 1,
                        "CSRF challenge cookie",
                    )

                    key = next(iter(challenge_cookie))

                    check(
                        bool(challenge_cookie[key]["secure"]),
                        "HTTPS challenge Secure cookie",
                    )

                    cookie = (
                        f"{key}={challenge_cookie[key].value}"
                    )

                    return req(
                        LOGIN,
                        method="POST",
                        body=urlencode({
                            "username": USER,
                            "password": password,
                            "gateway_origin": ORIGIN,
                            "csrf_token": challenge_token,
                        }),
                        headers={
                            "Host": host,
                            "Origin": origin,
                            "X-Forwarded-Proto": "http",
                            "Content-Type":
                                "application/x-www-form-urlencoded",
                        },
                        cookie=cookie,
                    )

                code, headers, _ = req(
                    PREFIX + "/"
                )

                check(
                    code == 200,
                    "Unauthenticated entry renders login directly",
                )

                code, _, body = req(
                    LOGIN + "?" + urlencode({
                        "gateway_origin": ORIGIN,
                    }),
                    headers={
                        "Host": "nas.example.test",
                        "X-Forwarded-Proto": "http",
                    },
                )

                check(
                    code == 200 and
                    b'autocomplete="current-password"' in body,
                    "Mobile login page",
                )

                code, _, _ = req(
                    RPC,
                    method="POST",
                    body='{"method":"session-get"}',
                    headers={
                        "Origin": ORIGIN,
                        "Content-Type":
                            "application/json",
                    },
                )

                check(
                    code == 401,
                    "Unauthenticated RPC blocked",
                )

                code, _, _ = login(
                    PASSWORD,
                    "https://untrusted.example.test",
                )

                check(
                    code == 403,
                    "Cross-origin login blocked",
                )

                code, _, _ = login(
                    "incorrect-password"
                )

                check(
                    code == 401,
                    "Incorrect password rejected",
                )

                code, headers, _ = login(
                    PASSWORD,
                    origin="null",
                )

                check(
                    code == 303,
                    "Real backend credential validation",
                )

                raw_cookie = headers.get(
                    "set-cookie", ""
                )

                cookie_data = SimpleCookie()

                cookie_data.load(raw_cookie)

                check(
                    len(cookie_data) == 1,
                    "Independent session cookie generated",
                )

                name = next(iter(cookie_data))

                morsel = cookie_data[name]

                check(
                    bool(morsel["httponly"]),
                    "Cookie HttpOnly",
                )

                check(
                    bool(morsel["secure"]),
                    "Cookie Secure",
                )

                check(
                    morsel["samesite"].lower()
                    == "strict",
                    "Cookie SameSite Strict",
                )

                check(
                    morsel["path"] == PREFIX + "/",
                    "Cookie path restricted",
                )

                check(
                    len(morsel.value) == 43,
                    "256-bit random session token",
                )

                cookie = f"{name}={morsel.value}"

                code, _, body = req(
                    STATUS,
                    cookie=cookie,
                )

                check(
                    code == 200 and
                    json.loads(body)["authenticated"],
                    "Application session valid",
                )

                code, _, body = req(
                    WEB,
                    cookie=cookie,
                )

                check(
                    code == 200 and
                    b"TrguiNG" in body,
                    "Authenticated TrguiNG Web",
                )

                code, _, _ = req(
                    WEB + "favicon.png",
                    cookie=cookie,
                )

                check(
                    code == 200,
                    "Authenticated static resource",
                )

                rpc_body = json.dumps({
                    "method": "session-get",
                    "arguments": {},
                })

                rpc_headers = {
                    "Origin": ORIGIN,
                    "Content-Type": "application/json",
                }

                code, denied_headers, denied_body = req(
                    RPC,
                    method="POST",
                    body=rpc_body,
                    cookie=cookie,
                    headers={
                        **rpc_headers,
                        "Origin":
                            "https://untrusted.example.test",
                    },
                )

                print(
                    f"[INFO] Cross-origin RPC HTTP {code}",
                    flush=True,
                )

                expected_denials = {
                    401: b"Application login required",
                    403: (
                        b"Origin rejected",
                        b"Session origin mismatch",
                    ),
                }

                denial = expected_denials.get(code)

                valid_denial = False

                if isinstance(denial, bytes):
                    valid_denial = denial in denied_body

                elif isinstance(denial, tuple):
                    valid_denial = any(
                        message in denied_body
                        for message in denial
                    )

                check(
                    valid_denial,
                    f"Cross-origin RPC blocked (HTTP {code})",
                )

                check(
                    "x-transmission-session-id"
                    not in denied_headers,
                    "Rejected RPC did not expose backend session ID",
                )

                code, _, _ = req(
                    RPC,
                    method="POST",
                    body=rpc_body,
                    cookie=cookie,
                    headers={
                        "Content-Type":
                            "application/json",
                    },
                )

                print(
                    f"[INFO] Missing Origin RPC HTTP {code}",
                    flush=True,
                )

                check(
                    code == 403,
                    f"Missing Origin RPC blocked (HTTP {code})",
                )

                code, _, _ = req(
                    WEB,
                    cookie=cookie,
                    headers={
                        "X-FPK-Transmission-Authorization":
                            "Basic dummy",
                    },
                )

                check(
                    code == 403,
                    "External test authentication blocked",
                )

                code, headers, _ = req(
                    RPC,
                    method="POST",
                    body=rpc_body,
                    cookie=cookie,
                    headers=rpc_headers,
                )

                session_id = headers.get(
                    "x-transmission-session-id",
                )

                check(
                    code == 409 and bool(session_id),
                    "Authenticated RPC 409 handshake",
                )

                rpc_headers[
                    "X-Transmission-Session-Id"
                ] = session_id

                for method in (
                    "session-get",
                    "torrent-get",
                    "session-stats",
                    "group-get",
                ):

                    arguments = {}

                    if method == "torrent-get":

                        arguments["fields"] = [
                            "id",
                            "name",
                            "status",
                        ]

                    code, _, body = req(
                        RPC,
                        method="POST",
                        body=json.dumps({
                            "method": method,
                            "arguments": arguments,
                        }),
                        cookie=cookie,
                        headers=rpc_headers,
                    )

                    check(
                        code == 200 and
                        json.loads(body)["result"]
                        == "success",
                        f"Session RPC {method}",
                    )

                code, _, _ = req(
                    LOGOUT,
                    method="POST",
                    cookie=cookie,
                    headers={
                        "Origin":
                            "https://untrusted.example.test"
                    },
                )

                check(
                    code == 403,
                    "Cross-origin logout blocked",
                )

                code, headers, _ = req(
                    LOGOUT,
                    method="POST",
                    cookie=cookie,
                    headers={
                        "Origin": ORIGIN
                    },
                )

                check(
                    code == 303 and
                    "Max-Age=0" in headers.get(
                        "set-cookie", ""
                    ),
                    "Logout clears session cookie",
                )

                code, _, _ = req(
                    STATUS,
                    cookie=cookie,
                )

                check(
                    code == 401,
                    "Logged-out session invalidated",
                )

                code, headers, _ = login(
                    PASSWORD
                )

                check(
                    code == 303,
                    "Second login successful",
                )

                c = SimpleCookie()

                c.load(
                    headers["set-cookie"]
                )

                key = next(iter(c))

                old_cookie = (
                    f"{key}={c[key].value}"
                )

                stop(gateway)

                check(
                    gateway.returncode == 0,
                    "Gateway graceful shutdown",
                )

                gateway = None

                check(
                    not socket_path.exists(),
                    "Gateway socket removed",
                )

                gateway = start_gateway()

                wait_gateway(
                    gateway,
                    socket_path,
                )

                code, _, _ = req(
                    STATUS,
                    cookie=old_cookie,
                )

                check(
                    code == 401,
                    "Session invalid after gateway restart",
                )

                stop(gateway)

                gateway = None

                stop(daemon)

                daemon = None

            except Exception:

                for name in (
                    "daemon.log",
                    "gateway.log",
                ):

                    path = root / name

                    if path.is_file():

                        print(
                            f"\n===== {name} ====="
                        )

                        print(
                            path.read_text(
                                errors="replace"
                            ).replace(
                                PASSWORD,
                                "[REDACTED]",
                            )
                        )

                raise

            finally:

                try:
                    stop(gateway)
                finally:
                    stop(daemon)

    print()
    print(
        "[OK] All Transmission session tests passed"
    )


if __name__ == "__main__":
    main()
