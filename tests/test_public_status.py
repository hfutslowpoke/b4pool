from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "api"))

from public_status import build_payload  # noqa: E402


def status_fixture(now: float):
    return {
        "at": now - 2,
        "slots": [
            {
                "slot": "slot-a",
                "state": "online",
                "expires_at": now + 3600,
                "npu": "private-owner/private-job",
                "building_or_ready": 1,
                "estimated_npu_backlog_sec": 120,
            },
            {
                "slot": "slot-b",
                "state": "draining",
                "expires_at": now + 300,
                "npu": None,
                "building_or_ready": 0,
                "estimated_npu_backlog_sec": 0,
            },
        ],
        "jobs": [
            {
                "owner": "private-owner",
                "job": "private-job",
                "phase": "npu",
                "queued": now - 300,
                "build_s": 60,
                "npu_s": 600,
                "slot": "slot-a",
                "npu_started": now - 100,
                "npu_elapsed": None,
            },
            {
                "owner": "another-owner",
                "job": "queued-job",
                "phase": "queued",
                "queued": now - 30,
                "build_s": 120,
                "npu_s": 240,
                "slot": None,
                "npu_started": None,
                "npu_elapsed": None,
            },
            {
                "owner": "third-owner",
                "job": "second-queued",
                "phase": "queued",
                "queued": now - 10,
                "build_s": 60,
                "npu_s": 180,
                "slot": None,
                "npu_started": None,
                "npu_elapsed": None,
            },
        ],
    }


class PublicStatusTest(unittest.TestCase):
    def test_payload_has_no_private_identifiers(self):
        now = 1_800_000_000.0
        payload = build_payload(status_fixture(now), now=now)
        text = json.dumps(payload, ensure_ascii=False).lower()

        for secret in (
            "private-owner",
            "private-job",
            "another-owner",
            "third-owner",
            "second-queued",
            "notebook_id",
            "physical_device_id",
            "b4p_",
            "cookie",
            "token",
        ):
            self.assertNotIn(secret, text)

        self.assertEqual(payload["schema"], "b4pool.public-status.v1")
        self.assertFalse(payload["privacy"]["owners"])
        self.assertFalse(payload["privacy"]["job_ids"])
        self.assertFalse(payload["privacy"]["boards"])
        self.assertEqual(len(payload["queue"]), 2)
        self.assertEqual(payload["queue"][0]["position"], 1)
        self.assertTrue(payload["queue"][0]["ref"].startswith("job-"))
        self.assertNotEqual(payload["queue"][0]["ref"], payload["queue"][1]["ref"])

    def test_eta_starts_after_current_npu_backlog(self):
        now = 1_800_000_000.0
        payload = build_payload(status_fixture(now), now=now)
        first = payload["queue"][0]
        self.assertIsNotNone(first["eta_sec"])
        self.assertGreaterEqual(first["eta_sec"], 120 + 120 + 30)
        self.assertGreater(first["finish_sec"], first["eta_sec"])
        self.assertEqual(first["slot"], "slot-a")

    def test_active_npu_remaining(self):
        now = 1_800_000_000.0
        payload = build_payload(status_fixture(now), now=now)
        active = payload["active"][0]
        self.assertEqual(active["phase"], "npu")
        self.assertEqual(active["npu_elapsed_sec"], 100)
        self.assertEqual(active["npu_remaining_sec"], 500)

    def test_no_accepting_slot_yields_unknown_eta(self):
        now = 1_800_000_000.0
        data = status_fixture(now)
        data["slots"][0]["state"] = "offline"
        payload = build_payload(data, now=now)
        self.assertEqual(payload["queue"][0]["eta_sec"], None)
        self.assertIsNone(payload["eta"]["next_start_sec"])

    def test_stale_snapshot_is_flagged(self):
        now = 1_800_000_000.0
        data = status_fixture(now)
        data["at"] = now - 120
        payload = build_payload(data, now=now)
        self.assertTrue(payload["stale"])
        self.assertGreaterEqual(payload["age_sec"], 120)

    def test_empty_status_is_safe(self):
        payload = build_payload({}, now=1_800_000_000.0)
        self.assertEqual(payload["slots"], [])
        self.assertEqual(payload["queue"], [])
        self.assertEqual(payload["pool"]["state"], "empty")
        self.assertEqual(payload["eta"]["queue_clear_sec"], 0)


if __name__ == "__main__":
    unittest.main()
