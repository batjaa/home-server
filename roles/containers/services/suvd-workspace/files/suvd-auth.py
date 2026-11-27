#!/usr/bin/env python3
"""Form-login forward-auth for suvd.batjaa.site.

Listens on localhost. Nginx auth_request hits /verify; the browser uses
/_suvd-auth/login. Reuses the existing bcrypt htpasswd. Never logs secrets.
"""
from __future__ import annotations

import hmac
import hashlib
import html
import os
import posixpath
import secrets
import sys
import time
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

LISTEN = os.environ.get("SUVD_AUTH_LISTEN", "127.0.0.1")
PORT = int(os.environ.get("SUVD_AUTH_PORT", "4181"))
HTPASSWD = os.environ.get(
    "SUVD_AUTH_HTPASSWD", "/opt/docker/data/swag/nginx/.htpasswd_suvd"
)
SECRET_FILE = os.environ.get("SUVD_AUTH_SECRET_FILE", "/etc/suvd-auth/session-secret")
COOKIE_NAME = os.environ.get("SUVD_AUTH_COOKIE", "__Host-_suvd_auth")
TTL_DAYS = int(os.environ.get("SUVD_AUTH_TTL_DAYS", "30"))
TTL_SECONDS = TTL_DAYS * 24 * 60 * 60


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def load_secret() -> bytes:
    with open(SECRET_FILE, "rb") as fh:
        secret = fh.read().strip()
    if len(secret) < 32:
        raise SystemExit("session secret is too short")
    return secret


def load_users() -> dict[str, str]:
    users: dict[str, str] = {}
    with open(HTPASSWD, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#") or ":" not in line:
                continue
            name, hashed = line.split(":", 1)
            users[name] = hashed
    return users


def verify_password(username: str, password: str) -> bool:
    try:
        users = load_users()
    except OSError:
        log("htpasswd unreadable")
        return False
    hashed = users.get(username)
    if not hashed:
        return False
    try:
        from passlib.hash import bcrypt
        return bcrypt.verify(password, hashed)
    except (ValueError, TypeError, ImportError):
        return False


def sign(payload: str, secret: bytes) -> str:
    return hmac.new(secret, payload.encode(), hashlib.sha256).hexdigest()


def make_token(username: str, secret: bytes, now: int | None = None) -> str:
    exp = int(now if now is not None else time.time()) + TTL_SECONDS
    payload = f"v1|{exp}|{username}"
    return f"{payload}|{sign(payload, secret)}"


def parse_token(token: str, secret: bytes) -> str | None:
    parts = token.split("|")
    if len(parts) != 4 or parts[0] != "v1":
        return None
    _, exp_s, username, mac = parts
    try:
        exp = int(exp_s)
    except ValueError:
        return None
    if not username or "/" in username or "\\" in username:
        return None
    payload = f"v1|{exp}|{username}"
    if not hmac.compare_digest(mac, sign(payload, secret)):
        return None
    if exp < int(time.time()):
        return None
    return username


def safe_redirect(value: str | None) -> str:
    if not value:
        return "/"
    raw = value.strip()
    if not raw.startswith("/") or raw.startswith("//") or raw.startswith("/\\"):
        return "/"
    if "://" in raw or "\\" in raw:
        return "/"
    path = urlparse(raw).path or "/"
    normalized = posixpath.normpath(path)
    if not normalized.startswith("/") or normalized.startswith("//"):
        return "/"
    if normalized.startswith("/_suvd-auth"):
        return "/"
    query = urlparse(raw).query
    return f"{path}?{query}" if query else path


LOGIN_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Suvd workspace</title>
  <style>
    :root {{ color-scheme: light; }}
    body {{
      margin: 0; min-height: 100vh; display: grid; place-items: center;
      font-family: ui-sans-serif, system-ui, sans-serif;
      background: #f3efe8; color: #1c1917;
    }}
    form {{
      width: min(100% - 2rem, 22rem); background: #fff;
      padding: 1.75rem; border-radius: 1rem;
      box-shadow: 0 10px 30px rgba(28, 25, 23, 0.08);
    }}
    h1 {{ font-size: 1.35rem; margin: 0 0 0.35rem; }}
    p.sub {{ margin: 0 0 1.25rem; color: #57534e; }}
    label {{ display: block; font-size: 0.9rem; margin: 0.75rem 0 0.3rem; }}
    input {{
      width: 100%; box-sizing: border-box; padding: 0.7rem 0.75rem;
      border: 1px solid #d6d3d1; border-radius: 0.5rem; font-size: 1rem;
    }}
    button {{
      margin-top: 1.25rem; width: 100%; padding: 0.8rem;
      border: 0; border-radius: 0.5rem; background: #1c1917; color: #fff;
      font-size: 1rem; cursor: pointer;
    }}
    .err {{ color: #b91c1c; margin: 0 0 0.75rem; }}
  </style>
</head>
<body>
  <form method="post" action="/_suvd-auth/login" autocomplete="on">
    <h1>Suvd workspace</h1>
    <p class="sub">Sign in to continue.</p>
    {error}
    <input type="hidden" name="redirect" value="{redirect}">
    <label for="username">Username</label>
    <input id="username" name="username" type="text" autocomplete="username" required autofocus>
    <label for="password">Password</label>
    <input id="password" name="password" type="password" autocomplete="current-password" required>
    <button type="submit">Sign in</button>
  </form>
</body>
</html>
"""


def login_html(redirect: str, error: bool) -> bytes:
    err = '<p class="err">That username or password is not right.</p>' if error else ""
    return LOGIN_PAGE.format(
        error=err, redirect=html.escape(redirect, quote=True)
    ).encode()


class Handler(BaseHTTPRequestHandler):
    secret: bytes = b""

    def log_message(self, fmt: str, *args) -> None:
        log("%s - %s" % (self.address_string(), fmt % args))

    def _cookie(self) -> str | None:
        raw = self.headers.get("Cookie", "")
        if not raw:
            return None
        cookie = SimpleCookie()
        try:
            cookie.load(raw)
        except (TypeError, ValueError):
            return None
        morsel = cookie.get(COOKIE_NAME)
        return morsel.value if morsel else None

    def _set_cookie(self, token: str) -> None:
        parts = [
            f"{COOKIE_NAME}={token}",
            "Path=/",
            "Secure",
            "HttpOnly",
            "SameSite=Lax",
            f"Max-Age={TTL_SECONDS}",
        ]
        self.send_header("Set-Cookie", "; ".join(parts))

    def _clear_cookie(self) -> None:
        self.send_header(
            "Set-Cookie",
            f"{COOKIE_NAME}=; Path=/; Secure; HttpOnly; SameSite=Lax; Max-Age=0",
        )

    def do_HEAD(self) -> None:  # noqa: N802
        self._handle(write_body=False)

    def do_GET(self) -> None:  # noqa: N802
        self._handle(write_body=True)

    def _handle(self, write_body: bool) -> None:
        path = urlparse(self.path).path
        if path == "/health":
            body = b"ok"
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if write_body:
                self.wfile.write(body)
            return
        if path == "/verify":
            user = parse_token(self._cookie() or "", self.secret)
            self.send_response(200 if user else 401)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return
        if path == "/logout":
            self.send_response(302)
            self._clear_cookie()
            self.send_header("Location", "/_suvd-auth/login")
            self.end_headers()
            return
        if path == "/login":
            qs = parse_qs(urlparse(self.path).query)
            redirect = safe_redirect((qs.get("redirect") or ["/"])[0])
            body = login_html(redirect, error=False)
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if write_body:
                self.wfile.write(body)
            return
        self.send_response(404)
        self.end_headers()

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path != "/login":
            self.send_response(404)
            self.end_headers()
            return
        length = int(self.headers.get("Content-Length") or "0")
        if length < 0 or length > 4096:
            self.send_response(413)
            self.end_headers()
            return
        raw = self.rfile.read(length).decode("utf-8", "replace")
        form = parse_qs(raw, keep_blank_values=True)
        username = (form.get("username") or [""])[0]
        password = (form.get("password") or [""])[0]
        redirect = safe_redirect((form.get("redirect") or ["/"])[0])
        if username and password and verify_password(username, password):
            log("login ok")
            self.send_response(302)
            self._set_cookie(make_token(username, self.secret))
            self.send_header("Location", redirect)
            self.end_headers()
            return
        log("login failed")
        body = login_html(redirect, error=True)
        self.send_response(401)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main() -> None:
    Handler.secret = load_secret()
    # Fail fast if htpasswd is missing; hashes are re-read on each login.
    if not load_users():
        raise SystemExit("htpasswd has no users")
    server = ThreadingHTTPServer((LISTEN, PORT), Handler)
    log(f"suvd-auth listening on {LISTEN}:{PORT}")
    server.serve_forever()


if __name__ == "__main__":
    main()
