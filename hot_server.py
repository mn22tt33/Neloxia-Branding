#!/usr/bin/env python3
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
import json
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
FRONTEND = os.path.join(ROOT, "frontend")
STATE_FILE = os.path.join(ROOT, ".local-run", "site_status.json")
UPSTREAM = "http://127.0.0.1:8700"
VERSION = "2.0.4"
PORT = 8701


def get_site_enabled():
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as handle:
            state = json.load(handle)
        return state.get("enabled") is not False
    except (FileNotFoundError, OSError, json.JSONDecodeError):
        return True


def set_site_enabled(enabled):
    os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
    tmp = STATE_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump({"enabled": bool(enabled)}, handle, ensure_ascii=False)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, STATE_FILE)


class Handler(BaseHTTPRequestHandler):
    server_version = "QUIZORA-HotServer/2.0.4"

    def log_message(self, fmt, *args):
        sys.stdout.write("[hot] " + fmt % args + "\n")

    def is_local_request(self):
        remote = self.client_address[0]
        if remote not in ("127.0.0.1", "::1"):
            return False
        forwarded = (
            self.headers.get("CF-Connecting-IP")
            or self.headers.get("X-Forwarded-For")
            or ""
        ).strip()
        return not forwarded

    def send_json(self, status, payload):
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store, max-age=0")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def proxy(self):
        target = UPSTREAM + self.path
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else None
        headers = {
            key: value
            for key, value in self.headers.items()
            if key.lower() not in ("host", "connection")
        }
        req = Request(target, data=body, headers=headers, method=self.command)
        try:
            response = urlopen(req, timeout=30)
            raw = response.read()
            status = response.status
            response_headers = response.headers
        except HTTPError as error:
            raw = error.read()
            status = error.code
            response_headers = error.headers
        except URLError:
            self.send_json(503, {"ok": False, "maintenance": True, "message": "الخادم الرئيسي غير متاح مؤقتًا."})
            return

        self.send_response(status)
        for key in ("Content-Type", "Set-Cookie", "Cache-Control", "Location"):
            values = response_headers.get_all(key) if hasattr(response_headers, "get_all") else None
            if values:
                for value in values:
                    self.send_header(key, value)
            else:
                value = response_headers.get(key)
                if value:
                    self.send_header(key, value)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        if raw:
            self.wfile.write(raw)

    def serve_file(self, relative, content_type, status=200):
        path = os.path.join(FRONTEND, relative)
        try:
            with open(path, "rb") as handle:
                raw = handle.read()
        except (FileNotFoundError, OSError):
            self.send_json(404, {"ok": False, "error": "resource not found"})
            return
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store, max-age=0")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def handle_request(self):
        path = urlsplit(self.path).path

        if path == "/api/health":
            enabled = get_site_enabled()
            is_local = self.is_local_request()
            maintenance = not enabled and not is_local
            self.send_json(200, {
                "ok": True,
                "ready": enabled,
                "maintenance": maintenance,
                "version": VERSION,
                "database": "local",
            })
            return

        if path == "/api/admin/site-status":
            if self.command == "POST":
                length = int(self.headers.get("Content-Length") or 0)
                try:
                    data = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
                except (UnicodeDecodeError, json.JSONDecodeError):
                    self.send_json(400, {"ok": False, "message": "حالة غير صالحة."})
                    return
                if type(data.get("enabled")) is not bool:
                    self.send_json(400, {"ok": False, "message": "اختر حالة تشغيل صحيحة للموقع."})
                    return
                set_site_enabled(data["enabled"])
                self.send_json(200, {
                    "ok": True,
                    "enabled": data["enabled"],
                    "message": "تم تشغيل الموقع للزوار." if data["enabled"] else "تم إيقاف الموقع؛ ستظهر صفحة الصيانة للزوار.",
                    "version": VERSION,
                })
            else:
                enabled = get_site_enabled()
                self.send_json(200, {"ok": True, "enabled": enabled, "version": VERSION})
            return

        if path.startswith("/api/"):
            self.proxy()
            return

        if not get_site_enabled() and not self.is_local_request() and path in ("/", "/index.html", "/account", "/account.html", "/progress", "/progress.html"):
            self.serve_file("maintenance.html", "text/html; charset=utf-8", 503)
            return

        if path in ("/", "/index.html"):
            self.serve_file("index.html", "text/html; charset=utf-8")
        elif path == "/admin" or path == "/admin.html":
            self.serve_file("admin.html", "text/html; charset=utf-8")
        elif path == "/maintenance.html":
            self.serve_file("maintenance.html", "text/html; charset=utf-8")
        elif path == "/config.js":
            self.serve_file("config.js", "application/javascript; charset=utf-8")
        elif path == "/manifest.json":
            self.serve_file("manifest.json", "application/json; charset=utf-8")
        elif path == "/sw.js":
            self.serve_file("sw.js", "application/javascript; charset=utf-8")
        elif path.startswith("/assets/"):
            full = os.path.join(FRONTEND, path.lstrip("/"))
            if os.path.isfile(full):
                ext = os.path.splitext(full)[1].lower()
                types = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".ico": "image/x-icon", ".svg": "image/svg+xml", ".woff2": "font/woff2", ".js": "application/javascript; charset=utf-8", ".css": "text/css; charset=utf-8"}
                self.serve_file(path.lstrip("/"), types.get(ext, "application/octet-stream"))
            else:
                self.send_json(404, {"ok": False, "error": "resource not found"})
        else:
            self.proxy()

    def do_OPTIONS(self):
        origin = self.headers.get("Origin") or "*"
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", origin)
        self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, PATCH, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, ngrok-skip-browser-warning")
        self.send_header("Access-Control-Allow-Credentials", "false")
        self.send_header("Content-Length", "0")
        self.end_headers()

    do_GET = handle_request
    do_POST = handle_request
    do_PUT = handle_request
    do_PATCH = handle_request


if __name__ == "__main__":
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"QUIZORA hot proxy listening on http://127.0.0.1:{PORT}; upstream={UPSTREAM}; version={VERSION}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
