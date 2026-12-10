#!/usr/bin/env python3
"""HTTPS job API for the 910B4 shared pool.

Reuses the coordinator queue (jobs.sqlite) and artifact layout; it does not
replace the SSH entry or the worker.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import importlib.util
import json
import mimetypes
import os
import re
import secrets
import sqlite3
import ssl
import tarfile
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

try:  # script mode: python api/b4pool_api.py ...
    from public_status import build_payload as build_public_status
except ModuleNotFoundError:  # package mode: python -m api.b4pool_api ...
    from .public_status import build_payload as build_public_status

HERE = Path(__file__).resolve().parent
CORE_PATH = HERE.parent / "kit" / "pool" / "b4pool.py"


def load_core():
    spec = importlib.util.spec_from_file_location("b4pool_core", CORE_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


core = load_core()

MAX_BODY = core.MAX_UPLOAD + 1024 * 1024
MAX_JSON = int(core.MAX_UPLOAD * 4 / 3) + 1024 * 1024
JOB_PATH = re.compile(r"^/v1/jobs/([^/]+)(?:/(artifacts)(?:/(list))?)?$")


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


class TokenStore:
    def __init__(self, path):
        self.path = Path(path)
        self.lock = threading.Lock()
        self.tokens = []
        self._load()

    def _load(self):
        if not self.path.is_file():
            return
        data = json.loads(self.path.read_text())
        self.tokens = [t for t in data.get("tokens", []) if t.get("expires", 0) > time.time()]

    def _save(self):
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps({"tokens": self.tokens}, indent=2) + "\n")
        os.chmod(temporary, 0o600)
        temporary.replace(self.path)

    @staticmethod
    def _hash(token):
        return hashlib.sha256(token.encode()).hexdigest()

    def issue(self, owner, ttl, label):
        token = "b4p_" + secrets.token_urlsafe(32)
        digest = self._hash(token)
        now = time.time()
        entry = {
            "id": digest[:12],
            "hash": digest,
            "owner": owner,
            "label": label,
            "created": now,
            "expires": now + ttl,
        }
        with self.lock:
            self.tokens = [t for t in self.tokens if t.get("expires", 0) > now]
            self.tokens.append(entry)
            self._save()
        return token, entry

    def verify(self, token):
        digest = self._hash(token)
        now = time.time()
        with self.lock:
            self._load()
            self.tokens = [t for t in self.tokens if t.get("expires", 0) > now]
            for entry in self.tokens:
                if hmac.compare_digest(entry["hash"], digest):
                    return entry
        return None

    def listing(self):
        now = time.time()
        with self.lock:
            self._load()
            self.tokens = [t for t in self.tokens if t.get("expires", 0) > now]
            return [
                {
                    "id": entry["id"],
                    "owner": entry["owner"],
                    "label": entry.get("label", ""),
                    "created": entry["created"],
                    "expires": entry["expires"],
                }
                for entry in self.tokens
            ]

    def revoke(self, prefix):
        with self.lock:
            kept = [t for t in self.tokens if not t["id"].startswith(prefix)]
            removed = len(self.tokens) - len(kept)
            self.tokens = kept
            self._save()
            return removed


class RateLimiter:
    def __init__(self, limit=None, window=60):
        self.limit = int(limit or os.environ.get("B4POOL_RATE_LIMIT", "600"))
        self.window = window
        self.lock = threading.Lock()
        self.hits = {}

    def allow(self, key):
        now = time.time()
        with self.lock:
            queue = self.hits.setdefault(key, deque())
            while queue and now - queue[0] > self.window:
                queue.popleft()
            if len(queue) >= self.limit:
                return False
            queue.append(now)
            return True


class ApiHandler(BaseHTTPRequestHandler):
    server_version = "b4pool-api/1.0"
    protocol_version = "HTTP/1.1"

    @property
    def settings(self):
        return self.server.settings

    def log_message(self, fmt, *args):
        pass

    # ------------------------------------------------------------------ utils

    def _target(self):
        parsed = urlparse(self.path)
        path = parsed.path
        if path == "/pool":
            path = "/"
        elif path.startswith("/pool/"):
            path = path[len("/pool"):]
        return path, parse_qs(parsed.query)

    def _authenticate(self):
        header = self.headers.get("Authorization", "")
        if not header.startswith("Bearer "):
            raise ApiError(401, "missing bearer token")
        entry = self.settings.tokens.verify(header[7:].strip())
        if entry is None:
            raise ApiError(401, "invalid or expired token")
        return entry

    def _json(self, status, payload, extra_headers=None):
        body = json.dumps(payload, ensure_ascii=False, indent=2).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for key, value in (extra_headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _read_body(self, limit):
        raw = self.headers.get("Content-Length")
        if not raw:
            raise ApiError(411, "content-length required")
        try:
            length = int(raw)
        except ValueError:
            raise ApiError(400, "invalid content-length")
        if length <= 0:
            raise ApiError(400, "empty body")
        if length > limit:
            raise ApiError(413, f"body exceeds {limit} bytes")
        data = self.rfile.read(length)
        if len(data) != length:
            raise ApiError(400, "truncated body")
        return data

    def _audit(self, owner, action, job=None, extra=None):
        record = {
            "at": time.time(),
            "owner": owner,
            "action": action,
            "job": job,
            "ip": self.client_address[0],
        }
        if extra:
            record.update(extra)
        try:
            with self.settings.audit.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        except OSError:
            pass

    def _database(self):
        return core.open_database(self.settings.root)

    def _record(self, database, owner, job):
        try:
            return core.record(database, owner, job)
        except ValueError:
            raise ApiError(404, "no such job for this token")

    def _serve_ui(self, relative):
        """Serve the static dashboard from ``settings.ui_dir``.

        The API is normally fronted by Tailscale at ``/pool``.  The dashboard
        is intentionally a plain static bundle so it can also be copied to any
        web server or opened from a local preview server.
        """
        relative = relative.lstrip("/") or "index.html"
        target = (self.settings.ui_dir / relative).resolve()
        try:
            target.relative_to(self.settings.ui_dir)
        except ValueError:
            raise ApiError(404, "not found")
        if target.is_dir():
            target = target / "index.html"
        if not target.is_file():
            raise ApiError(404, "not found")

        body = target.read_bytes()
        ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in {
            "application/javascript",
            "application/json",
            "image/svg+xml",
        }:
            ctype += "; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header(
            "Cache-Control",
            "no-cache" if target.name == "index.html" else "public, max-age=300",
        )
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; script-src 'self'; connect-src 'self'",
        )
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _public_status(self):
        """Return the aggregate-only dashboard payload (no auth required)."""
        database = self._database()
        try:
            status = core.pool_status(self.settings.root, database)
        finally:
            database.close()
        self._json(
            200,
            build_public_status(status),
            {
                "Access-Control-Allow-Origin": "*",
                "Access-Control-Allow-Methods": "GET, HEAD",
            },
        )

    # --------------------------------------------------------------- dispatch

    def do_GET(self):
        self._dispatch("GET")

    def do_HEAD(self):
        self._dispatch("HEAD")

    def do_POST(self):
        self._dispatch("POST")

    def _dispatch(self, method):
        try:
            path, query = self._target()
            if path == "/healthz":
                self._json(200, {"ok": True, "service": "b4pool-api", "time": time.time()})
                return
            if path == "/favicon.ico":
                self.send_response(204)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if method in ("GET", "HEAD"):
                if path in ("/", "/ui", "/ui/"):
                    self._serve_ui("index.html")
                    return
                if path.startswith("/ui/"):
                    self._serve_ui(path[4:])
                    return
                if path == "/v1/public/status":
                    key = "public:" + self.client_address[0]
                    if not self.settings.public_limiter.allow(key):
                        raise ApiError(429, "rate limit exceeded")
                    self._public_status()
                    return
            token = self._authenticate()
            if not self.settings.limiter.allow(token["hash"]):
                raise ApiError(429, "rate limit exceeded")
            if method in ("GET", "HEAD"):
                self._get(path, query, token)
            elif method == "POST":
                self._post(path, query, token)
            else:
                raise ApiError(405, "method not allowed")
        except ApiError as error:
            self._json(error.status, {"error": str(error)})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as error:
            self._audit(None, "internal-error", extra={"error": type(error).__name__})
            self._json(500, {"error": "internal error"})

    # --------------------------------------------------------------------- GET

    def _get(self, path, query, token):
        owner = token["owner"]
        if path == "/v1/whoami":
            self._json(200, {
                "owner": owner,
                "label": token.get("label", ""),
                "token_id": token["id"],
                "expires": token["expires"],
            })
            return

        if path == "/v1/status":
            database = self._database()
            try:
                status = core.pool_status(self.settings.root, database)
            finally:
                database.close()
            status["jobs"] = [job for job in status.get("jobs", []) if job["owner"] == owner]
            status["owner"] = owner
            self._json(200, status)
            return

        if path == "/v1/jobs":
            try:
                limit = int(query.get("limit", ["50"])[0])
            except ValueError:
                raise ApiError(400, "invalid limit")
            limit = max(1, min(limit, 200))
            database = self._database()
            try:
                rows = database.execute(
                    "SELECT * FROM jobs WHERE owner=? ORDER BY queued DESC LIMIT ?",
                    (owner, limit),
                ).fetchall()
            finally:
                database.close()
            self._json(200, {"owner": owner, "jobs": [core.public_job(row) for row in rows]})
            return

        match = JOB_PATH.fullmatch(path)
        if not match:
            raise ApiError(404, "not found")
        job, artifacts, listing = match.groups()
        if not core.JOB.fullmatch(job):
            raise ApiError(400, "invalid job id")

        database = self._database()
        try:
            result = self._record(database, owner, job)
        finally:
            database.close()

        if artifacts is None:
            self._json(200, result)
            return

        archive = core.job_path(self.settings.root, owner, job) / "artifacts.tar.gz"
        if result["phase"] not in core.TERMINAL or not archive.is_file():
            raise ApiError(409, "artifacts not ready; check job status")

        if listing:
            members = []
            with tarfile.open(archive, "r:gz") as tar:
                for member in tar.getmembers():
                    if member.isfile() or member.isdir():
                        members.append({
                            "name": member.name,
                            "size": member.size,
                            "type": "dir" if member.isdir() else "file",
                        })
                    if len(members) >= 5000:
                        break
            self._json(200, {"job": job, "files": members})
            return

        size = archive.stat().st_size
        self.send_response(200)
        self.send_header("Content-Type", "application/gzip")
        self.send_header("Content-Length", str(size))
        self.send_header("Content-Disposition", f'attachment; filename="{job}-artifacts.tar.gz"')
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command == "HEAD":
            return
        self._audit(owner, "artifacts", job, {"bytes": size})
        with archive.open("rb") as handle:
            while True:
                chunk = handle.read(65536)
                if not chunk:
                    break
                self.wfile.write(chunk)

    # -------------------------------------------------------------------- POST

    def _post(self, path, query, token):
        owner = token["owner"]
        match = JOB_PATH.fullmatch(path)
        if not match or match.group(2) is not None:
            raise ApiError(404, "not found")
        job = match.group(1)
        if not core.JOB.fullmatch(job):
            raise ApiError(400, "job id must be 1-64 lowercase letters, digits or hyphens")

        content_type = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if content_type == "application/json":
            body = self._read_body(MAX_JSON)
            try:
                payload = json.loads(body)
            except json.JSONDecodeError:
                raise ApiError(400, "invalid json body")
            try:
                build_s = int(payload.get("build_s", 60))
                npu_s = int(payload.get("npu_s", 180))
                data = base64.b64decode(payload["archive_b64"], validate=True)
            except (KeyError, TypeError, ValueError):
                raise ApiError(400, "json body needs archive_b64, build_s and npu_s")
        else:
            data = self._read_body(MAX_BODY)
            try:
                build_s = int(query.get("build_s", [self.headers.get("X-Build-Sec", "60")])[0])
                npu_s = int(query.get("npu_s", [self.headers.get("X-Npu-Sec", "180")])[0])
            except ValueError:
                raise ApiError(400, "invalid build_s or npu_s")

        if len(data) > core.MAX_UPLOAD:
            raise ApiError(413, f"archive exceeds {core.MAX_UPLOAD} bytes")
        expected = self.headers.get("X-Content-SHA256")
        if expected and expected.lower() != hashlib.sha256(data).hexdigest():
            raise ApiError(400, "sha256 mismatch")

        database = self._database()
        try:
            try:
                result = core.add_job(
                    self.settings.root, database, owner, job, build_s, npu_s, data
                )
            except ValueError as error:
                message = str(error)
                if "already used" in message:
                    raise ApiError(409, message)
                if "exceeds" in message:
                    raise ApiError(413, message)
                raise ApiError(400, message)
        finally:
            database.close()

        self._audit(owner, "submit", job, {"bytes": len(data)})
        self._json(201, result)


class ApiServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address, settings):
        self.settings = settings
        super().__init__(address, ApiHandler)


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    serve = commands.add_parser("serve")
    serve.add_argument("--config", type=Path,
                       default=Path.home() / ".config/b4pool/default/pool.json")
    serve.add_argument("--bind", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8790)
    serve.add_argument("--tokens", type=Path,
                       default=Path.home() / ".config/b4pool/default/api-tokens.json")
    serve.add_argument("--audit", type=Path,
                       default=Path.home() / ".config/b4pool/default/api-audit.log")
    serve.add_argument("--ui-dir", type=Path,
                       default=Path(os.environ.get("B4POOL_UI_DIR", HERE.parent / "ui")))
    serve.add_argument("--tls-cert", type=Path, help="PEM certificate chain for direct HTTPS")
    serve.add_argument("--tls-key", type=Path, help="PEM private key for direct HTTPS")

    token = commands.add_parser("token")
    token_commands = token.add_subparsers(dest="token_command", required=True)
    issue = token_commands.add_parser("issue")
    issue.add_argument("--owner", required=True)
    issue.add_argument("--ttl", type=int, default=7 * 24 * 3600)
    issue.add_argument("--label", default="")
    issue.add_argument("--tokens", type=Path,
                       default=Path.home() / ".config/b4pool/default/api-tokens.json")
    listing = token_commands.add_parser("list")
    listing.add_argument("--tokens", type=Path,
                         default=Path.home() / ".config/b4pool/default/api-tokens.json")
    revoke = token_commands.add_parser("revoke")
    revoke.add_argument("prefix")
    revoke.add_argument("--tokens", type=Path,
                        default=Path.home() / ".config/b4pool/default/api-tokens.json")
    return parser.parse_args()


def main():
    os.umask(0o077)
    args = parse_args()
    if args.command == "token":
        store = TokenStore(args.tokens)
        if args.token_command == "issue":
            if not core.OWNER.fullmatch(args.owner):
                raise SystemExit("invalid owner")
            token, entry = store.issue(args.owner, args.ttl, args.label)
            print(f"owner={entry['owner']}")
            print(f"token_id={entry['id']}")
            print(f"expires={time.strftime('%Y-%m-%dT%H:%M:%S%z', time.localtime(entry['expires']))}")
            print(f"token={token}")
        elif args.token_command == "list":
            for entry in store.listing():
                print(json.dumps(entry, ensure_ascii=False))
        else:
            removed = store.revoke(args.prefix)
            print(f"revoked={removed}")
        return

    config = json.loads(args.config.read_text())
    root = Path(config["state_dir"]).expanduser().resolve()
    settings = SimpleNamespace(
        root=root,
        tokens=TokenStore(args.tokens),
        limiter=RateLimiter(),
        public_limiter=RateLimiter(
            limit=int(os.environ.get("B4POOL_PUBLIC_RATE_LIMIT", "120"))
        ),
        audit=args.audit,
        ui_dir=args.ui_dir.expanduser().resolve(),
    )
    if bool(args.tls_cert) != bool(args.tls_key):
        raise SystemExit("--tls-cert and --tls-key must be used together")
    server = ApiServer((args.bind, args.port), settings)
    scheme = "http"
    if args.tls_cert:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(str(args.tls_cert), str(args.tls_key))
        server.socket = context.wrap_socket(server.socket, server_side=True)
        scheme = "https"
    print(f"b4pool-api listening on {scheme}://{args.bind}:{args.port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
