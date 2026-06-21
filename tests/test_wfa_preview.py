"""Tests for WFA preview and ranking helpers."""

from __future__ import annotations

from autobacktests.pipeline.selection import (
    composite_score,
    pick_best_robust,
    rank_wfa_candidates,
)
from autobacktests.wfa_preview import build_wfa_preview


def test_build_wfa_preview_fits():
    preview = build_wfa_preview({
        "start_date": "2024-01-01",
        "end_date": "2025-01-01",
        "wfa_train_days": 30,
        "wfa_test_days": 30,
    })
    assert preview["fits"] is True
    assert preview["cycle_count"] >= 1
    assert preview["wfa_mode"] == "fixed_params"
    assert preview["windows"][0]["test_start"]


def test_build_wfa_preview_too_short():
    preview = build_wfa_preview({
        "start_date": "2024-01-01",
        "end_date": "2024-01-15",
        "wfa_train_days": 30,
        "wfa_test_days": 30,
    })
    assert preview["fits"] is False
    assert preview["error"]


def test_rank_wfa_candidates_penalizes_failed_wfa():
    wfa = [
        {
            "candidate_id": 1,
            "final_score_tick": 0.9,
            "final_score_ohlc": 0.9,
            "summary": {"final_wfa_score": 0.2, "passed_wfa": 0},
        },
        {
            "candidate_id": 2,
            "final_score_tick": 0.5,
            "final_score_ohlc": 0.5,
            "summary": {"final_wfa_score": 0.8, "passed_wfa": 1},
        },
    ]
    ranked = rank_wfa_candidates(wfa, {"composite_pick": {"wfa_score": 0.5, "tick_score": 0.3, "ohlc_score": 0.2}})
    assert ranked[0]["candidate_id"] == 2
    assert ranked[0]["status"] == "robust"


def test_pick_best_robust_only_validated():
    wfa = [
        {"candidate_id": 1, "summary": {"final_wfa_score": 0.9, "passed_wfa": 0}},
        {"candidate_id": 2, "summary": {"final_wfa_score": 0.6, "passed_wfa": 1}},
    ]
    robust = pick_best_robust(wfa)
    assert robust["candidate_id"] == 2


def test_composite_score_applies_penalty():
    c = {"summary": {"final_wfa_score": 0.8, "passed_wfa": 0}, "final_score_tick": 0.8, "final_score_ohlc": 0.8}
    s = composite_score(c)
    assert s < 0.8
