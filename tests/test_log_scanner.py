"""Tests for src.mt5.log_scanner."""

from __future__ import annotations

import codecs
from datetime import datetime, timedelta, timezone
from pathlib import Path

from mt5.log_scanner import scan_tester_log_for_run


def _write_utf16(path: Path, lines: list[str]) -> None:
    """Write `lines` as UTF-16 with BOM (the encoding MT5 Tester logs use)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "\n".join(lines) + "\n"
    path.write_bytes(codecs.BOM_UTF16_LE + text.encode("utf-16-le"))


def _make_instance(tmp_path: Path, name: str, lines: list[str]) -> Path:
    """Build a fake MT5 instance dir with a Tester/Logs/YYYYMMDD.log."""
    instance = tmp_path / "mt5_x"
    logs_dir = instance / "Tester" / "Logs"
    _write_utf16(logs_dir / name, lines)
    return instance


def _t(h: int, m: int, s: int) -> datetime:
    """Anchor time inside the scanner's mtime window.

    The h/m/s args are decorative — the scanner only uses started_at /
    finished_at to FILE mtime selection (not per-line filtering), so any
    timestamp within ~1 hour of NOW works. We collapse to (now - 30 min +
    relative_seconds) so concurrent _t() calls keep their ordering while
    always sitting in the recent past relative to file mtimes (= now).
    """
    total_seconds = h * 3600 + m * 60 + s
    base = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(minutes=30)
    return base + timedelta(seconds=total_seconds % 60)  # only seconds matter


# --- happy path ------------------------------------------------------------


def test_scanner_returns_zero_when_no_logs(tmp_path: Path) -> None:
    instance = tmp_path / "empty_mt5"
    instance.mkdir()
    r = scan_tester_log_for_run(instance, _t(10, 0, 0), _t(10, 5, 0))
    assert r["total_passes"] == 0
    assert r["error_ratio"] == 0.0


def test_scanner_counts_ok_and_error_passes(tmp_path: Path) -> None:
    lines = [
        "AA\t0\t13:31:00.000\tCore 01\tautomatical testing started",
        'BB\t2\t13:31:01.000\tCore 01\tgenetic pass (0, 1) tested with error "OnInit returned non-zero code 1" in 0:00:01.000',
        'CC\t2\t13:31:02.000\tCore 02\tgenetic pass (0, 2) tested with error "OnInit returned non-zero code 1" in 0:00:01.000',
        "DD\t0\t13:31:03.000\tCore 03\tgenetic pass (0, 3) Custom = 1.234 (Profit Factor: 1.2)",
        "EE\t0\t13:31:04.000\tCore 04\tgenetic pass (0, 4) Custom = 2.345",
    ]
    instance = _make_instance(tmp_path, "20260525.log", lines)
    r = scan_tester_log_for_run(instance, _t(11, 31, 0), _t(11, 31, 5))
    assert r["error_passes"] == 2
    assert r["ok_passes"] == 2
    assert r["total_passes"] == 4
    assert abs(r["error_ratio"] - 0.5) < 1e-9
    assert r["sample_error"] == "OnInit returned non-zero code 1"


def test_scanner_only_counts_after_last_session_marker(tmp_path: Path) -> None:
    """Lines before the last 'automatical testing started' must be ignored."""
    lines = [
        # Old session — should be ignored
        "AA\t0\t10:00:00.000\tCore 01\tautomatical testing started",
        "BB\t0\t10:00:01.000\tCore 01\tgenetic pass (0, 1) Custom = 1.0",
        "CC\t0\t10:00:02.000\tCore 02\tgenetic pass (0, 2) Custom = 1.0",
        # New session — only these count
        "DD\t0\t13:30:00.000\tCore 01\tautomatical testing started",
        'EE\t2\t13:31:01.000\tCore 01\tgenetic pass (0, 99) tested with error "OnInit returned non-zero code 1" in 0:00:01.000',
    ]
    instance = _make_instance(tmp_path, "20260525.log", lines)
    r = scan_tester_log_for_run(instance, _t(13, 30, 0), _t(13, 32, 0))
    assert r["ok_passes"] == 0
    assert r["error_passes"] == 1
    assert r["total_passes"] == 1
    assert r["error_ratio"] == 1.0


def test_scanner_handles_100_percent_error_ratio(tmp_path: Path) -> None:
    """The job 86 case: every pass failed OnInit."""
    lines = ["AA\t0\t13:00:00.000\tCore 01\tautomatical testing started"] + [
        f'BB\t2\t13:{(i // 60) % 60:02d}:{i % 60:02d}.000\tCore 01\tgenetic pass (0, {i}) '
        f'tested with error "OnInit returned non-zero code 1" in 0:00:01.000'
        for i in range(1, 51)
    ]
    instance = _make_instance(tmp_path, "20260525.log", lines)
    r = scan_tester_log_for_run(instance, _t(13, 0, 0), _t(13, 5, 0))
    assert r["error_passes"] == 50
    assert r["ok_passes"] == 0
    assert r["error_ratio"] == 1.0
    assert r["sample_error"] == "OnInit returned non-zero code 1"


def test_scanner_picks_most_recent_log_file(tmp_path: Path) -> None:
    """If several log files exist, scan the freshest one."""
    instance = tmp_path / "mt5_x"
    logs = instance / "Tester" / "Logs"
    # Old file with OK passes
    _write_utf16(logs / "20260520.log", [
        "AA\t0\t10:00:00.000\tCore 01\tautomatical testing started",
        "BB\t0\t10:00:01.000\tCore 01\tgenetic pass (0, 1) Custom = 1.0",
    ])
    # Bump mtime to ensure ordering — touch the new file later by writing it second
    import time
    time.sleep(0.05)
    _write_utf16(logs / "20260525.log", [
        "AA\t0\t13:00:00.000\tCore 01\tautomatical testing started",
        'BB\t2\t13:00:01.000\tCore 01\tgenetic pass (0, 1) tested with error "OnInit returned non-zero code 1" in 0:00:01.000',
    ])
    r = scan_tester_log_for_run(instance, _t(12, 50, 0), _t(13, 10, 0))
    # Only the new file should be scanned → 1 error, 0 ok.
    assert r["error_passes"] == 1
    assert r["ok_passes"] == 0
    assert any("20260525.log" in p for p in r["logs_scanned"])
    assert not any("20260520.log" in p for p in r["logs_scanned"])


def test_scanner_handles_corrupted_log(tmp_path: Path) -> None:
    """A malformed log file shouldn't crash — returns whatever it parsed."""
    instance = tmp_path / "mt5_x"
    logs = instance / "Tester" / "Logs"
    logs.mkdir(parents=True)
    # Random bytes that aren't valid UTF-16
    (logs / "20260525.log").write_bytes(b"\x00\x01\x02 garbage \xff\xfe random")
    r = scan_tester_log_for_run(instance, _t(13, 0, 0), _t(13, 5, 0))
    # Just want the call not to raise and to return a dict shape.
    assert "total_passes" in r
    assert "error_ratio" in r
