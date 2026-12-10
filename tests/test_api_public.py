from __future__ import annotations

import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from api import b4pool_api  # noqa: E402


class PublicApiTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / "slots-status.json").write_text(
            json.dumps(
                {
                    "at": 1_800_000_000,
                    "slots": [
                        {
                            "slot": "slot-a",
                            "state": "online",
                            "expires_at": 1_800_003_600,
                            "npu": None,
                            "building_or_ready": 0,
                            "estimated_npu_backlog_sec": 0,
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        settings = SimpleNamespace(
            root=self.root,
            tokens=b4pool_api.TokenStore(self.root / "tokens.json"),
            limiter=b4pool_api.RateLimiter(limit=1000),
            public_limiter=b4pool_api.RateLimiter(limit=1000),
            audit=self.root / "audit.log",
            ui_dir=ROOT / "ui",
        )
        self.server = b4pool_api.ApiServer(("127.0.0.1", 0), settings)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)
        self.temp.cleanup()

    def get(self, path, headers=None):
        request = urllib.request.Request(self.base + path, headers=headers or {})
        return urllib.request.urlopen(request, timeout=5)

    def test_public_status_needs_no_token_and_is_aggregate(self):
        with self.get("/v1/public/status") as response:
            self.assertEqual(response.status, 200)
            self.assertEqual(response.headers.get("Access-Control-Allow-Origin"), "*")
            payload = json.loads(response.read())
        self.assertEqual(payload["schema"], "b4pool.public-status.v1")
        self.assertEqual(payload["pool"]["slots_online"], 1)
        text = json.dumps(payload).lower()
        self.assertNotIn('"owner":', text)
        self.assertNotIn('"job":', text)
        self.assertNotIn("notebook_id", text)
        self.assertNotIn("physical_device_id", text)

    def test_dashboard_is_served_at_root_and_pool_prefix(self):
        for path in ("/", "/pool/"):
            with self.get(path) as response:
                self.assertEqual(response.status, 200)
                body = response.read().decode()
            self.assertIn("B4Pool", body)
            self.assertIn("ui/assets/app.js", body)
            self.assertIn("Content-Security-Policy", response.headers)

    def test_dashboard_assets_are_served(self):
        with self.get("/ui/assets/app.js") as response:
            self.assertEqual(response.status, 200)
            self.assertIn("use strict", response.read().decode())
        with self.get("/pool/ui/assets/styles.css") as response:
            self.assertEqual(response.status, 200)
            self.assertIn("--mint", response.read().decode())

    def test_owner_api_still_requires_token(self):
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.get("/v1/status")
        self.assertEqual(caught.exception.code, 401)

    def test_head_public_status_has_no_body(self):
        request = urllib.request.Request(
            self.base + "/v1/public/status", headers={"Accept": "application/json"}
        )
        request.get_method = lambda: "HEAD"
        with urllib.request.urlopen(request, timeout=5) as response:
            self.assertEqual(response.status, 200)
            self.assertEqual(response.read(), b"")


if __name__ == "__main__":
    unittest.main()
