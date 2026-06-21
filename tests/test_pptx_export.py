"""Tests for PPTX export."""

from __future__ import annotations

from pathlib import Path

from autobacktests.pptx_export import build_pptx


def test_build_pptx_minimal(tmp_path: Path):
    data = {
        "config": {
            "run_id": "test_run",
            "ea": "MyEA",
            "symbol": "EURUSD",
            "timeframe": "H1",
            "start_date": "2024-01-01",
            "end_date": "2025-01-01",
            "top_pct": 1,
            "wfa_pct": 30,
        },
        "best_wfa": {
            "candidate_id": 1,
            "params": {"Lots": 0.1},
            "summary": {"final_wfa_score": 0.5, "passed_wfa": 0, "win_cycle_ratio": 0.4},
            "summary_reasons": ["total_oos_profit <= 0"],
        },
        "best_robust_wfa": None,
        "candidate_rankings": [
            {"candidate_id": 1, "research_rank": 1, "status": "fragile", "composite_score": 0.4},
        ],
    }
    out = tmp_path / "results.pptx"
    path = build_pptx(data, out)
    assert path.is_file()
    assert path.stat().st_size > 1000
