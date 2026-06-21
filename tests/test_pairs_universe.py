"""Global pairs universe API tests."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from autobacktests_api.main import app


@pytest.fixture
def client(tmp_path: Path, monkeypatch) -> TestClient:
    from autobacktests import pairs_universe as pu

    cfg = tmp_path / "config"
    cfg.mkdir()
    path = cfg / "pairs_universe.yaml"
    monkeypatch.setattr(pu, "PAIRS_UNIVERSE_PATH", path)
    monkeypatch.setattr(pu, "CONFIG_DIR", cfg)
    return TestClient(app)


def test_get_pairs_universe_defaults(client: TestClient) -> None:
    r = client.get("/api/pairs-universe")
    assert r.status_code == 200
    data = r.json()
    assert "EURUSD" in data["symbols"]
    assert "H1" in data["timeframes"]
    assert data["date_range"]["start"]
    assert "symbols:" in data["yaml"]


def test_put_pairs_universe_yaml(client: TestClient) -> None:
    yaml_text = (
        "symbols:\n  - US500\n  - EURUSD\n"
        "timeframes:\n  - M5\n"
        'date_range:\n  start: "2023-01-01"\n  end: "2024-01-01"\n'
    )
    r = client.put("/api/pairs-universe/yaml", json={"yaml": yaml_text})
    assert r.status_code == 200
    data = r.json()
    assert data["symbols"] == ["US500", "EURUSD"]
    assert data["timeframes"] == ["M5"]
    assert data["date_range"]["start"] == "2023-01-01"

    r2 = client.get("/api/pairs-universe")
    assert r2.json()["symbols"] == ["US500", "EURUSD"]


def test_put_pairs_universe_invalid_yaml(client: TestClient) -> None:
    r = client.put("/api/pairs-universe/yaml", json={"yaml": "symbols: [\n"})
    assert r.status_code == 400


def test_put_pairs_universe_data(client: TestClient) -> None:
    r = client.put(
        "/api/pairs-universe",
        json={
            "symbols": ["GBPUSD", "EURUSD"],
            "timeframes": ["H1", "H4"],
            "date_range": {"start": "2022-06-01", "end": "2023-06-01"},
        },
    )
    assert r.status_code == 200
    data = r.json()
    assert data["symbols"] == ["GBPUSD", "EURUSD"]
    assert data["timeframes"] == ["H1", "H4"]
