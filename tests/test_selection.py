"""Selection logic edge-case tests."""

from __future__ import annotations

from autobacktests.pipeline.selection import pick_best_overall, select_top_for_tick, select_top_for_wfa


def _pass(score, pf=1, passed=1):
    return {
        "params": {"x": score},
        "final_score": score,
        "passed_filters": passed,
        "metrics": {"profit_factor": pf, "drawdown_pct": 10, "trades": 50},
    }


def test_select_top_for_tick_fallback_when_all_filtered():
    passes = [_pass(0.9, passed=0), _pass(0.8, passed=0)]
    out = select_top_for_tick(passes, percent=10, max_n=2, fallback_if_empty=True)
    assert len(out) >= 1
    assert out[0]["final_score"] == 0.9
    assert out[0].get("selected_via_fallback") is True


def test_select_top_for_tick_no_fallback():
    passes = [_pass(0.9, passed=0)]
    out = select_top_for_tick(passes, percent=10, max_n=2, fallback_if_empty=False)
    assert out == []


def test_select_top_for_wfa_excludes_failed_tick():
    tick = [
        {"candidate_id": 1, "final_score_tick": 0.8, "tick_metrics": {"drawdown_pct": 5, "trades": 20}},
        {"candidate_id": 2, "final_score_tick": None, "tick_metrics": {}},
    ]
    out = select_top_for_wfa(tick, n=2, apply_tick_filters=False)
    assert len(out) == 1
    assert out[0]["candidate_id"] == 1


def test_select_top_for_wfa_tiebreaker_drawdown():
    tick = [
        {"candidate_id": 1, "final_score_tick": 0.5, "tick_metrics": {"drawdown_pct": 20, "trades": 10}},
        {"candidate_id": 2, "final_score_tick": 0.5, "tick_metrics": {"drawdown_pct": 5, "trades": 10}},
    ]
    out = select_top_for_wfa(tick, n=2, apply_tick_filters=False)
    assert out[0]["candidate_id"] == 2


def test_pick_best_overall_composite():
    wfa = [
        {"candidate_id": 1, "final_score_tick": 0.2, "final_score_ohlc": 0.2,
         "summary": {"final_wfa_score": 0.9}},
        {"candidate_id": 2, "final_score_tick": 0.9, "final_score_ohlc": 0.9,
         "summary": {"final_wfa_score": 0.2}},
    ]
    best = pick_best_overall(wfa, {"composite_pick": {"wfa_score": 1.0, "tick_score": 0, "ohlc_score": 0}})
    assert best["candidate_id"] == 1


def test_pick_best_overall_empty():
    assert pick_best_overall([]) is None


def test_select_top_for_wfa_thirty_percent():
    tick = [
        {"candidate_id": i, "final_score_tick": 1.0 - i * 0.1,
         "tick_metrics": {"drawdown_pct": 5, "trades": 10}}
        for i in range(10)
    ]
    out = select_top_for_wfa(tick, percent=30, max_n=10, apply_tick_filters=False)
    assert len(out) == 3


def test_select_top_for_wfa_percent_respects_max_n():
    tick = [
        {"candidate_id": i, "final_score_tick": 0.5,
         "tick_metrics": {"drawdown_pct": 5, "trades": 10}}
        for i in range(20)
    ]
    out = select_top_for_wfa(tick, percent=30, max_n=2, apply_tick_filters=False)
    assert len(out) == 2
