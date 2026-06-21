"""Analytics lab backend tests."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from autobacktests import folder as ab_folder
from autobacktests.analytics import (
    ANALYTICS_FILENAME,
    build_param_heatmap,
    build_run_analytics,
    export_section_csv,
    get_or_build_run_analytics,
    load_ohlc_passes_page,
    load_run_analytics,
    persist_run_analytics,
)
from autobacktests_api.main import app


def _minimal_config() -> dict:
    return {
        "ea": "1_ea_vwaprvoltrend",
        "symbol": "EURUSD",
        "timeframe": "M15",
        "start_date": "2024-01-01",
        "end_date": "2025-01-01",
        "top_pct": 10,
        "max_tick_candidates": 3,
        "max_wfa_candidates": 2,
        "param_overrides": [
            {
                "name": "A",
                "type": "int",
                "value": 10,
                "start": 5,
                "step": 1,
                "stop": 15,
                "optimize": True,
            },
            {
                "name": "B",
                "type": "int",
                "value": 20,
                "start": 10,
                "step": 5,
                "stop": 30,
                "optimize": True,
            },
        ],
    }


def _seed_minimal_run(folder: Path) -> None:
    passes = [
        {
            "params": {"A": 10, "B": 20},
            "metrics": {
                "net_profit": 200,
                "profit_factor": 1.6,
                "drawdown_pct": 5,
                "trades": 50,
            },
            "final_score": 0.8,
            "passed_filters": 1,
            "filter_reasons": [],
        },
        {
            "params": {"A": 11, "B": 25},
            "metrics": {
                "net_profit": 120,
                "profit_factor": 1.3,
                "drawdown_pct": 8,
                "trades": 40,
            },
            "final_score": 0.55,
            "passed_filters": 1,
            "filter_reasons": [],
        },
        {
            "params": {"A": 12, "B": 30},
            "metrics": {
                "net_profit": -50,
                "profit_factor": 0.9,
                "drawdown_pct": 12,
                "trades": 30,
            },
            "final_score": 0.2,
            "passed_filters": 0,
            "filter_reasons": ["profit_factor"],
        },
    ]
    (folder / "ohlc" / "passes.json").write_text(json.dumps(passes), encoding="utf-8")
    (folder / "ohlc" / "selection_summary.json").write_text(
        json.dumps(
            {
                "total_passes": 3,
                "passed_filters": 2,
                "failed_filters": 1,
                "selected_count": 2,
                "top_rejection_reasons": {"profit_factor": 1},
            }
        ),
        encoding="utf-8",
    )
    (folder / "candidate_rankings.json").write_text(
        json.dumps([{"candidate_id": 1, "composite_score": 0.75, "status": "ok"}]),
        encoding="utf-8",
    )


@pytest.fixture
def client(tmp_tests_root: Path, monkeypatch) -> TestClient:
    from autobacktests import folder as ab_folder_mod
    from autobacktests import status as ab_status

    monkeypatch.setattr(ab_folder_mod, "TESTS_ROOT", tmp_tests_root)
    monkeypatch.setattr(ab_status, "TESTS_ROOT", tmp_tests_root)
    monkeypatch.setattr(ab_status, "LOCKS_DIR", tmp_tests_root / ".locks")
    return TestClient(app)


def test_build_run_analytics_shapes_payload(tmp_tests_root: Path) -> None:
    folder = ab_folder.new_test_folder(_minimal_config())
    _seed_minimal_run(folder)

    payload = build_run_analytics(folder)

    assert payload["meta"]["run_id"] == folder.name
    assert payload["meta"]["symbol"] == "EURUSD"
    assert len(payload["ohlc_scatter"]) == 3
    assert payload["pipeline_funnel"]["ohlc"]["total_passes"] == 3
    assert payload["optimized_param_names"] == ["A", "B"]
    assert "summary" in payload
    assert "equity" in payload
    assert "guided_summary" in payload
    assert payload["guided_summary"]["criteria_checklist"]


def test_persist_and_load_run_analytics(tmp_tests_root: Path) -> None:
    folder = ab_folder.new_test_folder(_minimal_config())
    _seed_minimal_run(folder)

    path = persist_run_analytics(folder)
    assert path.name == ANALYTICS_FILENAME
    assert path.is_file()

    cached = load_run_analytics(folder)
    assert cached is not None
    assert cached["meta"]["run_id"] == folder.name

    built = get_or_build_run_analytics(folder)
    assert built["meta"]["run_id"] == folder.name


def test_load_ohlc_passes_page_filters(tmp_tests_root: Path) -> None:
    folder = ab_folder.new_test_folder(_minimal_config())
    _seed_minimal_run(folder)

    all_page = load_ohlc_passes_page(folder, limit=10)
    assert all_page["total"] == 3
    assert len(all_page["items"]) == 3

    passed = load_ohlc_passes_page(folder, passed_only=True)
    assert passed["total"] == 2

    scored = load_ohlc_passes_page(folder, min_score=0.6)
    assert scored["total"] == 1
    assert scored["items"][0]["final_score"] == 0.8


def test_build_param_heatmap_matrix(tmp_tests_root: Path) -> None:
    folder = ab_folder.new_test_folder(_minimal_config())
    _seed_minimal_run(folder)

    heat = build_param_heatmap(folder, "A", "B", metric="final_score")
    assert heat["param_x"] == "A"
    assert heat["param_y"] == "B"
    assert len(heat["x_values"]) >= 2
    assert len(heat["matrix"]) == len(heat["y_values"])


def test_export_section_csv_rankings(tmp_tests_root: Path) -> None:
    folder = ab_folder.new_test_folder(_minimal_config())
    _seed_minimal_run(folder)
    persist_run_analytics(folder)

    csv_text = export_section_csv(folder, "rankings")
    assert "candidate_id" in csv_text
    assert "composite_score" in csv_text


def test_api_get_run_analytics(client: TestClient, tmp_tests_root: Path) -> None:
    folder = ab_folder.new_test_folder(_minimal_config())
    _seed_minimal_run(folder)
    persist_run_analytics(folder)

    r = client.get(f"/api/tests/{folder.name}/analytics")
    assert r.status_code == 200
    body = r.json()
    assert body["meta"]["run_id"] == folder.name
    assert len(body["ohlc_scatter"]) == 3
    assert "guided_summary" in body
    assert body["guided_summary"]["verdict_plain_fr"]


def test_api_analytics_ohlc_passes(client: TestClient, tmp_tests_root: Path) -> None:
    folder = ab_folder.new_test_folder(_minimal_config())
    _seed_minimal_run(folder)

    r = client.get(f"/api/tests/{folder.name}/analytics/ohlc-passes?passed_only=true")
    assert r.status_code == 200
    assert r.json()["total"] == 2


def test_api_analytics_param_heatmap(client: TestClient, tmp_tests_root: Path) -> None:
    folder = ab_folder.new_test_folder(_minimal_config())
    _seed_minimal_run(folder)

    r = client.get(
        f"/api/tests/{folder.name}/analytics/param-heatmap",
        params={"param_x": "A", "param_y": "B"},
    )
    assert r.status_code == 200
    assert r.json()["matrix"]
