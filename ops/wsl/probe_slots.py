#!/usr/bin/env python3
"""Read-only reachability probe for pool slots.

Calls ``GET /api/contents`` on each slot's Notebook, exactly like the
coordinator's health check, and prints the HTTP status.  It never creates,
stops, drains or registers anything.

Usage: probe_slots.py [slot ...]   (default: all slots)

This is a maintainer diagnostic.  Its output contains notebook IDs and board
IDs; do not paste it into a public issue.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from pool_common import KIT, load_config, read_descriptor

sys.path.insert(0, str(KIT))

import b4ctl  # noqa: E402


def probe(slot: str) -> dict:
    config = load_config()
    item = config["slots"].get(slot)
    if not item:
        return {"slot": slot, "error": "unknown slot"}
    env = Path(item["env"]).expanduser()
    row = read_descriptor(env)
    record = {
        "slot": slot,
        "notebook": row.get("notebook_id"),
        "board": row.get("physical_device_id"),
    }
    if not env.is_file():
        record["error"] = "descriptor missing"
        return record
    try:
        client = b4ctl.connect(env)
        reply = client.get("/api/contents", params={"content": 0})
        record["http"] = getattr(reply, "status_code", 200)
    except Exception as error:  # noqa: BLE001 - reported, not raised
        record["http"] = getattr(getattr(error, "response", None), "status_code", None)
        record["error"] = f"{type(error).__name__}: {error}"
    return record


def main() -> int:
    names = sys.argv[1:] or list(load_config()["slots"])
    for slot in names:
        print(json.dumps(probe(slot), ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
