#!/usr/bin/env python3
"""Read-only view of one job in the pool coordinator database.

Usage: job_probe.py <job-id>

This is a maintainer diagnostic.  It prints the full database row, including
owner and slot, so do not paste its output into a public issue.
"""
from __future__ import annotations

import sqlite3
import sys

from pool_common import DB


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: job_probe.py <job-id>", file=sys.stderr)
        return 2
    job = sys.argv[1]
    if not DB.exists():
        print(f"database not found: {DB}", file=sys.stderr)
        return 1
    with sqlite3.connect(f"file:{DB}?mode=ro", uri=True) as database:
        database.row_factory = sqlite3.Row
        rows = database.execute(
            "SELECT * FROM jobs WHERE job = ?", (job,)
        ).fetchall()
    if not rows:
        print(f"job not found: {job}", file=sys.stderr)
        return 1
    for row in rows:
        for key in row.keys():
            print(f"{key}={row[key]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
