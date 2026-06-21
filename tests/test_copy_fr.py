"""Tests for pedagogical copy module."""

from __future__ import annotations

from autobacktests.copy_fr import (
    build_guided_summary,
    build_wfa_criteria_checklist,
    humanize_filter_reason,
    verdict_plain_fr,
)


def test_verdict_plain_fr() -> None:
    assert verdict_plain_fr("PASS") == "Validé pour démo"
    assert verdict_plain_fr("FAIL") == "Non retenu"


def test_humanize_filter_reason_profit_factor() -> None:
    msg = humanize_filter_reason("min_profit_factor: 0.89 < 1.05")
    assert "profit factor" in msg.lower()
    assert "0.89" in msg


def test_build_wfa_criteria_checklist_ok_flags() -> None:
    summary = {
        "win_cycle_ratio": 0.7,
        "total_oos_profit": 500.0,
        "max_oos_drawdown_pct": 10.0,
        "avg_is_oos_ratio": 1.2,
        "total_oos_trades": 40,
    }
    items = build_wfa_criteria_checklist(summary, {})
    by_id = {i["id"]: i for i in items}
    assert by_id["win_cycle_ratio"]["ok"] is True
    assert by_id["total_oos_profit"]["ok"] is True


def test_build_guided_summary_shape() -> None:
    out = build_guided_summary(
        verdict="PASS",
        action_fr="Tester en démo.",
        best_summary={"win_cycle_ratio": 0.6, "total_oos_profit": 100, "max_oos_drawdown_pct": 5},
        wfa_cfg={},
        selection_summary={"total_passes": 100, "passed_filters": 20, "selected_count": 5},
        tick_candidates=[{"eligible_for_wfa": True}],
        wfa_dicts=[{"summary": {"passed_wfa": 1}}],
        best_robust_id=1,
        best_research_id=2,
        reasons=[],
    )
    assert out["verdict_plain_fr"] == "Validé pour démo"
    assert len(out["criteria_checklist"]) >= 3
    assert len(out["pipeline_stages"]) == 5
