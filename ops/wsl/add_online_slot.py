#!/usr/bin/env python3
"""Add or refresh one personal online-action Notebook slot.

The descriptor must already contain ``physical_device_id`` (probe_notebook.py).
This helper only edits the pool config for the named slot, then calls
``manage_slot.py register/open``.  It never stops another slot.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from pool_common import (
    NOTEBOOKS,
    load_config,
    log,
    manage,
    normalize_created,
    save_config,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("slot", help="slot name, e.g. b4-example-online")
    parser.add_argument("account")
    parser.add_argument("descriptor", type=Path)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    row = normalize_created(args.descriptor)
    board = (row.get("physical_device_id") or "").strip().casefold()
    if not board:
        raise SystemExit("descriptor has no physical_device_id; run probe_notebook.py first")
    if row.get("account") != args.account:
        raise SystemExit("descriptor account does not match")

    config = load_config()
    if args.slot not in config["slots"]:
        config["slots"][args.slot] = {
            "env": str(NOTEBOOKS / f"{args.slot}-pending.json"),
            "account": args.account,
            "drain": True,
        }
        save_config(config)
        log(f"added slot {args.slot}")
    else:
        current = config["slots"][args.slot]
        if current.get("account") != args.account:
            raise SystemExit("existing slot account does not match")
        if not current.get("drain"):
            proc = manage("drain", args.slot)
            if proc is None or proc.returncode != 0:
                raise SystemExit("drain failed")

    if not args.apply:
        print(json.dumps({"ok": True, "dry_run": True, "slot": args.slot, "board": board}))
        return 0

    proc = manage("register", args.slot, args.descriptor)
    if proc is None or proc.returncode != 0:
        raise SystemExit("register failed")
    proc = manage("open", args.slot)
    if proc is None or proc.returncode != 0:
        raise SystemExit("open failed")
    print(json.dumps({"ok": True, "slot": args.slot, "account": args.account, "board": board}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
