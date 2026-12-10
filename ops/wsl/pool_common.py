#!/usr/bin/env python3
"""Shared helpers for the 910B4 pool maintenance scripts.

These scripts run inside WSL as the ``b4pool`` user.  They deliberately use
absolute paths so they also work when launched from a Windows scheduled task.
"""
from __future__ import annotations

import base64
import json
import os
import sqlite3
import subprocess
import time
from datetime import datetime
from pathlib import Path

HOME = Path("/home/b4pool")
CFG = HOME / ".config/b4pool/default/pool.json"
KIT = HOME / ".local/share/910b4-pool/kit"
PY = HOME / ".config/b4pool/default/.venv/bin/python"
ACCOUNTS = HOME / ".config/b4pool/default/accounts"
NOTEBOOKS = HOME / ".config/b4pool/default/notebooks"
STATE = HOME / ".config/b4pool/default/state"
DB = STATE / "jobs.sqlite"

REPO = Path(__file__).resolve().parents[2]
OPS_STATE = REPO / "ops" / "state"
OPS_LOGS = REPO / "ops" / "logs"

DEFAULT_PATH = "tutorials/CANNBot/01_basics"
DEFAULT_SCAN = DEFAULT_PATH + "/01.01_cannbot_basics.ipynb"


def log(message: str) -> None:
    print(f"[pool] {message}", flush=True)


def run(cmd, timeout: int = 900, check: bool = True, cwd=None):
    """Run a command as the current user (b4pool) with GitCode env set."""
    env = os.environ.copy()
    env["GITCODE_ACCOUNT_DIR"] = str(ACCOUNTS)
    env["GITCODE_NO_PROXY"] = "1"
    env["PYTHONPATH"] = f"{KIT}:{KIT / 'pool'}"
    try:
        proc = subprocess.run(
            [str(item) for item in cmd],
            cwd=str(cwd or KIT),
            env=env,
            text=True,
            capture_output=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        log(f"timeout after {timeout}s: {' '.join(str(item) for item in cmd)}")
        if check:
            raise
        return None
    out = (proc.stdout or "").strip()
    err = (proc.stderr or "").strip()
    if out:
        log(out[-3000:])
    if err:
        log("stderr: " + err[-2000:])
    if check and proc.returncode != 0:
        raise RuntimeError(
            f"command failed rc={proc.returncode}: {' '.join(str(item) for item in cmd)}"
        )
    return proc


def load_config() -> dict:
    return json.loads(CFG.read_text(encoding="utf-8"))


def save_config(config: dict) -> None:
    temporary = CFG.with_name(CFG.name + ".tmp")
    temporary.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    temporary.replace(CFG)


def normalize_created(path) -> dict:
    """Normalise GitCode's ``+0800`` timestamp to the ISO form register expects."""
    path = Path(path)
    data = json.loads(path.read_text(encoding="utf-8"))
    created = data.get("created_at")
    if isinstance(created, str) and created.endswith("+0800"):
        data["created_at"] = created[:-5] + "+08:00"
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return data


def token_expired(account: str, skew: int = 300) -> bool:
    path = ACCOUNTS / f"{account}.oauth"
    try:
        raw = path.read_text(encoding="utf-8").strip()
    except OSError:
        return True
    parts = raw.split(".")
    if len(parts) < 2:
        return False
    try:
        payload = json.loads(
            base64.urlsafe_b64decode(parts[1] + "=" * (-len(parts[1]) % 4))
        )
        expires = payload.get("exp")
        return bool(expires and expires < time.time() + skew)
    except (ValueError, TypeError, json.JSONDecodeError):
        return False


def read_descriptor(path) -> dict:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def active_jobs(slot: str) -> list:
    if not DB.exists():
        return []
    with sqlite3.connect(f"file:{DB}?mode=ro", uri=True) as database:
        return database.execute(
            "SELECT job, phase FROM jobs WHERE slot=? "
            "AND phase NOT IN ('done','failed','lost')",
            (slot,),
        ).fetchall()


def slot_state(slot: str):
    try:
        snapshot = json.loads((STATE / "slots-status.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, None
    for item in snapshot.get("slots", []):
        if item.get("slot") == slot:
            return item.get("state"), snapshot.get("at")
    return None, snapshot.get("at")


def lease_expired(row: dict, now: float | None = None) -> bool:
    """True when the descriptor's Notebook lease is already over."""
    created = row.get("created_at")
    ttl = row.get("ttl_minutes")
    if not created or not ttl:
        return False
    try:
        start = datetime.fromisoformat(str(created).replace("Z", "+00:00"))
    except ValueError:
        return False
    if start.tzinfo is None:
        start = start.astimezone()
    return start.timestamp() + int(ttl) * 60 <= (now or time.time())


def descriptor_inactive(row: dict) -> bool:
    """A stopped or expired Notebook no longer owns its board."""
    return bool(row.get("stopped_at")) or lease_expired(row)


def other_boards(exclude: str) -> dict:
    """Map physical board -> slot for every active configured slot except ``exclude``."""
    config = load_config()
    boards = {}
    for name, item in config["slots"].items():
        if name == exclude:
            continue
        row = read_descriptor(Path(item["env"]).expanduser())
        board = row.get("physical_device_id")
        if board and not descriptor_inactive(row):
            boards[board.strip().casefold()] = name
    return boards


def other_notebooks(exclude: str) -> dict:
    """Map (notebook_id|base_url, value) -> slot for every other slot.

    GitCode returns the account's existing Notebook when the account already
    has one.  That is not a new candidate and must never be stopped.
    """
    config = load_config()
    notebooks = {}
    for name, item in config["slots"].items():
        if name == exclude:
            continue
        row = read_descriptor(Path(item["env"]).expanduser())
        for key in ("notebook_id", "base_url"):
            value = row.get(key)
            if value:
                notebooks[(key, value)] = name
    return notebooks


def manage(action: str, slot: str, descriptor=None):
    cmd = [PY, KIT / "pool/manage_slot.py", "--config", CFG, action, slot]
    if descriptor is not None:
        cmd.append(str(descriptor))
    return run(cmd, timeout=120, check=False, cwd=KIT / "pool")


def mark_stopped(env_file) -> None:
    """Record that a Notebook is stopped so its old board no longer blocks others."""
    path = Path(env_file)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if data.get("stopped_at"):
        return
    board = data.pop("physical_device_id", None)
    if board:
        data["previous_physical_device_id"] = board
    data["stopped_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def stop_notebook(account: str, env_file) -> None:
    if not Path(env_file).is_file():
        return
    proc = run(
        [PY, KIT / "stop_env.py", "--account", account, "--env-file", str(env_file)],
        timeout=120,
        check=False,
    )
    if proc is not None and proc.returncode == 0:
        mark_stopped(env_file)


def wait_for_no_jobs(slot: str, timeout: int) -> None:
    deadline = time.time() + timeout
    while True:
        jobs = active_jobs(slot)
        if not jobs:
            return
        if time.time() > deadline:
            raise RuntimeError(f"active jobs still running: {jobs}")
        log(f"waiting for {len(jobs)} active job(s): {jobs}")
        time.sleep(15)


def wait_for_registerable_state(slot: str, timeout: int = 180) -> str:
    deadline = time.time() + timeout
    state = None
    while time.time() < deadline:
        state, _ = slot_state(slot)
        if state in ("draining", "expired", "offline", "invalid"):
            return state
        time.sleep(5)
    raise RuntimeError(f"slot state {state!r} is not ready for register")


def ensure_ops_state() -> None:
    OPS_STATE.mkdir(parents=True, exist_ok=True)
    OPS_LOGS.mkdir(parents=True, exist_ok=True)
