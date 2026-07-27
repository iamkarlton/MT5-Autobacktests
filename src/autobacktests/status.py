"""Status + per-MT5-instance lock management."""

from __future__ import annotations

import json
import os
import tempfile
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

import psutil

from autobacktests.folder import TESTS_ROOT

LOCKS_DIR = TESTS_ROOT / ".locks"
# Legacy global lock (deprecated; kept for migration reads)
LOCK_FILE = TESTS_ROOT / ".running.lock"

_TERMINAL_PHASES = frozenset({"done", "failed", "cancelled"})
_ACTIVE_PHASES = frozenset({
    "queued", "dispatching", "baseline", "ohlc_opti", "selection",
    "tick_validation", "wfa", "excel",
})


def _lock_path(instance_id: str) -> Path:
    safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in instance_id)
    return LOCKS_DIR / f"{safe}.lock"


def _dispatch_lock_path() -> Path:
    return TESTS_ROOT / ".dispatch.lock"


_status_write_locks: dict[str, threading.Lock] = {}
_status_write_locks_guard = threading.Lock()


def _status_write_lock(path: Path) -> threading.Lock:
    key = str(path.resolve())
    with _status_write_locks_guard:
        lock = _status_write_locks.get(key)
        if lock is None:
            lock = threading.Lock()
            _status_write_locks[key] = lock
        return lock


def _is_transient_replace_error(exc: BaseException) -> bool:
    if isinstance(exc, PermissionError):
        return True
    if isinstance(exc, OSError) and getattr(exc, "winerror", None) == 5:
        return True
    if isinstance(exc, OSError) and exc.errno in (13, 16):  # EACCES, EBUSY
        return True
    return False


def _atomic_write_text(path: Path, content: str, *, retries: int = 8) -> None:
    """Atomic write with Windows-friendly retries (SSE/API may read status.json)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = _status_write_lock(path)
    with lock:
        last_err: BaseException | None = None
        for attempt in range(retries):
            fd, tmp = tempfile.mkstemp(
                prefix=path.name + ".", suffix=".tmp", dir=str(path.parent),
            )
            try:
                with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
                    f.write(content)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(tmp, path)
                return
            except Exception as e:
                last_err = e
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
                if _is_transient_replace_error(e) and attempt < retries - 1:
                    time.sleep(0.04 * (attempt + 1))
                    continue
                raise
        if last_err is not None:
            raise last_err


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def write_status(folder: Path, **fields: Any) -> dict[str, Any]:
    """Merge fields into status.json."""
    path = Path(folder) / "status.json"
    cur: dict[str, Any] = {}
    if path.is_file():
        try:
            cur = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            cur = {}
    cur.update(fields)
    if "started_at" not in cur and fields.get("phase") not in (None, "queued"):
        if fields.get("phase") in _ACTIVE_PHASES - {"queued"}:
            cur["started_at"] = _now()
    if fields.get("phase") in _TERMINAL_PHASES:
        cur.setdefault("finished_at", _now())
    cur["updated_at"] = _now()
    _atomic_write_text(path, json.dumps(cur, indent=2, default=str, ensure_ascii=False))
    return cur


def read_status(folder: Path) -> dict[str, Any] | None:
    path = Path(folder) / "status.json"
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def append_log(folder: Path, message: str) -> None:
    line = f"{_now()} | {message}\n"
    log = Path(folder) / "log.txt"
    log.parent.mkdir(parents=True, exist_ok=True)
    try:
        with log.open("a", encoding="utf-8") as f:
            f.write(line)
    except OSError:
        pass


def tail_log(folder: Path, lines: int = 50) -> str:
    log = Path(folder) / "log.txt"
    if not log.is_file():
        return ""
    try:
        data = log.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ""
    return "\n".join(data[-lines:])


def _read_lock_pid(lock_file: Path) -> int | None:
    if not lock_file.is_file():
        return None
    try:
        return int(lock_file.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None


def is_instance_locked(instance_id: str) -> tuple[bool, int | None]:
    pid = _read_lock_pid(_lock_path(instance_id))
    if pid is None:
        return False, None
    try:
        alive = psutil.pid_exists(pid)
    except Exception:  # noqa: BLE001
        alive = False
    return alive, pid


def _pid_is_alive(pid: int | None) -> bool:
    if pid is None:
        return False
    try:
        return psutil.pid_exists(pid)
    except Exception:  # noqa: BLE001
        return False


def _try_acquire_pid_lock(
    lock_file: Path,
    pid: int,
    *,
    retries: int = 4,
) -> tuple[bool, int | None]:
    """Claim ``lock_file`` atomically across processes."""
    lock_file.parent.mkdir(parents=True, exist_ok=True)
    for attempt in range(retries):
        try:
            fd = os.open(
                lock_file,
                os.O_CREAT | os.O_EXCL | os.O_WRONLY,
                0o600,
            )
        except FileExistsError:
            holder = _read_lock_pid(lock_file)
            if _pid_is_alive(holder):
                return False, holder

            # A competing process may have created the file but not written
            # its PID yet. Give that short window time to close before
            # treating a malformed lock as stale.
            if holder is None:
                try:
                    age = time.time() - lock_file.stat().st_mtime
                except OSError:
                    age = 0.0
                if age < 1.0 and attempt < retries - 1:
                    time.sleep(0.02 * (attempt + 1))
                    continue

            # Re-read immediately before removal so a live replacement is not
            # knowingly removed during stale-lock recovery.
            current_holder = _read_lock_pid(lock_file)
            if current_holder != holder or _pid_is_alive(current_holder):
                continue
            try:
                lock_file.unlink()
            except FileNotFoundError:
                pass
            except OSError:
                return False, current_holder
            continue

        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
                f.write(str(pid))
                f.flush()
                os.fsync(f.fileno())
        except Exception:
            try:
                lock_file.unlink()
            except OSError:
                pass
            raise
        return True, pid

    holder = _read_lock_pid(lock_file)
    return False, holder


def is_locked_by_alive_process(instance_id: str | None = None) -> tuple[bool, int | None]:
    """Check lock for one instance, or any instance if instance_id is None."""
    if instance_id:
        return is_instance_locked(instance_id)
    if not LOCKS_DIR.is_dir():
        # Legacy global lock
        pid = _read_lock_pid(LOCK_FILE)
        if pid is None:
            return False, None
        try:
            return psutil.pid_exists(pid), pid
        except Exception:  # noqa: BLE001
            return False, pid
    for lf in LOCKS_DIR.glob("*.lock"):
        iid = lf.stem
        locked, pid = is_instance_locked(iid)
        if locked:
            return True, pid
    return False, None


_PHASE_LABELS: dict[str, str] = {
    "queued": "queued",
    "dispatching": "dispatching",
    "baseline": "mandatory real-tick baseline",
    "ohlc_opti": "OHLC genetic optimization",
    "selection": "selection",
    "tick_validation": "tick validation",
    "wfa": "walk-forward analysis",
    "excel": "Excel export",
}


def acquire_lock(instance_id: str, pid: int | None = None) -> None:
    pid = pid if pid is not None else os.getpid()
    acquired, holder = _try_acquire_pid_lock(_lock_path(instance_id), pid)
    if not acquired:
        active = active_test_folder(instance_id)
        active_run = active.name if active else None
        active_phase = None
        if active:
            st = read_status(active)
            active_phase = (st or {}).get("phase")
        phase_label = _PHASE_LABELS.get(str(active_phase or ""), active_phase)
        parts = [
            f"MT5 instance {instance_id!r} is busy (pid={holder}).",
        ]
        if active_run and phase_label:
            parts.append(
                f"Active run {active_run} is in {phase_label} phase."
            )
        elif active_run:
            parts.append(f"Active run: {active_run}.")
        elif active_phase:
            parts.append(f"Phase: {active_phase}.")
        parts.append(
            "Wait for the current optimization to finish, stop the scheduler, "
            "or leave your run queued."
        )
        raise RuntimeError(" ".join(parts))


def release_lock(instance_id: str, pid: int | None = None) -> None:
    pid = pid if pid is not None else os.getpid()
    lock_file = _lock_path(instance_id)
    held = _read_lock_pid(lock_file)
    if held is None or held != pid:
        return
    try:
        lock_file.unlink()
    except OSError:
        pass


@contextmanager
def dispatch_lock(pid: int | None = None) -> Iterator[bool]:
    """Serialize queue dispatchers across API and scheduler processes."""
    pid = pid if pid is not None else os.getpid()
    lock_file = _dispatch_lock_path()
    acquired, _ = _try_acquire_pid_lock(lock_file, pid)
    if not acquired:
        yield False
        return
    try:
        yield True
    finally:
        held = _read_lock_pid(lock_file)
        if held == pid:
            try:
                lock_file.unlink()
            except OSError:
                pass


def request_cancel(folder: Path) -> None:
    (Path(folder) / "cancel.flag").touch()


def is_cancel_requested(folder: Path) -> bool:
    return (Path(folder) / "cancel.flag").exists()


def clear_cancel(folder: Path) -> None:
    flag = Path(folder) / "cancel.flag"
    try:
        flag.unlink()
    except FileNotFoundError:
        pass


class CancelRequested(Exception):
    pass


def check_cancel(folder: Path) -> None:
    if is_cancel_requested(folder):
        raise CancelRequested("user requested cancel")


def active_test_folder(instance_id: str | None = None) -> Path | None:
    if not TESTS_ROOT.is_dir():
        return None
    for entry in TESTS_ROOT.iterdir():
        if not entry.is_dir() or entry.name.startswith("."):
            continue
        st = read_status(entry)
        if not st or st.get("phase") in _TERMINAL_PHASES:
            continue
        if instance_id and st.get("mt5_instance_id") != instance_id:
            continue
        return entry
    return None


def list_instance_locks() -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    if not LOCKS_DIR.is_dir():
        return out
    for lf in LOCKS_DIR.glob("*.lock"):
        iid = lf.stem
        locked, pid = is_instance_locked(iid)
        out[iid] = {"locked": locked, "pid": pid, "active_run": None}
        if locked:
            folder = active_test_folder(iid)
            if folder:
                out[iid]["active_run"] = folder.name
    return out
