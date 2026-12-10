#!/usr/bin/env python3
"""Print pool slots, leases and active jobs as one JSON document."""
from __future__ import annotations

import json
import sqlite3
import time
from datetime import datetime
from pathlib import Path

from pool_common import CFG, DB, STATE, load_config, read_descriptor, token_expired


def main() -> int:
    config = load_config()
    try:
        snapshot = json.loads((STATE / "slots-status.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        snapshot = {"at": None, "slots": []}
    states = {item.get("slot"): item for item in snapshot.get("slots", [])}
    now = time.time()
    slots = []
    for name, item in config["slots"].items():
        env = Path(item["env"]).expanduser()
        row = read_descriptor(env)
        ttl = int(row.get("ttl_minutes") or 0)
        created = row.get("created_at")
        expires = None
        if created and ttl:
            try:
                expires = datetime.fromisoformat(created).timestamp() + ttl * 60
            except (TypeError, ValueError):
                expires = None
        current = states.get(name, {})
        account = item.get("account")
        slots.append(
            {
                "slot": name,
                "account": account,
                "drain": bool(item.get("drain")),
                "env": str(env),
                "env_exists": env.is_file(),
                "notebook_id": row.get("notebook_id"),
                "board": row.get("physical_device_id"),
                "ttl_minutes": ttl,
                "created_at": created,
                "expires_at": expires,
                "remaining_min": round((expires - now) / 60, 1) if expires else None,
                "state": current.get("state"),
                "npu": current.get("npu"),
                "building_or_ready": current.get("building_or_ready"),
                "token_expired": token_expired(account) if account else True,
            }
        )

    jobs = []
    if DB.exists():
        try:
            with sqlite3.connect(f"file:{DB}?mode=ro", uri=True) as database:
                rows = database.execute(
                    "SELECT owner, job, phase, slot, queued FROM jobs "
                    "WHERE phase NOT IN ('done','failed','lost') ORDER BY queued"
                ).fetchall()
            jobs = [
                {
                    "owner": row[0],
                    "job": row[1],
                    "phase": row[2],
                    "slot": row[3],
                    "queued": row[4],
                }
                for row in rows
            ]
        except sqlite3.Error:
            jobs = []

    print(
        json.dumps(
            {
                "now": now,
                "snapshot_at": snapshot.get("at"),
                "slots": slots,
                "jobs": jobs,
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
