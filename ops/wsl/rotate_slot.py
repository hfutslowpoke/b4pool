#!/usr/bin/env python3
"""Rotate one pool slot onto a fresh Notebook without duplicating a board.

Typical use (inside WSL, as b4pool):

    python rotate_slot.py b4-t1 --wait-jobs 600 --attempts 2

The script:
  1. drains the slot and waits for its active jobs;
  2. stops the old Notebook;
  3. creates a new Notebook with the same account/TTL/path;
  4. probes the real 910B4 board id;
  5. rejects a board already used by another slot and retries;
  6. registers and opens the slot.

It never edits another slot and never pushes Git.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path

from pool_common import (
    DEFAULT_PATH,
    DEFAULT_SCAN,
    KIT,
    NOTEBOOKS,
    PY,
    active_jobs,
    load_config,
    log,
    manage,
    normalize_created,
    other_boards,
    run,
    slot_state,
    stop_notebook,
    token_expired,
    wait_for_no_jobs,
    wait_for_registerable_state,
)


def emit(result: dict, code: int = 0) -> int:
    print("RESULT " + json.dumps(result, ensure_ascii=False), flush=True)
    return code


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("slot")
    parser.add_argument("--ttl", type=int, default=0, help="0 = keep the old TTL")
    parser.add_argument("--path", default="", help="Notebook repo path")
    parser.add_argument("--scan", default="", help="Notebook scan file")
    parser.add_argument("--wait-jobs", type=int, default=600)
    parser.add_argument("--attempts", type=int, default=2)
    parser.add_argument("--max-remaining", type=float, default=150.0)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    slot = args.slot
    account = None
    old_env = None
    new_env = None
    try:
        config = load_config()
        if slot not in config["slots"]:
            raise RuntimeError(f"unknown slot: {slot}")
        item = config["slots"][slot]
        account = item["account"]
        old_env = Path(item["env"]).expanduser()
        old = {}
        if old_env.is_file():
            old = json.loads(old_env.read_text(encoding="utf-8"))
        ttl = int(args.ttl or old.get("ttl_minutes") or 120)
        path = args.path or old.get("path") or DEFAULT_PATH
        scan = args.scan or old.get("scan_file") or DEFAULT_SCAN

        if token_expired(account):
            raise RuntimeError(f"account token expired: {account}")

        if old and not args.force:
            created = datetime.fromisoformat(old["created_at"])
            remaining = (created.timestamp() + ttl * 60 - time.time()) / 60
            if remaining > args.max_remaining:
                raise RuntimeError(
                    f"slot still has {remaining:.0f} min; use --force to rotate anyway"
                )
        else:
            remaining = None

        log(f"rotating {slot} account={account} ttl={ttl} remaining={remaining}")
        log(f"draining {slot}")
        manage("drain", slot)
        wait_for_no_jobs(slot, args.wait_jobs)
        state = wait_for_registerable_state(slot)
        log(f"coordinator state before stop: {state}")

        if old_env.is_file():
            log(f"stopping old notebook {old.get('notebook_id')}")
            stop_notebook(account, old_env)
            time.sleep(10)

        stamp = time.strftime("%Y%m%d-%H%M%S")
        last_error = "no attempt completed"
        for attempt in range(1, args.attempts + 1):
            new_env = NOTEBOOKS / f"{slot}-rotate-{stamp}-{attempt}.json"
            checked = NOTEBOOKS / f"{slot}-rotate-{stamp}-{attempt}.checked.json"
            for candidate in (new_env, checked):
                try:
                    candidate.unlink()
                except FileNotFoundError:
                    pass

            log(f"create attempt {attempt}/{args.attempts}: {account} ttl={ttl}")
            proc = run(
                [
                    PY,
                    KIT / "create_env.py",
                    "--account",
                    account,
                    "--ttl",
                    str(ttl),
                    "--path",
                    path,
                    "--scan-file",
                    scan,
                    "--out",
                    new_env,
                ],
                timeout=600,
                check=False,
            )
            if not new_env.is_file():
                last_error = f"create failed rc={getattr(proc, 'returncode', None)}"
                log(last_error)
                time.sleep(20)
                continue
            normalize_created(new_env)

            log("probing the real board id")
            proc = run(
                [PY, KIT / "probe_notebook.py", new_env, checked],
                timeout=180,
                check=False,
            )
            if not checked.is_file():
                last_error = f"probe failed rc={getattr(proc, 'returncode', None)}"
                log(last_error)
                stop_notebook(account, new_env)
                time.sleep(10)
                continue
            data = normalize_created(checked)
            board = (data.get("physical_device_id") or "").strip().casefold()
            if not board:
                last_error = "probe returned an empty board id"
                log(last_error)
                stop_notebook(account, new_env)
                time.sleep(10)
                continue
            duplicates = other_boards(slot)
            if board in duplicates:
                last_error = f"duplicate board {board} (also used by {duplicates[board]})"
                log(last_error)
                stop_notebook(account, new_env)
                time.sleep(20)
                continue

            log(f"registering {slot} with board {board}")
            try:
                wait_for_registerable_state(slot, 120)
            except RuntimeError as error:
                last_error = str(error)
                log(last_error)
                stop_notebook(account, new_env)
                time.sleep(10)
                continue
            proc = manage("register", slot, checked)
            if proc is None or proc.returncode != 0:
                last_error = f"register failed rc={getattr(proc, 'returncode', None)}"
                log(last_error)
                stop_notebook(account, new_env)
                time.sleep(20)
                continue

            proc = manage("open", slot)
            if proc is None or proc.returncode != 0:
                log("open failed once; retrying after 10s")
                time.sleep(10)
                proc = manage("open", slot)
            if proc is None or proc.returncode != 0:
                raise RuntimeError(
                    f"registered but open failed rc={getattr(proc, 'returncode', None)}"
                )

            result = {
                "ok": True,
                "slot": slot,
                "account": account,
                "old_board": old.get("physical_device_id"),
                "new_board": board,
                "old_notebook": old.get("notebook_id"),
                "new_notebook": data.get("notebook_id"),
                "ttl_minutes": ttl,
                "created_at": data.get("created_at"),
                "expires_at": datetime.fromisoformat(data["created_at"]).timestamp()
                + ttl * 60,
                "attempt": attempt,
            }
            log(f"rotation complete: {json.dumps(result, ensure_ascii=False)}")
            return emit(result, 0)

        raise RuntimeError(last_error)
    except Exception as error:  # noqa: BLE001 - reported to the caller as JSON
        log(f"rotation failed: {error}")
        return emit(
            {
                "ok": False,
                "slot": slot,
                "account": account,
                "error": str(error),
                "new_notebook": (
                    json.loads(new_env.read_text(encoding="utf-8")).get("notebook_id")
                    if new_env and new_env.is_file()
                    else None
                ),
            },
            1,
        )


if __name__ == "__main__":
    raise SystemExit(main())
