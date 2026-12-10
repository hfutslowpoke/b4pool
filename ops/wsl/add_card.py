#!/usr/bin/env python3
"""Try to add one extra 910B4 card to the pool.

Strategy:
  * try each configured GitCode account once, starting from the last position;
  * refresh an expired access token once before skipping the account;
  * create a second 2h Notebook, probe the real board id and refuse duplicates;
  * reuse an existing board-less slot or add a new ``b4-tN`` slot.

The script has a cooldown so a 30-minute wake loop does not create Notebooks
on every run.  Use ``--force`` for a manual attempt.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from pool_common import (
    DEFAULT_PATH,
    DEFAULT_SCAN,
    KIT,
    NOTEBOOKS,
    OPS_STATE,
    PY,
    ensure_ops_state,
    load_config,
    log,
    manage,
    normalize_created,
    other_boards,
    other_notebooks,
    read_descriptor,
    run,
    save_config,
    stop_notebook,
    token_expired,
)

STATE_FILE = OPS_STATE / "last-add.json"


def account_order() -> list:
    """Unique accounts from the current pool configuration, in config order."""
    config = load_config()
    ordered = []
    for item in config["slots"].values():
        account = item.get("account")
        if account and account not in ordered:
            ordered.append(account)
    return ordered


def emit(result: dict, code: int = 0) -> int:
    print("RESULT " + json.dumps(result, ensure_ascii=False), flush=True)
    return code


def read_state() -> dict:
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def write_state(result: dict) -> None:
    ensure_ops_state()
    STATE_FILE.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


def target_slot(account: str):
    """Return (slot, is_new). Reuse a board-less slot for the same account."""
    config = load_config()
    for name, item in config["slots"].items():
        if item.get("account") != account:
            continue
        row = read_descriptor(Path(item["env"]).expanduser())
        if not row.get("physical_device_id"):
            return name, False
    used = set(config["slots"])
    index = 6
    while f"b4-t{index}" in used:
        index += 1
    return f"b4-t{index}", True


def account_path_scan(account: str):
    config = load_config()
    for item in config["slots"].values():
        if item.get("account") != account:
            continue
        row = read_descriptor(Path(item["env"]).expanduser())
        if row.get("path"):
            return row.get("path"), row.get("scan_file") or DEFAULT_SCAN
    return DEFAULT_PATH, DEFAULT_SCAN


def add_slot(name: str, account: str) -> None:
    config = load_config()
    config["slots"][name] = {
        "env": str(NOTEBOOKS / f"{name}-pending.json"),
        "account": account,
        "drain": True,
    }
    save_config(config)


def remove_slot(name: str) -> None:
    config = load_config()
    config["slots"].pop(name, None)
    save_config(config)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ttl", type=int, default=120)
    parser.add_argument("--max-accounts", type=int, default=2)
    parser.add_argument("--cooldown-min", type=int, default=90)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    ensure_ops_state()
    previous = read_state()
    if (
        previous
        and not args.force
        and time.time() - float(previous.get("at") or 0) < args.cooldown_min * 60
    ):
        return emit(
            {
                "ok": False,
                "skipped": True,
                "reason": "cooldown",
                "last": previous,
                "cooldown_min": args.cooldown_min,
            },
            0,
        )

    config = load_config()
    draining_accounts = set()
    for item in config["slots"].values():
        if not item.get("drain"):
            continue
        row = read_descriptor(Path(item["env"]).expanduser())
        if row.get("physical_device_id"):
            draining_accounts.add(item.get("account"))
    order = account_order()
    if not order:
        result = {"ok": False, "at": time.time(), "error": "no accounts configured"}
        write_state(result)
        return emit(result, 1)
    start_index = int(previous.get("next_index") or 0) % len(order)
    ordered = order[start_index:] + order[:start_index]
    accounts = [account for account in ordered if account not in draining_accounts]
    if args.max_accounts > 0:
        accounts = accounts[: args.max_accounts]
    next_index = start_index
    if accounts:
        next_index = (order.index(accounts[-1]) + 1) % len(order)

    last_error = "no account attempted"
    for account in accounts:
        if token_expired(account):
            log(f"{account}: access token expired; trying one refresh")
            run(
                [PY, KIT / "refresh_tokens.py", "--account", account],
                timeout=60,
                check=False,
            )
            if token_expired(account):
                last_error = f"{account}: token expired"
                log(last_error)
                continue

        path, scan = account_path_scan(account)
        slot, is_new = target_slot(account)
        log(f"trying {account} -> {slot} (new={is_new}) ttl={args.ttl}")
        new_env = None
        checked = None
        can_stop = False
        try:
            if is_new:
                add_slot(slot, account)
            else:
                # Make sure the reused slot is drained before register.
                manage("drain", slot)

            stamp = time.strftime("%Y%m%d-%H%M%S")
            new_env = NOTEBOOKS / f"{slot}-add-{stamp}.json"
            checked = NOTEBOOKS / f"{slot}-add-{stamp}.checked.json"
            for candidate in (new_env, checked):
                try:
                    candidate.unlink()
                except FileNotFoundError:
                    pass

            proc = run(
                [
                    PY,
                    KIT / "create_env.py",
                    "--account",
                    account,
                    "--ttl",
                    str(args.ttl),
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
                last_error = (
                    f"{account}: create failed rc={getattr(proc, 'returncode', None)}"
                )
                log(last_error)
                if is_new:
                    remove_slot(slot)
                continue
            normalize_created(new_env)

            # GitCode returns the account's existing Notebook instead of
            # creating a second one.  That Notebook belongs to another slot:
            # never stop it, just report that this account cannot add a card.
            created_row = normalize_created(new_env)
            existing = other_notebooks(slot)
            existing_slot = None
            notebook_id = created_row.get("notebook_id")
            base_url = created_row.get("base_url")
            if notebook_id:
                existing_slot = existing.get(("notebook_id", notebook_id))
            if not existing_slot and base_url:
                existing_slot = existing.get(("base_url", base_url))
            if existing_slot:
                last_error = (
                    f"{account}: platform returned existing Notebook "
                    f"{notebook_id!r} (slot {existing_slot}); "
                    "this account cannot create a second one"
                )
                log(last_error)
                if is_new:
                    remove_slot(slot)
                continue
            can_stop = True

            proc = run(
                [PY, KIT / "probe_notebook.py", new_env, checked],
                timeout=180,
                check=False,
            )
            if not checked.is_file():
                last_error = (
                    f"{account}: probe failed rc={getattr(proc, 'returncode', None)}"
                )
                log(last_error)
                if can_stop:
                    stop_notebook(account, new_env)
                if is_new:
                    remove_slot(slot)
                continue
            data = normalize_created(checked)
            board = (data.get("physical_device_id") or "").strip().casefold()
            duplicates = other_boards(slot)
            if not board or board in duplicates:
                last_error = (
                    f"{account}: duplicate/empty board {board!r}"
                    + (f" (also {duplicates[board]})" if board in duplicates else "")
                )
                log(last_error)
                if can_stop:
                    stop_notebook(account, new_env)
                if is_new:
                    remove_slot(slot)
                continue

            proc = manage("register", slot, checked)
            if proc is None or proc.returncode != 0:
                last_error = (
                    f"{account}: register failed rc={getattr(proc, 'returncode', None)}"
                )
                log(last_error)
                if can_stop:
                    stop_notebook(account, new_env)
                if is_new:
                    remove_slot(slot)
                continue
            proc = manage("open", slot)
            if proc is None or proc.returncode != 0:
                time.sleep(10)
                proc = manage("open", slot)
            if proc is None or proc.returncode != 0:
                last_error = (
                    f"{account}: registered but open failed "
                    f"rc={getattr(proc, 'returncode', None)}"
                )
                log(last_error)
                # Keep the registered slot; the next maintenance run can open it.
                continue

            result = {
                "ok": True,
                "at": time.time(),
                "account": account,
                "slot": slot,
                "is_new_slot": is_new,
                "board": board,
                "notebook_id": data.get("notebook_id"),
                "ttl_minutes": args.ttl,
                "created_at": data.get("created_at"),
                "next_index": next_index,
            }
            write_state(result)
            log(f"added card: {json.dumps(result, ensure_ascii=False)}")
            return emit(result, 0)
        except Exception as error:  # noqa: BLE001
            last_error = f"{account}: {error}"
            log(last_error)
            if can_stop and new_env and new_env.is_file():
                stop_notebook(account, new_env)
            if is_new:
                try:
                    remove_slot(slot)
                except Exception:
                    pass

    result = {
        "ok": False,
        "at": time.time(),
        "error": last_error,
        "tried": accounts,
        "next_index": next_index,
    }
    write_state(result)
    return emit(result, 1)


if __name__ == "__main__":
    raise SystemExit(main())
