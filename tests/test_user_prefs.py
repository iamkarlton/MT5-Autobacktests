"""User preferences API tests."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from autobacktests_api.main import app


@pytest.fixture
def client(tmp_path: Path, monkeypatch) -> TestClient:
    from autobacktests import user_prefs as up

    prefs = tmp_path / "user_prefs.json"
    monkeypatch.setattr(up, "PREFS_PATH", prefs)
    return TestClient(app)


def test_toggle_favorite(client: TestClient) -> None:
    r = client.post("/api/user-prefs/favorites/run_a")
    assert r.status_code == 200
    assert r.json()["favorite"] is True

    r2 = client.get("/api/user-prefs")
    assert "run_a" in r2.json()["favorites"]

    r3 = client.post("/api/user-prefs/favorites/run_a")
    assert r3.json()["favorite"] is False


def test_set_note(client: TestClient) -> None:
    r = client.patch("/api/user-prefs/notes/run_x", json={"note": "US500 démo"})
    assert r.status_code == 200
    assert r.json()["note"] == "US500 démo"


def test_get_prefs_includes_target_defaults(client: TestClient) -> None:
    r = client.get("/api/user-prefs")
    assert r.status_code == 200
    data = r.json()
    assert data["target_presets"] == []
    assert data["last_target_selection"] == {}


def test_create_and_delete_target_preset(client: TestClient) -> None:
    r = client.post(
        "/api/user-prefs/target-presets",
        json={
            "name": "FX H1",
            "ea": "example_strategy",
            "targets": [
                {"symbol": "EURUSD", "timeframe": "H1"},
                {"symbol": "GBPUSD", "timeframe": "H1"},
            ],
        },
    )
    assert r.status_code == 200
    preset = r.json()
    assert preset["name"] == "FX H1"
    assert len(preset["targets"]) == 2

    prefs = client.get("/api/user-prefs").json()
    assert len(prefs["target_presets"]) == 1

    r_del = client.delete(f"/api/user-prefs/target-presets/{preset['id']}")
    assert r_del.status_code == 200
    assert client.get("/api/user-prefs").json()["target_presets"] == []


def test_last_target_selection_per_ea(client: TestClient) -> None:
    body = {
        "selected_symbols": ["EURUSD", "US500"],
        "selected_timeframes": ["H1", "M5"],
        "excluded_keys": ["EURUSD|M5"],
        "custom_targets": [{"symbol": "US500", "timeframe": "M5"}],
    }
    r = client.put("/api/user-prefs/last-target-selection/ea_one", json=body)
    assert r.status_code == 200

    prefs = client.get("/api/user-prefs").json()
    saved = prefs["last_target_selection"]["ea_one"]
    assert saved["selected_symbols"] == ["EURUSD", "US500"]
    assert saved["selected_timeframes"] == ["H1", "M5"]
    assert "EURUSD|M5" in saved["excluded_keys"]
    assert saved["custom_targets"][0]["symbol"] == "US500"


def test_load_prefs_legacy_file_without_target_keys(tmp_path: Path, monkeypatch) -> None:
    from autobacktests import user_prefs as up

    prefs_path = tmp_path / "user_prefs.json"
    prefs_path.write_text(
        '{"favorites": ["run_a"], "notes": {"run_a": "note"}}',
        encoding="utf-8",
    )
    monkeypatch.setattr(up, "PREFS_PATH", prefs_path)
    data = up.load_prefs()
    assert data["favorites"] == ["run_a"]
    assert data["target_presets"] == []
    assert data["last_target_selection"] == {}
