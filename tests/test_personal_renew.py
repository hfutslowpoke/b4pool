from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "b4pool_renew_due", ROOT / "kit" / "personal" / "renew_due.py"
)
renew_due = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(renew_due)


class RenewDueTest(unittest.TestCase):
    def test_personal_detection(self):
        self.assertTrue(renew_due.is_personal("b4-a-online", {}))
        self.assertTrue(
            renew_due.is_personal(
                "b4-b", {"base_url": "https://aihub-run.gitcode.com/online-action/x/"}
            )
        )
        self.assertFalse(
            renew_due.is_personal(
                "b4-c", {"base_url": "https://aihub-run.gitcode.com/learning/x/"}
            )
        )

    def test_remaining_minutes(self):
        now = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
        row = {"created_at": "2026-12-10T11:00:00+00:00", "ttl_minutes": 120}
        self.assertAlmostEqual(renew_due.remaining_minutes(row, now.timestamp()), 60.0)
        no_colon = {"created_at": "2026-12-10T19:00:00+0800", "ttl_minutes": 120}
        self.assertAlmostEqual(renew_due.remaining_minutes(no_colon, now.timestamp()), 60.0)

    def test_dry_run_selects_only_due_personal_slots(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            now = datetime.now(timezone.utc)
            rows = {
                "b4-due-online": (now - timedelta(minutes=130), 120,
                                  "https://aihub-run.gitcode.com/online-action/a/"),
                "b4-fresh-online": (now - timedelta(minutes=10), 120,
                                    "https://aihub-run.gitcode.com/online-action/b/"),
                "b4-long": (now - timedelta(minutes=590), 600,
                            "https://aihub-run.gitcode.com/learning/c/"),
            }
            slots = {}
            for name, (created, ttl, url) in rows.items():
                descriptor = root / f"{name}.json"
                descriptor.write_text(json.dumps({
                    "account": "example",
                    "notebook_id": "test",
                    "base_url": url,
                    "created_at": created.isoformat(),
                    "ttl_minutes": ttl,
                }), encoding="utf-8")
                slots[name] = {"env": str(descriptor), "account": "example", "drain": False}
            (root / "pool.json").write_text(
                json.dumps({"state_dir": str(root / "state"), "slots": slots}),
                encoding="utf-8",
            )
            output = io.StringIO()
            argv = ["renew_due.py", "--home", str(root), "--dry-run",
                    "--threshold", "60", "--max", "1"]
            with mock.patch.object(sys, "argv", argv), contextlib.redirect_stdout(output):
                code = renew_due.main()
            text = output.getvalue()
            self.assertEqual(code, 0)
            self.assertIn("b4-due-online", text)
            self.assertNotIn("b4-fresh-online", text)
            self.assertNotIn("b4-long", text)
            self.assertIn("dry-run: 1 slot", text)

    def test_apply_is_required(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            now = datetime.now(timezone.utc)
            descriptor = root / "b4-due-online.json"
            descriptor.write_text(json.dumps({
                "account": "example",
                "notebook_id": "test",
                "base_url": "https://aihub-run.gitcode.com/online-action/a/",
                "created_at": (now - timedelta(minutes=130)).isoformat(),
                "ttl_minutes": 120,
            }), encoding="utf-8")
            (root / "pool.json").write_text(json.dumps({
                "state_dir": str(root / "state"),
                "slots": {
                    "b4-due-online": {
                        "env": str(descriptor), "account": "example", "drain": False
                    }
                },
            }), encoding="utf-8")
            output = io.StringIO()
            argv = ["renew_due.py", "--home", str(root)]
            with mock.patch.object(sys, "argv", argv), \
                    mock.patch.object(renew_due.subprocess, "run") as run, \
                    contextlib.redirect_stdout(output):
                code = renew_due.main()
            self.assertEqual(code, 0)
            run.assert_not_called()
            self.assertIn("add --apply to renew", output.getvalue())


if __name__ == "__main__":
    unittest.main()
