"""Create a private descriptor from a saved personal Notebook detail object.

This is a manual fallback for the B route: if you exported the JSON returned
by the GitCode Notebook detail API, this script turns it into the descriptor
shape the coordinator expects.  It does not contain or print credentials.

The descriptor still needs ``physical_device_id``; run ``probe_notebook.py``
before registering it.
"""
import argparse
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
from urllib.parse import urlsplit

CST = timezone(timedelta(hours=8))


def timestamp(value):
    result = datetime.fromisoformat(value)
    return result if result.tzinfo else result.replace(tzinfo=CST)


def descriptor(detail, account, now):
    url = urlsplit(detail["access_url"])
    route = re.fullmatch(r"/online-action/([A-Za-z0-9-]+)/lab/?", url.path)
    if detail["status"] != 1 or url.scheme != "https" or url.netloc != "aihub-run.gitcode.com" or not route:
        raise ValueError("Expected a running GitCode personal Notebook")
    generation = str(detail["start_id"])
    if not re.fullmatch(r"[A-Za-z0-9-]+", generation) or generation == "None":
        raise ValueError("Provider start_id is required")
    start, expires = timestamp(detail["start_time"]), timestamp(detail["expire_time"])
    if not start <= now < expires or expires - start < timedelta(minutes=1):
        raise ValueError("Notebook lease is not active")
    return {
        "account": account,
        "notebook_id": generation,
        "provider_notebook_id": str(detail["notebook_id"]),
        "base_url": f"https://aihub-run.gitcode.com/online-action/{route[1]}",
        "created_at": start.isoformat(),
        "ttl_minutes": (expires - start) // timedelta(minutes=1),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("detail", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--account", required=True)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        detail = json.loads(args.detail.read_bytes())
        if isinstance(detail.get("data"), dict):
            detail = detail["data"]
        row = descriptor(detail, args.account, datetime.now(CST))
        with args.output.open("x") as output:
            json.dump(row, output, indent=2)
            output.write("\n")
    except (OSError, TypeError, ValueError, KeyError) as exc:
        parser.exit(1, f"{exc}\n")
