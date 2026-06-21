"""Research data bundle tests."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from autobacktests import folder as ab_folder
from autobacktests.research_store import (
    build_research_bundle,
    load_candidates,
    load_manifest,
    load_params,
    read_jsonl,
)
from autobacktests_api.main import app


def _minimal_config() -> dict:
    return {
        "run_id": "test_run",
        "ea": "demo_ea",
        "symbol": "EURUSD",
        "timeframe": "M15",
        "start_date": "2024-01-01",
        "end_date": "2025-01-01",
        "top_pct": 10,
        "max_tick_candidates": 3,
        "max_wfa_candidates": 2,
        "param_overrides": [
            {"name": "A", "type": "int", "value": 10, "optimize": True},
        ],
    }


def _seed_run(folder: Path) -> None:
    (folder / "status.json").write_text(
        json.dumps({"phase": "done", "progress_pct": 100}),
        encoding="utf-8",
    )
    (folder / "ohlc" / "passes.json").write_text(
        json.dumps([
            {
                "params": {"A": 10},
                "metrics": {"net_profit": 100},
                "final_score": 0.7,
                "passed_filters": 1,
            }
        ]),
        encoding="utf-8",
    )
    (folder / "ohlc" / "selection_summary.json").write_text(
        json.dumps({"total_passes": 1, "passed_filters": 1, "selected_count": 1}),
        encoding="utf-8",
    )
    (folder / "candidate_rankings.json").write_text(
        json.dumps([{"candidate_id": 1, "composite_score": 0.7, "params": {"A": 10}}]),
        encoding="utf-8",
    )
    (folder / "wfa_results.json").write_text(
        json.dumps({
            "candidates": [{
                "candidate_id": 1,
                "params": {"A": 10},
                "summary": {"passed_wfa": 1, "final_wfa_score": 0.8},
                "cycles": [{
                    "cycle_index": 0,
                    "oos_profit": 50,
                    "passed": True,
                }],
            }],
        }),
        encoding="utf-8",
    )


def test_build_research_bundle(tmp_tests_root: Path, monkeypatch) -> None:
    monkeypatch.setattr(ab_folder, "TESTS_ROOT", tmp_tests_root)
    folder = ab_folder.new_test_folder(_minimal_config())
    _seed_run(folder)

    manifest_path = build_research_bundle(folder)
    assert manifest_path.is_file()
    manifest = load_manifest(folder)
    assert manifest is not None
    assert manifest["version"] == 1
    assert manifest["files"]["ohlc_passes.jsonl"]["records"] == 1

    candidates = load_candidates(folder)
    assert len(candidates) >= 1
    params = load_params(folder, candidate_id=1)
    assert any(p["param_name"] == "A" for p in params)

    data_dir = folder / "data"
    ohlc = read_jsonl(data_dir / "ohlc_passes.jsonl")
    assert ohlc[0]["final_score"] == 0.7


@pytest.fixture
def client(tmp_tests_root: Path, monkeypatch) -> TestClient:
    from autobacktests import status as ab_status

    monkeypatch.setattr(ab_folder, "TESTS_ROOT", tmp_tests_root)
    monkeypatch.setattr(ab_status, "TESTS_ROOT", tmp_tests_root)
    monkeypatch.setattr(ab_status, "LOCKS_DIR", tmp_tests_root / ".locks")
    return TestClient(app)


def test_api_data_manifest(client: TestClient, tmp_tests_root: Path) -> None:
    folder = ab_folder.new_test_folder(_minimal_config())
    _seed_run(folder)
    build_research_bundle(folder)

    r = client.get(f"/api/tests/{folder.name}/data/manifest")
    assert r.status_code == 200
    assert r.json()["run_id"] == folder.name


def test_api_data_export_zip(client: TestClient, tmp_tests_root: Path) -> None:
    folder = ab_folder.new_test_folder(_minimal_config())
    _seed_run(folder)
    build_research_bundle(folder)

    r = client.get(f"/api/tests/{folder.name}/data/export.zip")
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/zip"
    assert len(r.content) > 100
