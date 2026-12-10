"""Minimal Jupyter Server REST + WebSocket kernel client for aihub notebook.

Auth = GitCode cookies (GITCODE_ACCESS_TOKEN etc.) stored in
~/.config/gitcode/accounts/<user>.cookies (0600).
"""
from __future__ import annotations

import json
import os
import time
import uuid
from urllib.parse import urlparse

import requests
import websocket

ACCOUNTS = os.environ.get(
    "GITCODE_ACCOUNT_DIR", os.path.expanduser("~/.config/gitcode/accounts")
)
UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def load_cookie(user: str) -> str:
    path = os.path.join(ACCOUNTS, f"{user}.cookies")
    pairs = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            pairs.append(line)
    return "; ".join(pairs)


class Jupyter:
    def __init__(self, base_url: str, user: str):
        origin = urlparse(base_url)
        if (origin.scheme != "https" or origin.netloc != "aihub-run.gitcode.com"
                or not origin.path.startswith("/") or origin.query or origin.fragment):
            raise ValueError("Expected a GitCode Notebook HTTPS base URL")
        self.base = base_url.rstrip("/")
        self.cookie = load_cookie(user)
        self.s = requests.Session()
        if os.environ.get("GITCODE_NO_PROXY") == "1":
            self.s.trust_env = False
        self.s.headers.update(
            {
                "User-Agent": UA,
                "Cookie": self.cookie,
                "Referer": "https://gitcode.com/",
            }
        )

    # ---------- REST ----------
    def get(self, path: str, **kw):
        r = self.s.get(f"{self.base}{path}", timeout=60, **kw)
        r.raise_for_status()
        return r.json()

    def post(self, path: str, payload=None, **kw):
        r = self.s.post(f"{self.base}{path}", json=payload, timeout=120, **kw)
        r.raise_for_status()
        return r.json() if r.content else {}

    def put(self, path: str, payload):
        r = self.s.put(f"{self.base}{path}", json=payload, timeout=180)
        r.raise_for_status()
        return r.json() if r.content else {}

    def delete(self, path: str):
        r = self.s.delete(f"{self.base}{path}", timeout=60)
        return r.status_code

    # ---------- kernel ----------
    def start_kernel(self, name: str = "python3") -> str:
        return self.post("/api/kernels", {"name": name})["id"]

    def stop_kernel(self, kid: str):
        try:
            self.delete(f"/api/kernels/{kid}")
        except Exception:
            pass

    def _ws_url(self, kid: str, session_id: str) -> str:
        p = urlparse(self.base)
        scheme = "wss" if p.scheme == "https" else "ws"
        return (
            f"{scheme}://{p.netloc}{p.path}/api/kernels/{kid}/channels"
            f"?session_id={session_id}"
        )

    def _connect(self, kid: str, session_id: str) -> websocket.WebSocket:
        if os.environ.get("GITCODE_NO_PROXY") == "1":
            proxy = ""
        else:
            proxy = (
                os.environ.get("GITCODE_PROXY")
                or os.environ.get("HTTPS_PROXY")
                or os.environ.get("https_proxy")
                or ""
            )
        kw = {}
        if proxy:
            pp = urlparse(proxy)
            kw = dict(
                http_proxy_host=pp.hostname,
                http_proxy_port=pp.port,
                proxy_type="http",
            )
        return websocket.create_connection(
            self._ws_url(kid, session_id),
            header=[
                f"Cookie: {self.cookie}",
                "Referer: https://gitcode.com/",
                "Origin: https://gitcode.com",
            ],
            timeout=30,
            **kw,
        )

    def execute(self, kid: str, code: str, timeout: float = 600.0, on_output=None):
        """Run code in kernel, return dict(text=..., error=..., status=...)."""
        session_id = uuid.uuid4().hex
        ws = self._connect(kid, session_id)
        msg_id = uuid.uuid4().hex
        msg = {
            "header": {
                "msg_id": msg_id,
                "username": "agent",
                "session": session_id,
                "msg_type": "execute_request",
                "version": "5.3",
                "date": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            },
            "parent_header": {},
            "metadata": {},
            "content": {
                "code": code,
                "silent": False,
                "store_history": True,
                "user_expressions": {},
                "allow_stdin": False,
                "stop_on_error": True,
            },
            "channel": "shell",
        }
        ws.send(json.dumps(msg))
        out, err, status, reply = [], [], None, None
        deadline = time.time() + timeout
        try:
            while time.time() < deadline:
                ws.settimeout(max(1.0, deadline - time.time()))
                try:
                    raw = ws.recv()
                except websocket.WebSocketTimeoutException:
                    break
                m = json.loads(raw)
                mt = m.get("msg_type") or m.get("header", {}).get("msg_type")
                parent = m.get("parent_header", {}).get("msg_id")
                content = m.get("content", {})
                if mt == "stream":
                    chunk = content.get("text", "")
                    (err if content.get("name") == "stderr" else out).append(chunk)
                    if on_output:
                        on_output("err" if content.get("name") == "stderr" else "out", chunk)
                elif mt in ("execute_result", "display_data"):
                    data = content.get("data", {})
                    text = data.get("text/plain")
                    if text:
                        out.append(str(text))
                        if on_output:
                            on_output("out", str(text) + "\n")
                elif mt == "error":
                    trace = content.get("traceback") or []
                    err.append("\n".join(trace) or content.get("evalue", "error"))
                elif mt == "status" and content.get("execution_state") == "idle":
                    pass
                elif mt == "execute_reply" and parent == msg_id:
                    reply = content
                    status = content.get("status")
                    if status == "error":
                        if not err:
                            err.append(content.get("evalue", "execute error"))
                    break
        finally:
            try:
                ws.close()
            except Exception:
                pass
        return {
            "status": status,
            "text": "".join(out),
            "error": "".join(err),
            "reply": reply,
        }
