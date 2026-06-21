"""Scan the MT5 Tester log for a finished job's pass success/failure ratio.

MT5 writes a per-day log under `<instance>/Tester/Logs/YYYYMMDD.log` (UTF-16).
Every genetic pass produces one line; failures look like:

    Core 24	genetic pass (0, 419) tested with error "OnInit returned non-zero code 1" in 0:00:01.930

When the EA refuses to initialize for every parameter combination (e.g. the
symbol isn't in the EA's internal whitelist), MT5 still exits with code 0
and emits an optimization report — just one that contains only the header
row and zero usable passes. We want to catch this and surface a clear error
to the user instead of a silent done+0-trades row.

`scan_tester_log_for_run()` reads the Tester log(s) overlapping the job's
[started_at, finished_at] window, counts ok vs error passes within that
window, and returns a small dict the worker uses to decide.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)


# Lines come prefixed with "<2chars>\t<level>\tHH:MM:SS.mmm\tCore NN\t..."
# We only need the HH:MM:SS time and the message.
_LINE_RE = re.compile(
    r"^[A-Z]{2}\s+\d+\s+(\d{2}:\d{2}:\d{2}\.\d{3})\s+Core\s+\d+\s+(.+)$"
)
_PASS_OK_RE = re.compile(r"genetic pass \([^)]*\)(?!.*tested with error)")
_PASS_ERR_RE = re.compile(r'genetic pass \([^)]*\) tested with error "([^"]+)"')


def _logs_dir(instance_path: Path) -> Path:
    return Path(instance_path) / "Tester" / "Logs"


def _candidate_log_files(instance_path: Path,
                         started_at: datetime, finished_at: datetime) -> list[Path]:
    """Return Tester log files whose date overlaps [started_at, finished_at]."""
    d = _logs_dir(instance_path)
    if not d.is_dir():
        return []
    # MT5 names logs YYYYMMDD.log in the terminal's local timezone. We accept
    # any log with mtime in the same window; cheaper and avoids TZ math.
    candidates: list[Path] = []
    window_start = started_at - timedelta(minutes=5)
    window_end = finished_at + timedelta(minutes=5)
    for p in d.glob("*.log"):
        try:
            mtime = datetime.fromtimestamp(p.stat().st_mtime, tz=timezone.utc)
        except OSError:
            continue
        if window_start <= mtime <= window_end + timedelta(days=1):
            candidates.append(p)
    # Sort newest first so the most relevant file is scanned first.
    return sorted(candidates, key=lambda p: p.stat().st_mtime, reverse=True)


def _read_log(path: Path) -> str:
    """MT5 Tester logs are UTF-16; fall back to UTF-8 on weird files."""
    try:
        return path.read_text(encoding="utf-16", errors="replace")
    except (OSError, UnicodeError):
        try:
            return path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""


def _parse_line_time(line: str, ref_date: datetime) -> datetime | None:
    """Combine the log line's HH:MM:SS.mmm with ref_date to a datetime.

    The log doesn't carry a date on every line — we use the file's date
    (taken from its name when possible, otherwise ref_date) and just plug in
    the time. Good enough for window filtering.
    """
    m = _LINE_RE.match(line)
    if not m:
        return None
    hms = m.group(1)
    try:
        t = datetime.strptime(hms, "%H:%M:%S.%f").time()
    except ValueError:
        return None
    return datetime.combine(ref_date.date(), t, tzinfo=ref_date.tzinfo)


def _file_ref_date(path: Path) -> datetime:
    """Infer the log's calendar date from its filename (YYYYMMDD.log)."""
    stem = path.stem
    if len(stem) == 8 and stem.isdigit():
        try:
            return datetime.strptime(stem, "%Y%m%d").replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    return datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)


def tail_tester_log(
    instance_path: str | Path,
    lines: int = 100,
) -> str:
    """Return the last `lines` of the freshest MT5 Tester log file.

    Used by the dashboard to show the raw MT5 journal when a runtime error
    happens. Pure read; no parsing, no filtering.
    """
    d = _logs_dir(Path(instance_path))
    if not d.is_dir():
        return ""
    candidates = sorted(d.glob("*.log"),
                        key=lambda p: p.stat().st_mtime, reverse=True)
    if not candidates:
        return ""
    text = _read_log(candidates[0])
    return "\n".join(text.splitlines()[-lines:])


def scan_tester_log_for_run(
    instance_path: str | Path,
    started_at: datetime,
    finished_at: datetime,
) -> dict[str, Any]:
    """Count ok vs failed genetic passes for the most recent MT5 run.

    We trust file mtime to narrow the candidate logs to those touched during
    the job's window (a couple of minutes of slack on each side), then scan
    each file from the bottom up to the *previous* "Tester ... started"
    marker — that gives us the just-finished session in isolation, even when
    several runs are stacked in the same day file.

    Args:
        instance_path: path to the portable MT5 install.
        started_at:    when the MT5 subprocess started (timezone-aware).
        finished_at:   when it returned.

    Returns:
        {
          "ok_passes":      int,
          "error_passes":   int,
          "total_passes":   int,
          "error_ratio":    float in [0, 1] (0 if total == 0),
          "sample_error":   str | None  (first failure reason found),
          "logs_scanned":   [str, ...]  (absolute file paths actually read)
        }
    """
    instance = Path(instance_path)
    if started_at.tzinfo is None:
        started_at = started_at.replace(tzinfo=timezone.utc)
    if finished_at.tzinfo is None:
        finished_at = finished_at.replace(tzinfo=timezone.utc)

    ok = err = 0
    sample_error: str | None = None
    scanned: list[str] = []

    # Only scan the freshest file. Reading the previous day's log too is
    # rarely needed (a 1-hour opti doesn't cross midnight) and risks counting
    # passes from a previous test.
    candidates = _candidate_log_files(instance, started_at, finished_at)
    if not candidates:
        return {
            "ok_passes": 0, "error_passes": 0, "total_passes": 0,
            "error_ratio": 0.0, "sample_error": None, "logs_scanned": [],
        }

    path = candidates[0]
    scanned.append(str(path))
    text = _read_log(path)
    lines = text.splitlines()

    ref_date = _file_ref_date(path)
    window_start = started_at - timedelta(minutes=2)
    window_end = finished_at + timedelta(minutes=2)

    # Find the LAST "Tester ... started" marker — lines below belong to that session.
    start_idx: int | None = None
    for i in range(len(lines) - 1, -1, -1):
        if "automatical testing started" in lines[i] or "Tester\tstarted" in lines[i]:
            start_idx = i
            break

    def _line_in_window(line: str) -> bool:
        ts = _parse_line_time(line, ref_date)
        if ts is None:
            return start_idx is None
        return window_start <= ts <= window_end

    if start_idx is not None:
        relevant = lines[start_idx:]
    else:
        # No session marker: only count pass lines whose timestamp falls in the job window.
        relevant = [ln for ln in lines if _line_in_window(ln)]

    for line in relevant:
        if start_idx is None and not _line_in_window(line):
            continue
        err_m = _PASS_ERR_RE.search(line)
        if err_m:
            err += 1
            if sample_error is None:
                sample_error = err_m.group(1)
            continue
        if _PASS_OK_RE.search(line):
            ok += 1

    total = ok + err
    ratio = (err / total) if total else 0.0
    return {
        "ok_passes":    ok,
        "error_passes": err,
        "total_passes": total,
        "error_ratio":  ratio,
        "sample_error": sample_error,
        "logs_scanned": scanned,
    }
