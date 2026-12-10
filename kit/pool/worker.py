"""A single coordinator for several independent one-NPU notebooks."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tarfile
import tempfile
import time
from urllib.parse import urlsplit

from b4pool import job_path, open_database

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import b4ctl


GUARD = 15 * 60
POLL = 5
STALE = 45
OFFLINE_LIMIT = 60
TRANSFER = 30
BUILD_WINDOW = 2
UPSTREAM = ("upload", "build", "ready")
ACTIVE = (*UPSTREAM, "npu", "verify", "collect")
LEGACY_SDK_SOURCE = re.compile(
    r"""^\s*(?:source|\.)\s+['"]?/opt/conda/Ascend/cann-9\.0\.0/set_env\.sh['"]?(?=\s|$)""",
    re.MULTILINE,
)


@dataclass(frozen=True)
class Slot:
    name: str
    account: str
    generation: str
    url: str
    expires: float
    draining: bool
    physical_device_id: str | None = None


def slots_from(config):
    slots = {}
    invalid = set()
    for name, item in config["slots"].items():
        try:
            env = Path(item["env"]).expanduser()
            row = json.loads(env.read_text())
            if not all(isinstance(row[key], str) and row[key]
                       for key in ("account", "notebook_id", "base_url")):
                raise ValueError("incomplete notebook identity")
            if "account" in item and row["account"] != item["account"]:
                raise ValueError("unexpected account")
            created = datetime.fromisoformat(row["created_at"])
            if created.tzinfo is None:
                raise ValueError("created_at needs a timezone")
            expires = created.timestamp() + int(row["ttl_minutes"]) * 60
            physical_id = row.get("physical_device_id")
            if physical_id is not None:
                if not isinstance(physical_id, str) or not physical_id.strip():
                    raise ValueError("invalid physical_device_id")
                physical_id = physical_id.strip().casefold()
            slots[name] = Slot(name, row["account"], row["notebook_id"], row["base_url"], expires,
                               bool(item.get("drain", False)), physical_id)
        except FileNotFoundError:
            continue
        except (OSError, ValueError, KeyError, TypeError):
            invalid.add(name)
    for identity in ("generation", "url", "physical_device_id"):
        seen = {}
        for name, slot in slots.items():
            value = getattr(slot, identity)
            if value is None:
                continue
            if value in seen:
                invalid.update((seen[value], name))
            else:
                seen[value] = name
    by_account = {}
    for slot in slots.values():
        by_account.setdefault(slot.account, []).append(slot)
    for siblings in by_account.values():
        if len(siblings) > 1:
            # A slot waiting for its new board must not invalidate the
            # account's other, already verified slot.  Only the slot whose
            # board is unknown is unusable.
            invalid.update(
                slot.name for slot in siblings if slot.physical_device_id is None
            )
    return {name: slot for name, slot in slots.items() if name not in invalid}, invalid


def probe(slot):
    client = b4ctl.Jupyter(slot.url, slot.account)
    with client.s.get(client.base + "/api/contents", params={"content": 0}, timeout=6) as reply:
        reply.raise_for_status()
        return reply.json().get("type") == "directory"


def remote_folder(job):
    identity = "\0".join(str(job[key]) for key in ("owner", "job", "generation"))
    return f"b4pool-{job['job'][:24]}-{hashlib.sha256(identity.encode()).hexdigest()[:24]}"


def remote_step(root, slot, job):
    phase = job["phase"]
    folder = remote_folder(job)
    local = job_path(root, job["owner"], job["job"])
    client = b4ctl.Jupyter(slot.url, slot.account)
    if phase == "upload":
        b4ctl.upload(client, folder, local / "payload", resume=True)
        return {"phase": "build" if (local / "payload/build.sh").is_file() else "ready"}
    if phase == "collect":
        with tempfile.TemporaryDirectory(prefix=".result-", dir=local) as temp:
            work = Path(temp)
            b4ctl.collect(client, (folder, "artifacts"), work / "artifacts")
            with tarfile.open(work / "artifacts.tar.gz", "w:gz") as archive:
                archive.add(work / "artifacts", arcname="artifacts")
            (work / "artifacts.tar.gz").replace(local / "artifacts.tar.gz")
        return {"phase": job["outcome"]}
    report = b4ctl.status(client, folder, phase)
    if report["state"] == "missing":
        # Remote start uses an exclusive stage directory, including after lost acknowledgements.
        b4ctl.start(client, folder, phase)
        return {}
    if report["state"] == "failed":
        return {"phase": "collect", "outcome": "failed",
                "note": f"{phase} exited with {report.get('exit_code', 'unknown')}"}
    if phase == "npu" and "started_at" in report:
        started = report["started_at"]
        if report["state"] == "done":
            elapsed = max(0, report["finished_at"] - started)
            if (local / "payload/verify.sh").is_file():
                return {"phase": "verify", "npu_elapsed": elapsed}
            return {"phase": "collect", "outcome": "done", "npu_elapsed": elapsed}
        return {"npu_started": started}
    if report["state"] == "done":
        if phase == "build":
            return {"phase": "ready"}
        return {"phase": "collect", "outcome": "done"}
    return {}


def change(database, job, **fields):
    fields["updated"] = time.time()
    database.execute("UPDATE jobs SET " + ", ".join(f"{key}=?" for key in fields)
                     + " WHERE owner=? AND job=?", (*fields.values(), job["owner"], job["job"]))


def requeue(database, job, note):
    change(database, job, phase="queued", slot=None, generation=None, expires=None, note=note)


def active_by_slot(rows, names):
    return {name: [job for job in rows if job["slot"] == name and job["phase"] in ACTIVE]
            for name in names}


def npu_backlog(jobs, now):
    seconds = 0
    for job in jobs:
        if job["phase"] == "npu":
            elapsed = 0 if job["npu_started"] is None else max(0, now - job["npu_started"])
            seconds += max(30, job["npu_s"] - elapsed)
        elif job["phase"] in UPSTREAM:
            seconds += job["npu_s"]
    return int(seconds)


def uses_literal_legacy_sdk(root, job):
    payload = job_path(root, job["owner"], job["job"]) / "payload"
    for name in ("build.sh", "run_npu.sh", "verify.sh"):
        script = payload / name
        if script.is_file() and LEGACY_SDK_SOURCE.search(script.read_text(errors="replace")):
            return True
    return False


def choose_slot(job, slots, by_slot, now, *, legacy_sdk=False):
    options = []
    for name, slot in slots.items():
        backlog = by_slot[name]
        if slot.draining or sum(task["phase"] in UPSTREAM for task in backlog) >= BUILD_WINDOW:
            continue
        if legacy_sdk and urlsplit(slot.url).path.startswith("/online-action/"):
            continue
        eta = max(job["build_s"] + TRANSFER, npu_backlog(backlog, now)) + job["npu_s"]
        if now + eta + GUARD < slot.expires:
            options.append((eta, len(backlog), -slot.expires, name))
    return slots[min(options)[-1]] if options else None


def allocate(database, rows, slots, now, root=None):
    by_slot = active_by_slot(rows, slots)
    pressure = {}
    for job in rows:
        if job["phase"] in (*UPSTREAM, "npu"):
            family = job["job"].partition("-")[0]
            pressure[family] = pressure.get(family, 0) + 1
    queued = [job for job in rows if job["phase"] == "queued"]
    legacy = {(job["owner"], job["job"]) for job in queued
              if root is not None and uses_literal_legacy_sdk(root, job)}
    while queued:
        queued.sort(key=lambda job: (pressure.get(job["job"].partition("-")[0], 0), job["queued"]))
        for job in queued:
            slot = choose_slot(job, slots, by_slot, now,
                               legacy_sdk=(job["owner"], job["job"]) in legacy)
            if slot is not None:
                break
        else:
            return
        fields = {"slot": slot.name, "generation": slot.generation, "expires": slot.expires,
                  "phase": "upload", "note": None}
        change(database, job, **fields)
        by_slot[slot.name].append({**job, **fields})
        family = job["job"].partition("-")[0]
        pressure[family] = pressure.get(family, 0) + 1
        queued.remove(job)


def grant_npu(database, rows, slots, now):
    for name, jobs in active_by_slot(rows, slots).items():
        if any(job["phase"] == "npu" for job in jobs):
            continue
        ready = sorted((job for job in jobs if job["phase"] == "ready"),
                       key=lambda job: job["queued"])
        for job in ready:
            if now + job["npu_s"] + GUARD >= job["expires"]:
                requeue(database, job, "requeued before NPU near notebook expiry")
            else:
                # Commit this grant before sending any network request.
                change(database, job, phase="npu", npu_started=None, note=None)
                break


def read_active(database):
    return [dict(row) for row in database.execute(
        "SELECT * FROM jobs WHERE phase NOT IN ('done','failed','lost')")]


def write_status(root, config, slots, invalid, usable, health, rows, now):
    summaries = []
    for name in config["slots"]:
        slot = slots.get(name)
        jobs = [job for job in rows if job["slot"] == name]
        if name in invalid:
            state = "invalid"
        elif slot is None:
            state = "unconfigured"
        elif slot.expires <= now:
            state = "expired"
        elif name not in usable:
            state = "offline" if slot.generation in health else "checking"
        elif slot.draining or slot.expires - now <= GUARD:
            state = "draining"
        else:
            state = "online"
        summaries.append({
            "slot": name, "state": state, "expires_at": slot.expires if slot else None,
            "npu": next((f"{job['owner']}/{job['job']}" for job in jobs if job["phase"] == "npu"),
                        None),
            "building_or_ready": sum(job["phase"] in UPSTREAM for job in jobs),
            "estimated_npu_backlog_sec": npu_backlog(jobs, now),
        })
    temporary = root / "slots-status.tmp"
    temporary.write_text(json.dumps({"at": now, "slots": summaries}))
    temporary.replace(root / "slots-status.json")


def run_loop(root, config_path, database, pool):
    pending = {}
    checks = {}
    health = {}
    down_since = {}
    retries = {}
    while True:
        now = time.time()
        try:
            config = json.loads(config_path.read_text())
            slots, invalid = slots_from(config)
        except (OSError, ValueError, KeyError) as error:
            print(f"Waiting for valid pool configuration ({type(error).__name__})", flush=True)
            time.sleep(POLL)
            continue
        for generation, future in list(checks.items()):
            if future.done():
                try:
                    health[generation] = (now, future.result())
                except Exception:
                    health[generation] = (now, False)
                if health[generation][1]:
                    down_since.pop(generation, None)
                else:
                    down_since.setdefault(generation, now)
                del checks[generation]
        usable = {}
        for name, slot in slots.items():
            if slot.expires <= now:
                continue
            checked, reachable = health.get(slot.generation, (0, False))
            if now - checked >= 20 and slot.generation not in checks:
                checks[slot.generation] = pool.submit(probe, slot)
            if reachable and now - checked < STALE:
                usable[name] = slot
        with database:
            for key, (job, future) in list(pending.items()):
                if not future.done():
                    continue
                del pending[key]
                try:
                    fields = future.result()
                except Exception as error:
                    # Never release an in-flight NPU on a connection failure.
                    attempts, _ = retries.get(key, (0, 0))
                    attempts += 1
                    retries[key] = (attempts, now + min(60, POLL * attempts))
                    fields = {"note": f"{job['phase']} retry after {type(error).__name__}"}
                    if job["phase"] == "upload" and attempts >= 5:
                        fields = {"phase": "failed",
                                  "note": "upload failed after five attempts; NPU was not started"}
                        retries.pop(key, None)
                else:
                    retries.pop(key, None)
                    if job["note"] and job["phase"] != "collect" and "note" not in fields:
                        fields["note"] = None
                if fields:
                    change(database, job, **fields)
            rows = read_active(database)
            for job in rows:
                slot = slots.get(job["slot"])
                key = (job["owner"], job["job"])
                if job["phase"] == "queued" or key in pending:
                    continue
                if job["phase"] == "collect":
                    archive = job_path(root, *key) / "artifacts.tar.gz"
                    if archive.is_file():
                        change(database, job, phase=job["outcome"])
                        continue
                rolled = now >= job["expires"] or (slot and slot.generation != job["generation"])
                down = now - down_since.get(job["generation"], now) >= OFFLINE_LIMIT
                if rolled or (down and job["phase"] in UPSTREAM):
                    if job["phase"] in UPSTREAM:
                        reason = "notebook rollover" if rolled else "notebook offline"
                        requeue(database, job, f"requeued before NPU after {reason}")
                    else:
                        change(database, job, phase="lost",
                               note="notebook expired or changed before artifacts were archived")
                    retries.pop(key, None)
            allocate(database, read_active(database), usable, now, root)
            grant_npu(database, read_active(database), usable, now)
        rows = read_active(database)
        for job in rows:
            key = (job["owner"], job["job"])
            slot = usable.get(job["slot"])
            if (slot and slot.generation == job["generation"]
                    and job["phase"] in ACTIVE and job["phase"] != "ready"
                    and key not in pending and now >= retries.get(key, (0, 0))[1]):
                pending[key] = (job, pool.submit(remote_step, root, slot, job))
        write_status(root, config, slots, invalid, usable, health, rows, now)
        time.sleep(POLL)


def serve(root, config_path):
    config = json.loads(config_path.read_text())
    os.environ["GITCODE_ACCOUNT_DIR"] = str(Path(config["account_dir"]).expanduser())
    # The legacy client resolves its account directory at import time.
    sys.modules["jupyter_client_ws"].ACCOUNTS = os.environ["GITCODE_ACCOUNT_DIR"]
    database = open_database(root)
    with (root / "worker.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("another coordinator is already running")
        with ThreadPoolExecutor(max_workers=32) as pool:
            run_loop(root, config_path, database, pool)
