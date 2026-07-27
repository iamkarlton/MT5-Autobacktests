"""File-based task queue and dispatch to MT5 instances."""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

import psutil

from utils.config_loader import load_mt5_instances_config
from utils.exceptions import ConfigError

from autobacktests.folder import TESTS_ROOT, list_tests, read_config, resolve_test_folder
from autobacktests.orchestrator import spawn_runner
from autobacktests.status import dispatch_lock, is_instance_locked, read_status, write_status

_dispatch_lock = threading.Lock()
_TERMINAL_PHASES = frozenset({"done", "cancelled", "failed"})


def _active_batch_ids() -> set[str]:
    active: set[str] = set()
    for item in list_tests():
        st = read_status(item["folder"])
        if not st:
            continue
        phase = str(st.get("phase") or "")
        if phase in _TERMINAL_PHASES or phase == "queued":
            continue
        cfg = item.get("config") or read_config(item["folder"])
        bid = cfg.get("batch_id")
        if bid:
            active.add(str(bid))
    return active


def select_next_dispatchable_run(pending: list[dict[str, Any]]) -> dict[str, Any] | None:
    """FIFO with strict batch ordering: one active run per batch_id."""
    if not pending:
        return None
    active_batches = _active_batch_ids()
    min_index_by_batch: dict[str, int] = {}
    for q in pending:
        cfg = q.get("config") or {}
        bid = cfg.get("batch_id")
        if not bid:
            continue
        idx = int(cfg.get("batch_index") or 0)
        bid_s = str(bid)
        cur = min_index_by_batch.get(bid_s)
        if cur is None or idx < cur:
            min_index_by_batch[bid_s] = idx

    for q in pending:
        cfg = q.get("config") or {}
        bid = cfg.get("batch_id")
        if not bid:
            return q
        bid_s = str(bid)
        if bid_s in active_batches:
            continue
        idx = int(cfg.get("batch_index") or 0)
        if idx == min_index_by_batch.get(bid_s):
            return q
    return None


def queue_item_fields(item: dict[str, Any]) -> dict[str, Any]:
    cfg = item.get("config") or {}
    return {
        "run_id": item["run_id"],
        "created_at": item.get("created_at"),
        "ea": cfg.get("ea"),
        "symbol": cfg.get("symbol"),
        "timeframe": cfg.get("timeframe"),
        "batch_id": cfg.get("batch_id"),
        "batch_index": cfg.get("batch_index"),
        "batch_total": cfg.get("batch_total"),
        "batch_label": cfg.get("batch_label"),
    }


def enabled_instances() -> list[dict[str, Any]]:
    try:
        cfg = load_mt5_instances_config()
    except ConfigError:
        return []
    out: list[dict[str, Any]] = []
    for inst in cfg.get("instances") or []:
        if isinstance(inst, dict) and inst.get("enabled"):
            out.append(inst)
    return out


def _pid_alive(pid: Any) -> bool:
    if pid is None:
        return False
    try:
        return psutil.pid_exists(int(pid))
    except (TypeError, ValueError):
        return False


def _awaiting_dispatch(st: dict[str, Any]) -> bool:
    """True if run is queued and not already claimed by a live spawn."""
    if st.get("phase") != "queued":
        return False
    spawn_pid = st.get("spawn_pid")
    if spawn_pid is not None and _pid_alive(spawn_pid):
        return False
    return True


def list_queued_runs() -> list[dict[str, Any]]:
    queued: list[dict[str, Any]] = []
    for item in list_tests():
        st = read_status(item["folder"])
        if st and _awaiting_dispatch(st):
            queued.append({**item, "status": st})
    queued.sort(key=lambda d: d.get("created_at") or "")
    return queued


def assign_instance_to_run(folder: Path, instance_id: str) -> None:
    cfg_path = folder / "config.json"
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    cfg["mt5_instance_id"] = instance_id
    cfg_path.write_text(
        json.dumps(cfg, indent=2, default=str, ensure_ascii=False),
        encoding="utf-8",
    )
    write_status(folder, mt5_instance_id=instance_id)


def dispatch_once() -> list[str]:
    """Start at most one queued test per free enabled MT5 instance."""
    with _dispatch_lock:
        with dispatch_lock() as acquired:
            if not acquired:
                # Another process won the dispatcher claim and will process
                # the same shared queue.
                return []
            started: list[str] = []
            for inst in enabled_instances():
                iid = str(inst.get("id") or "")
                if not iid:
                    continue
                locked, _ = is_instance_locked(iid)
                if locked:
                    continue
                pending = list_queued_runs()
                run = select_next_dispatchable_run(pending)
                if not run:
                    break
                folder = Path(run["folder"])
                assign_instance_to_run(folder, iid)
                write_status(
                    folder,
                    phase="dispatching",
                    progress_pct=0,
                    phase_detail=f"spawning on {iid}",
                    error=None,
                    mt5_instance_id=iid,
                )
                pid = spawn_runner(folder)
                write_status(
                    folder,
                    phase="dispatching",
                    spawn_pid=pid,
                    phase_detail=f"dispatched to {iid} (pid={pid})",
                    mt5_instance_id=iid,
                )
                started.append(folder.name)
            return started


def enqueue_test(folder: Path) -> None:
    write_status(
        Path(folder),
        phase="queued",
        progress_pct=0,
        phase_detail="waiting for MT5 instance",
        error=None,
        spawn_pid=None,
    )


def queue_summary() -> dict[str, Any]:
    from autobacktests.status import active_test_folder, list_instance_locks

    locks = list_instance_locks()
    summary: dict[str, Any] = {
        "queued": len(list_queued_runs()),
        "instances": [],
    }
    for inst in enabled_instances():
        iid = str(inst.get("id") or "")
        locked, pid = is_instance_locked(iid)
        extra = locks.get(iid, {})
        active_run = extra.get("active_run")
        active_phase = None
        if active_run:
            st = read_status(TESTS_ROOT / active_run)
            active_phase = (st or {}).get("phase")
        summary["instances"].append({
            "id": iid,
            "enabled": True,
            "locked": locked,
            "pid": pid,
            "active_run": active_run,
            "active_phase": active_phase,
        })
    return summary
