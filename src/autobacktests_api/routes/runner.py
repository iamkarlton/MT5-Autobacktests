"""Runner / queue / MT5 instances / scheduler control."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from autobacktests.folder import batch_progress, list_batch_manifests, load_batch_manifest
from autobacktests.queue import dispatch_once, list_queued_runs, queue_item_fields, queue_summary
from autobacktests.scheduler import scheduler_controller, scheduler_state
from autobacktests.status import is_instance_locked, list_instance_locks

router = APIRouter(tags=["runner"])


@router.get("/scheduler")
def get_scheduler() -> dict[str, Any]:
    return scheduler_state.to_dict()


@router.post("/scheduler/stop")
async def stop_scheduler() -> dict[str, Any]:
    await scheduler_controller.stop()
    return {"status": "stopped", **scheduler_state.to_dict()}


@router.post("/scheduler/start")
async def start_scheduler() -> dict[str, Any]:
    await scheduler_controller.start(user_request=True)
    return {"status": "started", **scheduler_state.to_dict()}


@router.get("/runner/instances")
def get_instances() -> dict[str, Any]:
    locks = list_instance_locks()
    summary = queue_summary()
    for inst in summary.get("instances") or []:
        iid = inst["id"]
        extra = locks.get(iid, {})
        inst["active_run"] = extra.get("active_run") or inst.get("active_run")
    return {"scheduler": scheduler_state.to_dict(), **summary}


@router.post("/runner/instances/{instance_id}/release-stale-lock")
def release_stale_lock(instance_id: str) -> dict[str, Any]:
    from autobacktests.status import _lock_path, _read_lock_pid

    locked, pid = is_instance_locked(instance_id)
    if locked:
        raise HTTPException(
            status_code=409,
            detail=f"Instance {instance_id!r} lock held by live pid={pid}",
        )
    lock_file = _lock_path(instance_id)
    stale_pid = _read_lock_pid(lock_file)
    if stale_pid is None and not lock_file.is_file():
        return {"status": "no_lock", "instance_id": instance_id}
    try:
        lock_file.unlink()
    except OSError as e:
        raise HTTPException(status_code=500, detail=str(e)) from e
    return {"status": "released", "instance_id": instance_id, "stale_pid": stale_pid}


@router.get("/queue")
def get_queue() -> dict[str, Any]:
    return {
        "summary": queue_summary(),
        "scheduler": scheduler_state.to_dict(),
        "queued": [queue_item_fields(q) for q in list_queued_runs()],
    }


@router.get("/batches")
def list_batches() -> dict[str, Any]:
    manifests = list_batch_manifests()
    batches = []
    for m in manifests:
        bid = str(m.get("batch_id") or "")
        if not bid:
            continue
        prog = batch_progress(bid)
        batches.append({
            "batch_id": bid,
            "batch_label": m.get("batch_label"),
            "created_at": m.get("created_at"),
            "total": prog["total"],
            "done_count": prog["done_count"],
            "active_run": prog["active_run"],
            "next_queued": prog["next_queued"],
        })
    return {"batches": batches}


@router.get("/batches/{batch_id}")
def get_batch(batch_id: str) -> dict[str, Any]:
    prog = batch_progress(batch_id)
    if not prog["runs"] and not load_batch_manifest(batch_id):
        raise HTTPException(status_code=404, detail="batch not found")
    return prog


@router.post("/queue/dispatch")
def post_dispatch() -> dict[str, Any]:
    started = dispatch_once()
    return {"started": started}
