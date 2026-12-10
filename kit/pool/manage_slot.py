"""Drain, register or open a slot without editing the coordinator database."""
import argparse
from datetime import datetime
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile
import time
from urllib.parse import urlsplit

from worker import slots_from


def read(path):
    return json.loads(path.read_bytes())


def update(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".pool-", delete=False) as handle:
        temporary = Path(handle.name)
        try:
            handle.write(data)
            handle.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def active_jobs(database, slot):
    if not database.exists():
        return 0
    with sqlite3.connect(database.as_uri() + "?mode=ro", uri=True) as db:
        return db.execute(
            "SELECT count(*) FROM jobs WHERE slot=? AND phase NOT IN ('done','failed','lost')",
            (slot,),
        ).fetchone()[0]


def register(config_path, config, slot, candidate):
    current = config["slots"][slot]
    if not current.get("drain", False):
        raise ValueError(f"Drain {slot} and wait for its jobs before registering a descriptor")
    state_dir = Path(config["state_dir"]).expanduser().resolve()
    database = state_dir / "jobs.sqlite"
    if active_jobs(database, slot):
        raise ValueError(f"{slot} still owns active jobs")
    previous = Path(current["env"]).expanduser()
    if previous.is_file() and database.exists():
        snapshot = read(state_dir / "slots-status.json")
        status = next((s["state"] for s in snapshot["slots"] if s["slot"] == slot), None)
        if time.time() - snapshot["at"] > 45 or status not in ("draining", "expired", "offline", "invalid", None):
            raise ValueError(f"Wait for the coordinator to recognise {slot} as drained")

    row = read(candidate)
    board_id = row["physical_device_id"].strip().casefold()
    if not board_id.strip("0-") or board_id in {"unknown", "none", "n/a", "na"} or board_id.startswith("provisional-"):
        raise ValueError("An actual board serial is required")
    url = urlsplit(row["base_url"])
    if url.scheme != "https" or url.netloc != "aihub-run.gitcode.com" or not url.path.strip("/") or url.query or url.fragment:
        raise ValueError("Invalid GitCode Notebook base URL")
    if row["account"] != current["account"]:
        raise ValueError("Descriptor account differs from the slot configuration")
    start = datetime.fromisoformat(row["created_at"])
    expires = start.timestamp() + 60 * int(row["ttl_minutes"])
    if start.tzinfo is None or expires <= time.time() + 900:
        raise ValueError("An active lease with over 15 minutes remaining is required")

    descriptor_dir = config_path.parent / "notebooks"
    descriptor_dir.mkdir(mode=0o700, exist_ok=True)
    data = (json.dumps(row, indent=2) + "\n").encode()
    filename = f"{slot}-{sha256(data).hexdigest()[:12]}.json"
    installed = descriptor_dir / filename
    with tempfile.NamedTemporaryFile(dir=descriptor_dir) as preview:
        preview.write(data)
        preview.flush()
        current["env"] = preview.name
        valid, invalid = slots_from(config)
        if slot in invalid or slot not in valid:
            raise ValueError("Duplicate physical board, generation, URL, or missing identity in a matching slot")
    if not installed.exists():
        with installed.open("xb") as handle:
            handle.write(data)
    elif installed.read_bytes() != data:
        raise ValueError("Descriptor filename collision")
    current["env"] = str(installed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("action", choices=("drain", "register", "open"))
    parser.add_argument("slot")
    parser.add_argument("descriptor", type=Path, nargs="?")
    args = parser.parse_args()
    if bool(args.descriptor) != (args.action == "register"):
        parser.error("Only register takes a descriptor")
    if not re.fullmatch(r"b4-[a-z0-9]+(?:-online)?", args.slot):
        parser.error("Invalid slot name")
    os.umask(0o077)
    path = args.config.expanduser().resolve()
    try:
        with path.with_name("coordinator-maintenance.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            original = path.read_bytes()
            config = json.loads(original)
            current = config["slots"][args.slot]
            if args.action == "register":
                register(path, config, args.slot, args.descriptor)
            elif args.action == "drain":
                current["drain"] = True
            else:
                valid, _ = slots_from(config)
                candidate = valid.get(args.slot)
                if not candidate or not candidate.physical_device_id or candidate.expires <= time.time() + 900:
                    raise ValueError("Cannot open a slot without a validated lease and board identity")
                current["drain"] = False
            if path.read_bytes() != original:
                raise RuntimeError("Coordinator config changed during maintenance")
            update(path, (json.dumps(config, indent=2) + "\n").encode())
    except (OSError, ValueError, KeyError, RuntimeError, sqlite3.Error) as exc:
        parser.exit(1, f"{exc}\n")
    print(args.slot, args.action, "applied")


if __name__ == "__main__":
    main()
