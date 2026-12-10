"""Privacy-preserving status payload for the public B4Pool dashboard.

The dashboard is intentionally readable without an Owner Token.  This module
therefore never forwards owner names, job IDs, Notebook IDs, board serials or
credentials.  Job/owner identities are replaced by stable, truncated SHA-256
references; the UI can still tell jobs apart without learning who submitted
them.

The payload is derived from the same two sources as the coordinator:

* ``<state_dir>/slots-status.json`` — the coordinator's slot snapshot;
* the active rows returned by ``b4pool.pool_status()`` — the job queue.

It is a read-only view.  Scheduling decisions are still made by the
coordinator; the ETA is an estimate for humans, not a promise.
"""
from __future__ import annotations

import hashlib
import time
from typing import Any

SCHEMA = "b4pool.public-status.v1"

ACTIVE_PHASES = (
    "queued",
    "upload",
    "build",
    "ready",
    "npu",
    "verify",
    "collect",
)
UPSTREAM_PHASES = ("upload", "build", "ready")
TERMINAL_PHASES = ("done", "failed", "lost")

# Keep these in sync with worker.py.  They are part of the public ETA contract.
GUARD_SEC = 15 * 60
TRANSFER_SEC = 30


def _float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _int(value: Any, default: int = 0) -> int:
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return default


def _stable_ref(owner: Any, job: Any) -> str:
    """Stable, non-reversible reference used by the public UI."""
    raw = f"{owner or ''}\0{job or ''}".encode("utf-8", "replace")
    return "job-" + hashlib.sha256(raw).hexdigest()[:10]


def _slot_view(slot: dict[str, Any], now: float) -> dict[str, Any]:
    expires = slot.get("expires_at")
    expires_at = _float(expires, 0.0) if expires is not None else None
    if expires_at == 0.0:
        expires_at = None
    state = str(slot.get("state") or "unknown")
    return {
        "id": str(slot.get("slot") or "unknown"),
        "state": state,
        "expires_at": expires_at,
        "expires_in_sec": None if expires_at is None else max(0, int(expires_at - now)),
        "npu_busy": bool(slot.get("npu")),
        "upstream_jobs": _int(slot.get("building_or_ready")),
        "backlog_sec": _int(slot.get("estimated_npu_backlog_sec")),
        # Only an ``online`` slot accepts a new job.  ``draining`` slots finish
        # their current work but are deliberately excluded from new ETA.
        "accepting": state == "online" and expires_at is not None and expires_at > now,
    }


def _job_view(job: dict[str, Any], now: float, position: int | None = None) -> dict[str, Any]:
    phase = str(job.get("phase") or "unknown")
    queued_at = _float(job.get("queued"), now)
    npu_budget = _int(job.get("npu_s"), 180)
    started = job.get("npu_started")
    npu_elapsed = None
    npu_remaining = None
    if phase == "npu":
        if isinstance(started, (int, float)):
            npu_elapsed = max(0, int(now - started))
            npu_remaining = max(0, npu_budget - npu_elapsed)
        else:
            npu_remaining = npu_budget
    return {
        "ref": _stable_ref(job.get("owner"), job.get("job")),
        "phase": phase,
        "position": position,
        "queued_at": queued_at,
        "wait_sec": max(0, int(now - queued_at)),
        "build_budget_sec": _int(job.get("build_s"), 60),
        "npu_budget_sec": npu_budget,
        "npu_elapsed_sec": npu_elapsed,
        "npu_remaining_sec": npu_remaining,
        "slot": job.get("slot"),
    }


def _simulate_queue(
    slots: list[dict[str, Any]],
    queued: list[dict[str, Any]],
    now: float,
) -> list[dict[str, Any]]:
    """Estimate start/finish times for queued jobs.

    This is intentionally a small, conservative simulation: each online slot
    has a virtual finish time initialized from the coordinator's NPU backlog.
    Jobs are considered in submit order; each is placed on the slot that would
    finish it first while leaving the 15-minute lease guard intact.
    """
    available = [slot for slot in slots if slot["accepting"]]
    finish = {slot["id"]: now + slot["backlog_sec"] for slot in available}
    result: list[dict[str, Any]] = []

    for position, job in enumerate(queued, start=1):
        item = _job_view(job, now, position)
        build_budget = item["build_budget_sec"]
        npu_budget = item["npu_budget_sec"]
        best: tuple[tuple[float, float, str], dict[str, Any]] | None = None

        for slot in available:
            start = finish[slot["id"]] + build_budget + TRANSFER_SEC
            end = start + npu_budget
            if end + GUARD_SEC <= slot["expires_at"]:
                key = (end, start, slot["id"])
                if best is None or key < best[0]:
                    best = (key, slot)

        if best is None:
            item.update(
                {
                    "eta_sec": None,
                    "eta_start_at": None,
                    "finish_sec": None,
                    "slot": None,
                }
            )
        else:
            (end, start, slot_id), _slot = best
            finish[slot_id] = end
            item.update(
                {
                    "eta_sec": max(0, int(start - now)),
                    "eta_start_at": start,
                    "finish_sec": max(0, int(end - now)),
                    "slot": slot_id,
                }
            )
        result.append(item)

    return result


def build_payload(status: dict[str, Any] | None, now: float | None = None) -> dict[str, Any]:
    """Build the public, aggregate-only dashboard payload."""
    now = time.time() if now is None else float(now)
    status = status or {}

    raw_slots = status.get("slots")
    if not isinstance(raw_slots, list):
        raw_slots = []
    slots = [_slot_view(slot, now) for slot in raw_slots if isinstance(slot, dict)]

    raw_jobs = status.get("jobs")
    if not isinstance(raw_jobs, list):
        raw_jobs = []
    jobs = [
        job
        for job in raw_jobs
        if isinstance(job, dict) and job.get("phase") in ACTIVE_PHASES
    ]

    queued = sorted(
        (job for job in jobs if job.get("phase") == "queued"),
        key=lambda job: _float(job.get("queued"), now),
    )
    queue = _simulate_queue(slots, queued, now)
    active = [_job_view(job, now) for job in jobs if job.get("phase") != "queued"]

    by_phase = {phase: 0 for phase in ACTIVE_PHASES}
    for job in jobs:
        by_phase[job["phase"]] += 1

    total_slots = len(slots)
    online_slots = sum(1 for slot in slots if slot["state"] == "online")
    draining_slots = sum(1 for slot in slots if slot["state"] == "draining")
    invalid_slots = sum(1 for slot in slots if slot["state"] == "invalid")
    offline_slots = sum(
        1 for slot in slots if slot["state"] in {"offline", "checking", "expired", "unconfigured"}
    )

    next_start = [item["eta_sec"] for item in queue if item["eta_sec"] is not None]
    clear = [item["finish_sec"] for item in queue if item["finish_sec"] is not None]
    updated_at = _float(status.get("at"), now)
    age = max(0.0, now - updated_at)

    return {
        "schema": SCHEMA,
        "generated_at": now,
        "updated_at": updated_at,
        "age_sec": age,
        "stale": age > 90,
        "privacy": {
            "mode": "aggregate",
            "identities": "hashed",
            "owners": False,
            "job_ids": False,
            "boards": False,
        },
        "pool": {
            "state": "online" if online_slots else ("degraded" if total_slots else "empty"),
            "slots_total": total_slots,
            "slots_online": online_slots,
            "slots_draining": draining_slots,
            "slots_offline": offline_slots,
            "slots_invalid": invalid_slots,
            "slots_busy": sum(1 for slot in slots if slot["npu_busy"]),
            "slots_accepting": sum(1 for slot in slots if slot["accepting"]),
            "jobs_total": len(jobs),
            "jobs_active": len(active),
            "queue_total": len(queue),
            "active_npu": by_phase["npu"],
            "upstream_jobs": sum(by_phase[phase] for phase in UPSTREAM_PHASES),
        },
        "eta": {
            "next_start_sec": min(next_start) if next_start else (0 if not queue else None),
            "queue_clear_sec": max(clear) if clear else (0 if not queue else None),
            "guard_sec": GUARD_SEC,
            "transfer_sec": TRANSFER_SEC,
            "confidence": "estimate",
        },
        "slots": slots,
        "queue": queue,
        "active": active,
        "by_phase": by_phase,
        "notes": [
            "ETA is an estimate from current queue depth, budgets and lease expiry.",
            "Job references are stable hashes; the public view never exposes owners or job IDs.",
        ],
    }
