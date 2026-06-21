"""Tests for OHLC selection summary and failure messages."""

from __future__ import annotations

from autobacktests.pipeline.selection import select_top_for_tick
from autobacktests.pipeline.selection_summary import (
    format_selection_failure_message,
    summarize_ohlc_passes,
)


def _pass(score, passed=1, reasons=None):
    return {
        "params": {"x": score},
        "final_score": score,
        "passed_filters": passed,
        "filter_reasons": reasons or [],
        "metrics": {"profit_factor": 1.2, "trades": 30},
    }


def test_summarize_ohlc_passes_counts():
    passes = [
        _pass(0.9, passed=1),
        _pass(0.5, passed=0, reasons=["min_trades: 10 < 50"]),
        _pass(0.4, passed=0, reasons=["min_trades: 8 < 50", "min_profit_factor: 1.0 < 1.1"]),
    ]
    s = summarize_ohlc_passes(passes)
    assert s["total_passes"] == 3
    assert s["passed_filters"] == 1
    assert s["failed_filters"] == 2
    assert "min_trades" in s["top_rejection_reasons"]


def test_format_selection_failure_empty_passes():
    msg = format_selection_failure_message(
        {"total_passes": 0, "passed_filters": 0, "top_rejection_reasons": {}},
        fallback_if_empty=True,
        selected_count=0,
    )
    assert "no usable passes" in msg


def test_format_selection_failure_all_filtered():
    msg = format_selection_failure_message(
        {
            "total_passes": 47,
            "passed_filters": 0,
            "top_rejection_reasons": {"min_trades": 47},
        },
        fallback_if_empty=True,
        selected_count=0,
    )
    assert "47 passes scored" in msg
    assert "0 passed filters" in msg
    assert "min_trades" in msg


def test_select_top_for_tick_fallback_keeps_at_least_one():
    passes = [_pass(0.9, passed=0), _pass(0.8, passed=0)]
    out = select_top_for_tick(passes, percent=10, max_n=5, fallback_if_empty=True)
    assert len(out) >= 1
    assert out[0].get("selected_via_fallback") is True


def test_select_top_for_tick_empty_list_stays_empty():
    assert select_top_for_tick([], percent=10, max_n=5, fallback_if_empty=True) == []
