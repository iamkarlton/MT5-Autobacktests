"""Tests for src.scoring.{filters,scorer,ranking,robustness}."""

from __future__ import annotations

from pathlib import Path

import pytest

from db import database
from scoring.filters import apply_hard_filters
from scoring.ranking import (
    persist_candidates,
    rank_results,
    select_top_n,
    select_top_percent,
)
from scoring.robustness import (
    compute_local_score_variance,
    compute_parameter_stability,
    detect_peak_overfit,
)
from scoring.scorer import compute_score
from utils.exceptions import ScoringError


# --- Helpers ---------------------------------------------------------------


def _good_result(**overrides) -> dict:
    base = {
        "net_profit": 5000.0,
        "gross_profit": 9000.0,
        "gross_loss": -4000.0,
        "profit_factor": 2.25,
        "expected_payoff": 12.5,
        "drawdown_pct": 12.0,
        "recovery_factor": 4.0,
        "trades": 250,
        "winrate": 55.0,
        "sharpe": 1.5,
        "equity_smoothness": 0.8,
        "equity_regression_r2": 0.95,
        "returns_std": 0.01,
        "maximal_consecutive_losses": 5,
    }
    base.update(overrides)
    return base


# ==========================================================================
# filters.py
# ==========================================================================


def test_filters_passes_good_result() -> None:
    passed, reasons = apply_hard_filters(_good_result())
    assert passed is True
    assert reasons == []


def test_filters_rejects_too_few_trades() -> None:
    passed, reasons = apply_hard_filters(_good_result(trades=50))
    assert passed is False
    assert any("min_trades" in r for r in reasons)


def test_filters_rejects_excessive_drawdown() -> None:
    passed, reasons = apply_hard_filters(_good_result(drawdown_pct=45))
    assert passed is False
    assert any("max_drawdown_pct" in r for r in reasons)


def test_filters_rejects_low_profit_factor() -> None:
    passed, reasons = apply_hard_filters(_good_result(profit_factor=1.05))
    assert passed is False
    assert any("min_profit_factor" in r for r in reasons)


def test_filters_rejects_negative_net_profit() -> None:
    passed, reasons = apply_hard_filters(_good_result(net_profit=-100))
    assert passed is False
    assert any("min_net_profit" in r for r in reasons)


def test_filters_min_winrate_when_configured() -> None:
    cfg = {"min_winrate": 60}
    passed, reasons = apply_hard_filters(_good_result(winrate=55), cfg)
    assert passed is False
    assert any("min_winrate" in r for r in reasons)


def test_filters_max_consecutive_losses_when_configured() -> None:
    cfg = {"max_consecutive_losses": 4}
    passed, reasons = apply_hard_filters(
        _good_result(maximal_consecutive_losses=10), cfg
    )
    assert passed is False


def test_filters_min_expected_payoff_when_configured() -> None:
    cfg = {"min_expected_payoff": 20}
    passed, reasons = apply_hard_filters(_good_result(expected_payoff=5), cfg)
    assert passed is False


def test_filters_none_disables_individual_filter() -> None:
    cfg = {"min_trades": None, "min_profit_factor": None, "max_drawdown_pct": None,
           "min_net_profit": None}
    r = _good_result(trades=1, profit_factor=0.5, drawdown_pct=80, net_profit=-1000)
    passed, _ = apply_hard_filters(r, cfg)
    assert passed is True


def test_filters_reject_missing_core_metrics_default() -> None:
    r = _good_result()
    del r["net_profit"]
    passed, reasons = apply_hard_filters(r)
    assert passed is False
    assert any("net_profit" in r for r in reasons)


def test_filters_missing_metrics_allowed_when_disabled() -> None:
    cfg = {"reject_if_missing_core_metrics": False}
    r = _good_result()
    del r["net_profit"]
    passed, _ = apply_hard_filters(r, cfg)
    assert passed is True


def test_filters_supports_nested_filters_yaml_shape() -> None:
    cfg = {
        "trades": {"min_total": 100},
        "risk": {"max_drawdown_pct": 30},
        "returns": {"min_profit_factor": 1.2, "min_net_profit": 0},
    }
    passed, _ = apply_hard_filters(_good_result(), cfg)
    assert passed is True


def test_filters_rejects_non_mapping_input() -> None:
    passed, reasons = apply_hard_filters([1, 2, 3])  # type: ignore[arg-type]
    assert passed is False


def test_filters_uses_equity_drawdown_fallback() -> None:
    r = _good_result()
    del r["drawdown_pct"]
    r["equity_drawdown_pct"] = 12.0
    passed, _ = apply_hard_filters(r)
    assert passed is True


# ==========================================================================
# scorer.py
# ==========================================================================


def test_compute_score_good_result_returns_high_score() -> None:
    out = compute_score(_good_result())
    assert 0.4 <= out["final_score"] <= 1.0  # bounded
    for k in ("profitability_score", "risk_score", "stability_score", "quality_score"):
        assert k in out["component_scores"]
        assert 0.0 <= out["component_scores"][k] <= 1.0


def test_compute_score_bad_result_low_score() -> None:
    bad = _good_result(net_profit=-1000, profit_factor=0.5, drawdown_pct=60,
                       trades=5, winrate=20, recovery_factor=0,
                       equity_smoothness=0.0, equity_regression_r2=0.0,
                       returns_std=0.5)
    out = compute_score(bad)
    good = compute_score(_good_result())
    assert out["final_score"] < good["final_score"]


def test_compute_score_missing_metrics_penalized() -> None:
    full = _good_result()
    partial = _good_result()
    for k in ("net_profit", "profit_factor", "trades"):
        del partial[k]
    out_full = compute_score(full)
    out_partial = compute_score(partial)
    assert out_partial["missing_metrics"]  # non-empty
    assert out_partial["penalties"]["missing_metric_penalty"] > 0
    assert out_partial["final_score"] < out_full["final_score"]


def test_compute_score_drawdown_fallback_does_not_penalize() -> None:
    r = _good_result()
    del r["drawdown_pct"]
    r["equity_drawdown_pct"] = 12.0
    out = compute_score(r)
    assert "drawdown_pct" not in out["missing_metrics"]


def test_compute_score_weights_respected() -> None:
    # All weight on risk; drawdown_pct=0 -> risk_score 1.0 dominates.
    r = _good_result(drawdown_pct=0, recovery_factor=10,
                     net_profit=0, profit_factor=1.0, expected_payoff=0)
    cfg = {"weights": {"profitability": 0, "risk": 1.0, "stability": 0, "quality": 0}}
    out = compute_score(r, cfg)
    assert out["component_scores"]["risk_score"] >= 0.5


def test_compute_score_zero_weights_raises() -> None:
    cfg = {"weights": {"profitability": 0, "risk": 0, "stability": 0, "quality": 0}}
    with pytest.raises(ScoringError):
        compute_score(_good_result(), cfg)


def test_compute_score_rejects_non_mapping() -> None:
    with pytest.raises(ScoringError):
        compute_score(["x"])  # type: ignore[arg-type]


def test_compute_score_bounds_to_zero_one() -> None:
    out = compute_score(_good_result())
    assert 0.0 <= out["final_score"] <= 1.0


def test_compute_score_high_profit_factor_helps() -> None:
    low = compute_score(_good_result(profit_factor=1.1))
    high = compute_score(_good_result(profit_factor=5.0))
    assert high["component_scores"]["profitability_score"] > low["component_scores"]["profitability_score"]


# ==========================================================================
# ranking.py
# ==========================================================================


def _candidate(score, dd=10, trades=200, stab=0.8, passed=1, **extra) -> dict:
    return {
        "final_score": score,
        "drawdown_pct": dd,
        "trades": trades,
        "stability_score": stab,
        "passed_filters": passed,
        **extra,
    }


def test_rank_results_sorts_by_score_desc() -> None:
    rs = [_candidate(0.3), _candidate(0.7), _candidate(0.5)]
    ranked = rank_results(rs)
    assert [r["final_score"] for r in ranked] == [0.7, 0.5, 0.3]
    assert [r["rank"] for r in ranked] == [1, 2, 3]


def test_rank_results_ties_broken_by_drawdown() -> None:
    rs = [_candidate(0.5, dd=20), _candidate(0.5, dd=10), _candidate(0.5, dd=15)]
    ranked = rank_results(rs)
    assert [r["drawdown_pct"] for r in ranked] == [10, 15, 20]


def test_rank_results_ties_broken_by_trades_then_stability() -> None:
    rs = [
        _candidate(0.5, dd=10, trades=100, stab=0.5),
        _candidate(0.5, dd=10, trades=200, stab=0.5),
        _candidate(0.5, dd=10, trades=200, stab=0.9),
    ]
    ranked = rank_results(rs)
    # First by trades desc, then by stab desc.
    assert ranked[0]["stability_score"] == 0.9
    assert ranked[1]["trades"] == 200
    assert ranked[2]["trades"] == 100


def test_rank_results_does_not_mutate_input() -> None:
    rs = [_candidate(0.5), _candidate(0.7)]
    original = [dict(r) for r in rs]
    rank_results(rs)
    assert rs == original


def test_select_top_percent_drops_failed_filters() -> None:
    rs = [
        _candidate(0.9, passed=0),
        _candidate(0.8),
        _candidate(0.5),
    ]
    out = select_top_percent(rs, percent=50)
    assert all(r.get("passed_filters") != 0 for r in out)
    assert out[0]["final_score"] == 0.8


def test_select_top_percent_keeps_at_least_one_when_eligible() -> None:
    rs = [_candidate(0.5)]
    out = select_top_percent(rs, percent=1)  # would round to 0 without floor
    assert len(out) == 1


def test_select_top_percent_invalid_percent_raises() -> None:
    with pytest.raises(ScoringError):
        select_top_percent([_candidate(1)], percent=0)
    with pytest.raises(ScoringError):
        select_top_percent([_candidate(1)], percent=200)


def test_select_top_percent_empty_returns_empty() -> None:
    assert select_top_percent([], percent=10) == []


def test_select_top_n_basic() -> None:
    rs = [_candidate(0.3), _candidate(0.7), _candidate(0.5)]
    out = select_top_n(rs, 2)
    assert [r["final_score"] for r in out] == [0.7, 0.5]


def test_select_top_n_zero_or_negative_returns_empty() -> None:
    assert select_top_n([_candidate(1)], 0) == []
    assert select_top_n([_candidate(1)], -5) == []


def test_select_top_n_drops_failed_filters() -> None:
    rs = [_candidate(0.9, passed=0), _candidate(0.8)]
    assert select_top_n(rs, 2) == [
        {**_candidate(0.8), "rank": 1},
    ]


# ==========================================================================
# robustness.py
# ==========================================================================


def test_parameter_stability_high_for_consistent_scores() -> None:
    rs = [{"score": 0.7}, {"score": 0.72}, {"score": 0.69}, {"score": 0.71}]
    out = compute_parameter_stability(rs)
    assert out["n_neighbors"] == 4
    assert out["stability_score"] > 0.9
    assert out["variance"] >= 0


def test_parameter_stability_low_for_spread_scores() -> None:
    rs = [{"score": 0.1}, {"score": 0.9}, {"score": 0.5}]
    out = compute_parameter_stability(rs)
    assert out["stability_score"] < 0.5


def test_parameter_stability_handles_empty() -> None:
    out = compute_parameter_stability([])
    assert out == {
        "stability_score": 0.0,
        "variance": 0.0,
        "mean_score": 0.0,
        "n_neighbors": 0,
    }


def test_detect_peak_overfit_isolated_peak() -> None:
    surface = [{"score": 0.95}, {"score": 0.4}, {"score": 0.5}, {"score": 0.45}]
    out = detect_peak_overfit(surface)
    assert out["is_peak_overfit"] is True
    assert out["peak_isolation"] > 0.3


def test_detect_peak_overfit_flat_surface() -> None:
    surface = [{"score": 0.7}, {"score": 0.71}, {"score": 0.69}]
    out = detect_peak_overfit(surface)
    assert out["is_peak_overfit"] is False


def test_detect_peak_overfit_handles_small_inputs() -> None:
    assert detect_peak_overfit([]) == {
        "is_peak_overfit": False, "peak_isolation": 0.0, "n_samples": 0,
    }
    out = detect_peak_overfit([{"score": 0.5}])
    assert out["n_samples"] == 1
    assert out["is_peak_overfit"] is False


def test_compute_local_score_variance() -> None:
    assert compute_local_score_variance([]) == 0.0
    assert compute_local_score_variance([{"score": 1}]) == 0.0
    v = compute_local_score_variance([{"score": 1}, {"score": 0}])
    assert v == pytest.approx(0.25)  # population variance


# ==========================================================================
# persist_candidates (DB-touching)
# ==========================================================================


@pytest.fixture
def db(tmp_path: Path):
    db_path = tmp_path / "platform.db"
    database.set_database_path(db_path)
    database.close_connection()
    database.init_db()
    yield db_path
    database.close_connection()


def test_persist_candidates_inserts_rows(db: Path) -> None:
    from db.repositories import CandidateRepository, JobRepository

    # Need a source job for the FK.
    job_id = JobRepository.create_job({
        "type": "optimization", "strategy": "s", "symbol": "EURUSD",
        "timeframe": "H1", "group_id": "g-1",
    })
    candidates = [
        {"params": {"sl": 50}, "final_score": 0.9, "rank": 1,
         "strategy": "s", "symbol": "EURUSD", "timeframe": "H1"},
        {"params": {"sl": 60}, "final_score": 0.7, "rank": 2,
         "strategy": "s", "symbol": "EURUSD", "timeframe": "H1"},
    ]
    ids = persist_candidates("g-1", candidates, source_job_id=job_id)
    assert len(ids) == 2
    rows = CandidateRepository.get_by_group("g-1")
    assert {r["score"] for r in rows} == {0.9, 0.7}
    assert all(r["selected_for_wfa"] == 1 for r in rows)


def test_persist_candidates_requires_params(db: Path) -> None:
    from db.repositories import JobRepository
    job_id = JobRepository.create_job({
        "type": "optimization", "strategy": "s", "group_id": "g-1",
    })
    with pytest.raises(ScoringError, match="params"):
        persist_candidates("g-1", [{"final_score": 0.5}], source_job_id=job_id)
