"""Tests for src.wfa.{window_generator, wfa_aggregator} (file pipeline)."""

from __future__ import annotations

from datetime import date

import pytest

from wfa.wfa_aggregator import (
    compute_wfa_score,
    compute_wfa_summary,
    pass_wfa_validation,
)
from wfa.window_generator import (
    generate_wfa_windows,
    validate_wfa_config,
)
from utils.exceptions import WFAError


def test_windows_with_days() -> None:
    w = generate_wfa_windows("2020-01-01", "2021-01-01",
                             train_days=60, test_days=30, step_days=30)
    assert len(w) >= 2
    assert w[0]["cycle"] == 1
    assert w[0]["train_start"] == "2020-01-01"
    assert w[0]["train_end"] == "2020-03-01"
    assert w[0]["test_start"] == "2020-03-01"
    assert w[0]["test_end"] == "2020-03-31"


def test_windows_with_years_months() -> None:
    w = generate_wfa_windows("2018-01-01", "2024-12-31",
                             train_years=1, test_years=0.5, step_months=6)
    assert len(w) >= 4
    cycles = [x["cycle"] for x in w]
    assert cycles == list(range(1, len(cycles) + 1))


def test_windows_days_take_precedence_over_years() -> None:
    w1 = generate_wfa_windows("2020-01-01", "2022-01-01",
                              train_days=60, test_days=30, step_days=30,
                              train_years=5)
    assert w1[0]["train_end"] == "2020-03-01"


def test_windows_max_cycles_cap() -> None:
    w = generate_wfa_windows("2018-01-01", "2024-12-31",
                             train_days=180, test_days=60, step_days=60,
                             max_cycles=5)
    assert len(w) == 5


def test_windows_min_cycles_enforced() -> None:
    with pytest.raises(WFAError, match="only"):
        generate_wfa_windows("2020-01-01", "2020-06-01",
                             train_days=200, test_days=100, step_days=50,
                             min_cycles=3)


def test_windows_end_before_start_raises() -> None:
    with pytest.raises(WFAError, match="must be after"):
        generate_wfa_windows("2021-01-01", "2020-01-01",
                             train_days=30, test_days=30, step_days=30)


def test_validate_config_days_ok() -> None:
    validate_wfa_config({"window": {"in_sample_days": 180,
                                    "out_of_sample_days": 60,
                                    "step_days": 60}})


def _cycle(i, oos_profit=100, oos_dd=5, oos_pf=1.3, oos_trades=20, is_profit=120,
           is_oos_ratio=1.2) -> dict:
    return {
        "cycle": i,
        "oos_net_profit": oos_profit,
        "oos_drawdown_pct": oos_dd,
        "oos_profit_factor": oos_pf,
        "oos_trades": oos_trades,
        "is_net_profit": is_profit,
        "is_oos_ratio": is_oos_ratio,
    }


def test_summary_basic() -> None:
    cycles = [_cycle(1, oos_profit=100), _cycle(2, oos_profit=-50),
              _cycle(3, oos_profit=200), _cycle(4, oos_profit=80)]
    s = compute_wfa_summary(cycles)
    assert s["total_cycles"] == 4
    assert s["profitable_cycles"] == 3
    assert s["win_cycle_ratio"] == pytest.approx(0.75)


def test_pass_wfa_validation_happy() -> None:
    cycles = [_cycle(i, oos_profit=100, oos_dd=5) for i in range(1, 6)]
    s = compute_wfa_summary(cycles)
    ok, reasons = pass_wfa_validation(s)
    assert ok is True, reasons


def test_compute_wfa_score_bounded() -> None:
    s = compute_wfa_summary([_cycle(i) for i in range(1, 6)])
    score = compute_wfa_score(s)
    assert 0.0 <= score <= 1.0
