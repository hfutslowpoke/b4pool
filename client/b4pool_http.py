#!/usr/bin/env python3
"""Minimal HTTPS client for the 910B4 pool API.

Standard library only. Optional fallback IPs can be supplied with --ip
when DNS is blocked; TLS SNI and certificate verification are preserved.
"""
from __future__ import annotations

import argparse
import base64
import gzip
import hashlib
import http.client
import io
import json
import os
from pathlib import Path
import socket
import ssl
import sys
import tarfile
from urllib.parse import urlsplit

DEFAULT_BASE = os.environ.get("B4POOL_API_URL", "")
DEFAULT_IPS = []
MAX_UPLOAD = 64 * 1024 * 1024
MAX_UNPACKED = 256 * 1024 * 1024
PRIVATE_PARTS = {".git", ".ssh", ".config", "accounts", "__pycache__", ".env"}
PRIVATE_SUFFIXES = (".cookies", ".oauth", ".refresh", ".pem", ".key")


def valid_path(path):
    return all(
        part not in PRIVATE_PARTS
        and not part.startswith((".env.", "env.private"))
        and not part.endswith(PRIVATE_SUFFIXES)
        for part in path.parts
    )


def pack(source):
    source = Path(source)
    if not (source / "run_npu.sh").is_file():
        raise SystemExit("staging must contain run_npu.sh")
    buffer = io.BytesIO()
    size = 0
    with gzip.GzipFile(fileobj=buffer, mode="wb", mtime=0) as compressed:
        with tarfile.open(fileobj=compressed, mode="w") as archive:
            for path in sorted(source.rglob("*")):
                relative = path.relative_to(source)
                if (not valid_path(relative) or path.is_symlink()
                        or not (path.is_file() or path.is_dir())):
                    raise SystemExit(f"invalid staged path: {relative}")
                info = archive.gettarinfo(str(path), relative.as_posix())
                size += info.size
                if size > MAX_UNPACKED:
                    raise SystemExit("staging exceeds 256 MiB unpacked")
                info.mtime = info.uid = info.gid = 0
                info.uname = info.gname = ""
                if path.is_file():
                    with path.open("rb") as content:
                        archive.addfile(info, content)
                else:
                    archive.addfile(info)
    data = buffer.getvalue()
    if len(data) > MAX_UPLOAD:
        raise SystemExit("staging exceeds 64 MiB compressed")
    return data


class PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, host, port, ip, context, timeout):
        super().__init__(host, port, context=context, timeout=timeout)
        self._ip = ip

    def connect(self):
        sock = socket.create_connection((self._ip, self.port), self.timeout)
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)


class Api:
    def __init__(self, base, token, *, insecure=False, ca_file=None,
                 ips=None, timeout=60):
        parts = urlsplit(base)
        if parts.scheme != "https":
            raise SystemExit("API URL must start with https://")
        self.host = parts.hostname
        self.port = parts.port or 443
        self.prefix = parts.path.rstrip("/")
        self.token = token
        self.timeout = timeout
        self.context = ssl.create_default_context(cafile=ca_file or None)
        if insecure:
            self.context.check_hostname = False
            self.context.verify_mode = ssl.CERT_NONE
        self.ips = ips or DEFAULT_IPS

    def _resolved(self):
        try:
            infos = socket.getaddrinfo(self.host, self.port, type=socket.SOCK_STREAM)
        except OSError:
            return list(self.ips)
        result = []
        for info in infos:
            ip = info[4][0]
            if ip not in result:
                result.append(ip)
        return result or list(self.ips)

    def request(self, method, path, body=None, content_type=None, extra_headers=None):
        headers = {
            "Authorization": "Bearer " + self.token,
            "Accept": "application/json",
            "User-Agent": "b4pool-http/1.0",
        }
        if content_type:
            headers["Content-Type"] = content_type
        if body is not None:
            headers["Content-Length"] = str(len(body))
        if extra_headers:
            headers.update(extra_headers)

        url = self.prefix + path
        addresses = self._resolved()
        if not addresses:
            raise SystemExit("DNS resolution failed and no --ip fallback provided")
        errors = []
        for ip in addresses:
            connection = PinnedHTTPSConnection(
                self.host, self.port, ip, self.context, self.timeout
            )
            try:
                connection.request(method, url, body=body, headers=headers)
                response = connection.getresponse()
                data = response.read()
                return response.status, data, response.getheader("Content-Type", "")
            except (OSError, ssl.SSLError) as error:
                errors.append(f"{ip}: {type(error).__name__}: {error}")
            finally:
                connection.close()
        raise SystemExit("all ingress addresses failed:\n  " + "\n  ".join(errors))

    def json(self, method, path, body=None, content_type=None, extra_headers=None):
        status, data, _ = self.request(method, path, body, content_type, extra_headers)
        try:
            payload = json.loads(data)
        except json.JSONDecodeError:
            payload = {"raw": data[:200].decode("utf-8", "replace")}
        if status >= 400:
            message = payload.get("error", payload) if isinstance(payload, dict) else payload
            raise SystemExit(f"HTTP {status}: {message}")
        return payload


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default=DEFAULT_BASE)
    parser.add_argument("--token", default=os.environ.get("B4POOL_TOKEN"))
    parser.add_argument("--ip", action="append", default=[],
                        help="fallback ingress IP (repeatable)")
    parser.add_argument("--ca-file", default=os.environ.get("B4POOL_CA_FILE"))
    parser.add_argument("--insecure", action="store_true",
                        default=os.environ.get("B4POOL_INSECURE") == "1")
    parser.add_argument("--timeout", type=float, default=60)
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("whoami")
    commands.add_parser("status")
    jobs = commands.add_parser("jobs")
    jobs.add_argument("--limit", type=int, default=50)
    job = commands.add_parser("job")
    job.add_argument("job")
    submit = commands.add_parser("submit")
    submit.add_argument("job")
    submit.add_argument("source", type=Path)
    submit.add_argument("--build-sec", type=int, default=60)
    submit.add_argument("--npu-sec", type=int, default=180)
    artifacts = commands.add_parser("artifacts")
    artifacts.add_argument("job")
    fetch = commands.add_parser("fetch")
    fetch.add_argument("job")
    fetch.add_argument("output", type=Path)

    args = parser.parse_args()
    if not args.url:
        raise SystemExit("set B4POOL_API_URL or pass --url")
    if not args.token:
        raise SystemExit("set B4POOL_TOKEN or pass --token")
    api = Api(args.url, args.token, insecure=args.insecure, ca_file=args.ca_file,
              ips=args.ip or None, timeout=args.timeout)

    if args.command == "whoami":
        print(json.dumps(api.json("GET", "/v1/whoami"), ensure_ascii=False, indent=2))
    elif args.command == "status":
        print(json.dumps(api.json("GET", "/v1/status"), ensure_ascii=False, indent=2))
    elif args.command == "jobs":
        print(json.dumps(api.json("GET", f"/v1/jobs?limit={args.limit}"),
                         ensure_ascii=False, indent=2))
    elif args.command == "job":
        print(json.dumps(api.json("GET", f"/v1/jobs/{args.job}"),
                         ensure_ascii=False, indent=2))
    elif args.command == "artifacts":
        print(json.dumps(api.json("GET", f"/v1/jobs/{args.job}/artifacts/list"),
                         ensure_ascii=False, indent=2))
    elif args.command == "submit":
        data = pack(args.source)
        digest = hashlib.sha256(data).hexdigest()
        query = f"/v1/jobs/{args.job}?build_s={args.build_sec}&npu_s={args.npu_sec}"
        result = api.json("POST", query, data, "application/gzip",
                          {"X-Content-SHA256": digest})
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        status, data, _ = api.request("GET", f"/v1/jobs/{args.job}/artifacts")
        if status >= 400:
            try:
                message = json.loads(data).get("error", data[:200])
            except Exception:
                message = data[:200]
            raise SystemExit(f"HTTP {status}: {message}")
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_bytes(data)
        print(f"saved {len(data)} bytes to {args.output}")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        raise SystemExit(130)
