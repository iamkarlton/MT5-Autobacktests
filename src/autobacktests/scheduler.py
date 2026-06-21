"""Background queue scheduler — dispatches queued tests when MT5 instances are free."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from utils.config_loader import REPO_ROOT, load_yaml

log = logging.getLogger(__name__)

_DEFAULT_POLL_SECONDS = 5.0


def _poll_interval() -> float:
    try:
        cfg = load_yaml(REPO_ROOT / "config" / "global.yaml")
        workers = cfg.get("workers") or {}
        return float(workers.get("poll_interval_seconds") or _DEFAULT_POLL_SECONDS)
    except Exception:  # noqa: BLE001
        return _DEFAULT_POLL_SECONDS


def _scheduler_enabled_default() -> bool:
    try:
        cfg = load_yaml(REPO_ROOT / "config" / "global.yaml")
        workers = cfg.get("workers") or {}
        return bool(workers.get("scheduler_enabled", True))
    except Exception:  # noqa: BLE001
        return True


async def scheduler_loop(stop_event: asyncio.Event, state: "SchedulerState") -> None:
    """Periodically call dispatch_once() until stop_event is set."""
    from autobacktests.queue import dispatch_once

    interval = _poll_interval()
    state.poll_interval_seconds = interval
    log.info("Queue scheduler started (poll=%.1fs)", interval)
    while not stop_event.is_set():
        if state.enabled:
            try:
                started = await asyncio.to_thread(dispatch_once)
                state.last_dispatch = started
                state.last_error = None
                if started:
                    log.info("Scheduler dispatched: %s", started)
            except Exception as exc:  # noqa: BLE001
                state.last_error = str(exc)
                log.exception("Scheduler dispatch failed")
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=interval)
        except asyncio.TimeoutError:
            pass
    log.info("Queue scheduler stopped")
    state.running = False


class SchedulerState:
    """Track scheduler lifecycle for API introspection."""

    def __init__(self) -> None:
        self.enabled = _scheduler_enabled_default()
        self.running = False
        self.poll_interval_seconds = _poll_interval()
        self.last_dispatch: list[str] = []
        self.last_error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "running": self.running,
            "poll_interval_seconds": self.poll_interval_seconds,
            "last_dispatch": self.last_dispatch,
            "last_error": self.last_error,
        }


scheduler_state = SchedulerState()


class SchedulerController:
    """Start/stop the asyncio scheduler task from the API lifespan or routes."""

    def __init__(self) -> None:
        self._stop_event: asyncio.Event | None = None
        self._task: asyncio.Task | None = None

    @property
    def is_active(self) -> bool:
        return self._task is not None and not self._task.done()

    async def start(self, *, user_request: bool = False) -> None:
        if self.is_active:
            if user_request:
                scheduler_state.enabled = True
            return
        self._stop_event = asyncio.Event()
        if user_request:
            scheduler_state.enabled = True
        scheduler_state.running = True
        self._task = asyncio.create_task(scheduler_loop(self._stop_event, scheduler_state))

    async def stop(self) -> None:
        scheduler_state.enabled = False
        if self._stop_event is not None:
            self._stop_event.set()
        if self._task is not None:
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        self._stop_event = None
        scheduler_state.running = False


scheduler_controller = SchedulerController()
