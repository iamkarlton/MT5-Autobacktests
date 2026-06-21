"""Tests for mt5.preflight and OHLC report guards."""

from __future__ import annotations

from pathlib import Path

import pytest

from autobacktests.pipeline.ohlc import run_ohlc_phase
from mt5 import preflight
from mt5.launcher import MT5RunResult
from utils.exceptions import MT5ExecutionError


def _make_instance(tmp_path: Path, *, expert_name: str = "TestEA.ex5") -> Path:
    experts = tmp_path / "MQL5" / "Experts"
    experts.mkdir(parents=True)
    if expert_name:
        (experts / expert_name).write_bytes(b"compiled")
    return tmp_path


def test_resolve_expert_ex5_appends_extension(tmp_path: Path) -> None:
    inst = _make_instance(tmp_path, expert_name="MyBot.ex5")
    path = preflight.resolve_expert_ex5(inst, "MyBot")
    assert path.name == "MyBot.ex5"
    assert path.is_file()


def test_resolve_expert_ex5_missing_raises(tmp_path: Path) -> None:
    inst = _make_instance(tmp_path, expert_name="")
    with pytest.raises(MT5ExecutionError, match="Expert not found"):
        preflight.resolve_expert_ex5(inst, "MissingEA")


def test_require_optimization_report_missing_raises(tmp_path: Path) -> None:
    report = tmp_path / "report.html"
    with pytest.raises(MT5ExecutionError, match="no optimization report"):
        preflight.require_optimization_report(
            report,
            duration_seconds=0.8,
            log_path=tmp_path / "mt5.log",
        )


def test_require_optimization_report_fast_exit_hint(tmp_path: Path) -> None:
    report = tmp_path / "report.html"
    with pytest.raises(MT5ExecutionError, match="suspiciously fast"):
        preflight.require_optimization_report(report, duration_seconds=0.5)


def test_require_optimization_report_ok(tmp_path: Path) -> None:
    report = tmp_path / "report.html"
    report.write_text("<html></html>", encoding="utf-8")
    preflight.require_optimization_report(report)


def test_run_ohlc_phase_missing_ex5_skips_mt5(tmp_path: Path, monkeypatch) -> None:
    inst = _make_instance(tmp_path, expert_name="")
    folder = tmp_path / "run"
    folder.mkdir()
    called: list[int] = []

    def _fake_batch(*_a, **_k):
        called.append(1)
        return MT5RunResult(success=True, return_code=0, duration_seconds=1.0)

    monkeypatch.setattr("mt5.launcher.run_mt5_batch", _fake_batch)

    strategy_cfg = {
        "strategy": {"ea_name": "TestEA"},
        "tester": {"model": 1},
        "parameters": [
            {
                "name": "Lots",
                "type": "double",
                "default": 0.1,
                "optimize": False,
            },
        ],
    }
    config = {
        "symbol": "EURUSD",
        "timeframe": "M5",
        "start_date": "2024-01-01",
        "end_date": "2025-01-01",
        "ea": "test_ea",
        "screening_model": "1_min_ohlc",
    }

    with pytest.raises(MT5ExecutionError, match="Expert not found"):
        run_ohlc_phase(
            folder,
            config,
            strategy_cfg=strategy_cfg,
            instance_path=inst,
            timeout=60,
        )
    assert called == []


def test_run_ohlc_phase_missing_report_raises_execution_error(
    tmp_path: Path, monkeypatch
) -> None:
    inst = _make_instance(tmp_path)
    folder = tmp_path / "run"
    folder.mkdir()

    monkeypatch.setattr(
        "mt5.log_scanner.scan_tester_log_for_run",
        lambda *_a, **_k: {
            "total_passes": 0,
            "error_passes": 0,
            "error_ratio": 0.0,
        },
    )
    monkeypatch.setattr(
        "mt5.launcher.run_mt5_batch",
        lambda *_a, **_k: MT5RunResult(
            success=True,
            return_code=0,
            duration_seconds=0.8,
            started_at="2026-01-01T00:00:00+00:00",
            finished_at="2026-01-01T00:00:01+00:00",
        ),
    )

    strategy_cfg = {
        "strategy": {"ea_name": "TestEA"},
        "tester": {"model": 1},
        "parameters": [
            {
                "name": "Lots",
                "type": "double",
                "default": 0.1,
                "optimize": False,
            },
        ],
    }
    config = {
        "symbol": "EURUSD",
        "timeframe": "M5",
        "start_date": "2024-01-01",
        "end_date": "2025-01-01",
        "ea": "test_ea",
        "screening_model": "1_min_ohlc",
    }

    with pytest.raises(MT5ExecutionError, match="no optimization report"):
        run_ohlc_phase(
            folder,
            config,
            strategy_cfg=strategy_cfg,
            instance_path=inst,
            timeout=60,
        )

    assert not (folder / "ohlc" / "report.html").exists()
