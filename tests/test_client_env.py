from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "client"))

import b4pool_http  # noqa: E402


class ClientEnvTest(unittest.TestCase):
    def test_empty_ca_file_uses_system_store(self):
        api = b4pool_http.Api("https://example.com", "test-token", ca_file="")
        self.assertIsNotNone(api.context)

    def test_https_is_required(self):
        with self.assertRaises(SystemExit):
            b4pool_http.Api("http://example.com", "test-token")


if __name__ == "__main__":
    unittest.main()
