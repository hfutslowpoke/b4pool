#!/usr/bin/env python3
"""Tiny static preview server for the B4Pool dashboard.

The real dashboard is served by ``api/b4pool_api.py`` at ``/`` (or ``/pool/``).
This script is only for UI development: it serves ``ui/`` and returns 404 for
API calls, so the browser automatically falls back to the built-in demo data.

    python3 ui/dev_server.py --port 8787
    # open http://127.0.0.1:8787/
"""
from __future__ import annotations

import argparse
import mimetypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

HERE = Path(__file__).resolve().parent


class Handler(BaseHTTPRequestHandler):
    server_version = "b4pool-ui-dev/1.0"

    def log_message(self, fmt, *args):
        pass

    def _target(self):
        path = unquote(urlparse(self.path).path)
        if path in ("/", "/index.html", "/ui", "/ui/", "/ui/index.html"):
            return HERE / "index.html"
        if path.startswith("/ui/"):
            return HERE / path[len("/ui/"):]
        return None

    def _send(self, status, body=b"", content_type="text/plain; charset=utf-8"):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_GET(self):
        target = self._target()
        if target is None or not target.is_file():
            # The dashboard detects this and switches to demo data.
            self._send(404, b"not found\n")
            return
        try:
            target.relative_to(HERE)
        except ValueError:
            self._send(404, b"not found\n")
            return
        body = target.read_bytes()
        ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in {
            "application/javascript",
            "application/json",
            "image/svg+xml",
        }:
            ctype += "; charset=utf-8"
        self._send(200, body, ctype)

    def do_HEAD(self):
        self.do_GET()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8787)
    args = parser.parse_args()
    server = ThreadingHTTPServer((args.bind, args.port), Handler)
    print(f"B4Pool UI preview: http://{args.bind}:{args.port}/", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
