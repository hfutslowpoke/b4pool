#!/usr/bin/env python3
"""Renew personal online-action slots that are close to expiry.

This is the B-route companion to ``ops/pool-maintain.ps1``.  It only looks at
slots whose descriptor uses the GitCode ``/online-action/`` route (or whose
name ends in ``-online``), computes the remaining lease, and calls
``renew_personal.sh`` for the most urgent ones.

Examples::

    python3 kit/personal/renew_due.py --dry-run
    python3 kit/personal/renew_due.py --apply --threshold 60 --max 2
    python3 kit/personal/renew_due.py --apply --slot b4-example-online

The default is a read-only check; ``--apply`` is required to replace a live
Notebook.  The script is sequential and never touches non-personal slots.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_HOME = Path(os.environ.get("B4POOL_DIR", Path.home() / ".config/b4pool/default"))


def read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def remaining_minutes(row: dict, now: float | None = None) -> float | None:
    created = row.get("created_at")
    ttl = row.get("ttl_minutes")
    if not created or not ttl:
        return None
    raw = str(created).replace("Z", "+00:00")
    try:
        start = datetime.fromisoformat(raw)
    except ValueError:
        start = None
        for pattern in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S.%f%z"):
            try:
                start = datetime.strptime(raw, pattern)
                break
            except ValueError:
                continue
        if start is None:
            return None
    if start.tzinfo is None:
        start = start.astimezone()
    return (start.timestamp() + int(ttl) * 60 - (now or time.time())) / 60


def is_personal(name: str, row: dict) -> bool:
    return (
        name.endswith("-online")
        or "/online-action/" in str(row.get("base_url") or "")
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, default=DEFAULT_HOME,
                        help="config directory containing pool.json")
    parser.add_argument("--threshold", type=float, default=60.0,
                        help="renew when fewer minutes remain (default 60)")
    parser.add_argument("--max", type=int, default=2,
                        help="renew at most N slots per run (default 2)")
    parser.add_argument("--slot", action="append", default=[],
                        help="only this slot; repeatable")
    parser.add_argument("--dry-run", action="store_true",
                        help="read-only check (default)")
    parser.add_argument("--apply", action="store_true",
                        help="actually renew due slots; without this it is a dry-run")
    args = parser.parse_args()
    if args.dry_run and args.apply:
        parser.error("use either --dry-run or --apply, not both")
    do_apply = args.apply and not args.dry_run

    home = args.home.expanduser().resolve()
    config = read_json(home / "pool.json")
    slots = config.get("slots") or {}
    if not slots:
        print(f"no slots in {home / 'pool.json'}", file=sys.stderr)
        return 1

    wanted = set(args.slot)
    unknown = sorted(wanted - set(slots))
    if unknown:
        print(f"unknown slot(s): {', '.join(unknown)}", file=sys.stderr)
        return 2

    due = []
    for name, item in slots.items():
        if wanted and name not in wanted:
            continue
        row = read_json(Path(item.get("env", "")).expanduser())
        if row.get("stopped_at") or not is_personal(name, row):
            continue
        remaining = remaining_minutes(row)
        if remaining is None:
            print(f"{name}: no lease fields, skipped", file=sys.stderr)
            continue
        if remaining <= args.threshold:
            due.append((remaining, name))

    if not due:
        print(f"no personal slot due within {args.threshold:g} minutes")
        return 0

    due.sort()
    selected = due[: max(0, args.max)]
    failed = 0
    for remaining, name in selected:
        print(f"{name}: {remaining:.0f} min remaining")
        if not do_apply:
            continue
        env = os.environ.copy()
        env["B4POOL_DIR"] = str(home)
        env.setdefault("B4_PLAYWRIGHT_MODULE", "playwright")
        proc = subprocess.run(
            ["bash", str(HERE / "renew_personal.sh"), name],
            env=env,
        )
        if proc.returncode != 0:
            failed += 1
            print(f"{name}: renewal failed rc={proc.returncode}", file=sys.stderr)
        else:
            print(f"{name}: renewed")

    if not do_apply:
        print(f"dry-run: {len(selected)} slot(s) would be renewed; add --apply to renew")
    else:
        print(f"renewed={len(selected) - failed} failed={failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
