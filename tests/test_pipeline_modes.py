"""Pipeline mode resolution and tick-real direct selection."""

from __future__ import annotations

from autobacktests.pipeline.modes import (
    PIPELINE_FAST_OHLC,
    PIPELINE_TICK_REAL_DIRECT,
    effective_screening_model,
    pipeline_metadata,
    resolve_pipeline_mode,
    should_skip_tick_validation,
)
from autobacktests.pipeline.selection import (
    screening_passes_to_wfa_candidates,
    select_top_for_wfa,
    select_top_for_wfa_from_screening,
)


def test_resolve_pipeline_mode_defaults_fast() -> None:
    assert resolve_pipeline_mode({}) == PIPELINE_FAST_OHLC
    assert not should_skip_tick_validation({})


def test_resolve_pipeline_mode_tick_real_direct() -> None:
    cfg = {"pipeline_mode": "tick_real_direct"}
    assert resolve_pipeline_mode(cfg) == PIPELINE_TICK_REAL_DIRECT
    assert should_skip_tick_validation(cfg)
    assert effective_screening_model(cfg) == "every_tick_real"


def test_resolve_pipeline_mode_from_screening_model() -> None:
    cfg = {"screening_model": "every_tick_real"}
    assert resolve_pipeline_mode(cfg) == PIPELINE_TICK_REAL_DIRECT


def test_pipeline_metadata() -> None:
    meta = pipeline_metadata({"pipeline_mode": "tick_real_direct"})
    assert meta["tick_validation_skipped"] is True
    assert meta["wfa_source"] == "screening_optimization"
    assert meta["screening_model"] == "every_tick_real"


def test_screening_passes_to_wfa_candidates() -> None:
    passes = [
        {"params": {"A": 1}, "final_score": 0.9, "rank_ohlc": 1, "passed_filters": 1},
        {"params": {"A": 2}, "final_score": 0.5, "rank_ohlc": 2, "passed_filters": 1},
    ]
    rows = screening_passes_to_wfa_candidates(passes)
    assert len(rows) == 2
    assert rows[0]["final_score_tick"] == 0.9
    assert rows[0].get("from_screening_optimization") is True


def test_select_top_for_wfa_from_screening() -> None:
    passes = [
        {"params": {"A": i}, "final_score": float(i) / 10, "passed_filters": 1}
        for i in range(1, 11)
    ]
    top = select_top_for_wfa_from_screening(passes, percent=50, max_n=3)
    assert len(top) <= 3
    wfa = select_top_for_wfa(top, percent=100, max_n=2)
    assert len(wfa) <= 2
    assert all(r.get("final_score_tick") is not None for r in wfa)
