"""Tests for src.mt5.path_manager."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from mt5 import path_manager
from mt5.path_manager import (
    build_run_dir,
    ensure_run_dir,
    get_equity_curve_path,
    get_ini_path,
    get_project_root,
    get_report_path,
    get_set_path,
    get_worker_log_path,
)


# --- Fixtures ---------------------------------------------------------------


@pytest.fixture
def fake_root(monkeypatch, tmp_path: Path) -> Path:
    """Pin get_project_root() to tmp_path so we don't pollute runs/ in the repo."""
    monkeypatch.setattr(path_manager, "get_project_root", lambda: tmp_path)
    return tmp_path


def _job(**overrides) -> dict:
    base = {
        "id": 123,
        "type": "optimization",
        "strategy": "strat_ma",
        "symbol": "EURUSD",
        "timeframe": "H1",
        "payload": None,
    }
    base.update(overrides)
    return base


# --- get_project_root -------------------------------------------------------


def test_get_project_root_finds_config_dir() -> None:
    root = get_project_root()
    assert root.is_dir()
    assert (root / "config").is_dir()
    assert (root / "src").is_dir()


def test_get_project_root_is_idempotent() -> None:
    assert get_project_root() == get_project_root()


# --- build_run_dir ----------------------------------------------------------


def test_build_run_dir_optimization_layout(fake_root: Path) -> None:
    p = build_run_dir(_job(id=123))
    expected = (
        fake_root / "runs" / "optimization" / "strat_ma"
        / "EURUSD_H1" / "job_000123"
    )
    assert p == expected


def test_build_run_dir_wfa_with_cycle(fake_root: Path) -> None:
    p = build_run_dir(_job(id=456, type="wfa", payload={"cycle": 3}))
    expected = (
        fake_root / "runs" / "wfa" / "strat_ma"
        / "EURUSD_H1" / "job_000456_cycle_03"
    )
    assert p == expected


def test_build_run_dir_wfa_without_cycle(fake_root: Path) -> None:
    p = build_run_dir(_job(id=456, type="wfa", payload=None))
    assert p.name == "job_000456"


def test_build_run_dir_does_not_create(fake_root: Path) -> None:
    p = build_run_dir(_job())
    assert not p.exists()


def test_build_run_dir_missing_symbol_uses_placeholder(fake_root: Path) -> None:
    p = build_run_dir(_job(symbol=None, timeframe=None))
    assert p.parent.name == "any_any"


def test_build_run_dir_requires_id_type_strategy() -> None:
    with pytest.raises(KeyError):
        build_run_dir({"id": 1, "type": "optimization"})  # missing strategy
    with pytest.raises(KeyError):
        build_run_dir({"id": 1, "strategy": "s"})  # missing type


def test_build_run_dir_rejects_bad_id_type(fake_root: Path) -> None:
    with pytest.raises(ValueError):
        build_run_dir(_job(id="not-an-int"))


def test_build_run_dir_rejects_bad_cycle(fake_root: Path) -> None:
    with pytest.raises(ValueError):
        build_run_dir(_job(type="wfa", payload={"cycle": "abc"}))


def test_build_run_dir_sanitizes_windows_unsafe_chars(fake_root: Path) -> None:
    p = build_run_dir(
        _job(strategy='bad:name/here', symbol='EUR<USD', timeframe='H1?')
    )
    assert ":" not in str(p.relative_to(fake_root))
    assert "/" not in str(p.relative_to(fake_root)).replace("\\", "/").split("/")[-1]
    assert "<" not in str(p)
    assert "?" not in str(p)


def test_build_run_dir_strips_trailing_dot_and_space(fake_root: Path) -> None:
    p = build_run_dir(_job(strategy="strat. "))
    # Strategy folder should not end with a dot/space (Windows refuses those).
    strat_segment = p.parts[-3]
    assert not strat_segment.endswith(".")
    assert not strat_segment.endswith(" ")


# --- ensure_run_dir ---------------------------------------------------------


def test_ensure_run_dir_creates_all_subfolders(fake_root: Path) -> None:
    job = _job()
    run_dir = ensure_run_dir(job)
    assert run_dir == build_run_dir(job)
    for sub in ("input", "output", "logs", "temp"):
        assert (run_dir / sub).is_dir(), f"missing subfolder: {sub}"


def test_ensure_run_dir_is_idempotent(fake_root: Path) -> None:
    job = _job()
    a = ensure_run_dir(job)
    b = ensure_run_dir(job)
    assert a == b
    assert a.is_dir()


# --- Filenames --------------------------------------------------------------


def test_get_ini_path(fake_root: Path) -> None:
    job = _job(id=42)
    assert get_ini_path(job) == build_run_dir(job) / "input" / "config_job_42.ini"


def test_get_set_path(fake_root: Path) -> None:
    job = _job(id=42)
    assert get_set_path(job) == build_run_dir(job) / "input" / "params_job_42.set"


def test_get_report_path(fake_root: Path) -> None:
    job = _job(id=42)
    p = get_report_path(job)
    assert p == (
        build_run_dir(job) / "output" / "report_42_strat_ma_EURUSD_H1.html"
    )


def test_get_report_path_uses_placeholders(fake_root: Path) -> None:
    job = _job(id=42, symbol=None, timeframe=None)
    assert get_report_path(job).name == "report_42_strat_ma_any_any.html"


def test_get_worker_log_path(fake_root: Path) -> None:
    job = _job(id=42)
    assert get_worker_log_path(job) == (
        build_run_dir(job) / "logs" / "worker_job_42.log"
    )


def test_get_equity_curve_path(fake_root: Path) -> None:
    job = _job(id=42)
    assert get_equity_curve_path(job) == (
        build_run_dir(job) / "output" / "equity_curve_job_42.csv"
    )


# --- Architectural constraint ----------------------------------------------


def test_module_does_not_import_database() -> None:
    """The path manager must not depend on the DB layer."""
    src = Path(path_manager.__file__).read_text(encoding="utf-8")
    assert "src.db" not in src
    assert "from ..db" not in src
    assert "import sqlite3" not in src
