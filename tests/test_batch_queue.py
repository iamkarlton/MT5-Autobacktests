"""Batch series queue dispatch tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from autobacktests import folder as ab_folder
from autobacktests import queue as ab_queue
from autobacktests import status as ab_status


@pytest.fixture
def batch_queue_env(tmp_tests_root: Path, monkeypatch):
    monkeypatch.setattr(ab_queue, "enabled_instances", lambda: [{"id": "mt5_01", "enabled": True}])
    return tmp_tests_root


def _shared_cfg() -> dict:
    return {
        "ea": "example_strategy",
        "start_date": "2024-01-01",
        "end_date": "2025-01-01",
        "top_pct": 1,
        "max_tick_candidates": 3,
        "max_wfa_candidates": 2,
    }


def _queued_item(folder: Path, batch_id: str, batch_index: int, batch_total: int) -> dict:
    cfg = ab_folder.read_config(folder)
    return {
        "run_id": folder.name,
        "folder": folder,
        "created_at": cfg.get("created_at"),
        "config": cfg,
        "status": ab_status.read_status(folder),
    }


def test_create_batch_folders_metadata(batch_queue_env: Path) -> None:
    batch_id, folders = ab_folder.create_batch_folders(
        _shared_cfg(),
        [
            {"symbol": "EURUSD", "timeframe": "H1"},
            {"symbol": "US500", "timeframe": "M5"},
            {"symbol": "EURUSD", "timeframe": "H1"},
        ],
        batch_label="sweep",
    )
    assert len(folders) == 2
    manifest = ab_folder.load_batch_manifest(batch_id)
    assert manifest is not None
    assert manifest["batch_label"] == "sweep"
    assert manifest["batch_total"] == 2
    assert len(manifest["run_ids"]) == 2

    for i, folder in enumerate(folders):
        cfg = ab_folder.read_config(folder)
        assert cfg["batch_id"] == batch_id
        assert cfg["batch_index"] == i
        assert cfg["batch_total"] == 2
        assert cfg["batch_label"] == "sweep"


def test_select_next_dispatchable_run_batch_strict(batch_queue_env: Path) -> None:
    batch_id, folders = ab_folder.create_batch_folders(
        _shared_cfg(),
        [
            {"symbol": "EURUSD", "timeframe": "H1"},
            {"symbol": "US500", "timeframe": "M5"},
        ],
    )
    pending = [_queued_item(f, batch_id, i, 2) for i, f in enumerate(folders)]
    picked = ab_queue.select_next_dispatchable_run(pending)
    assert picked is not None
    assert picked["run_id"] == folders[0].name

    ab_status.write_status(folders[0], phase="ohlc", spawn_pid=None)
    blocked = ab_queue.select_next_dispatchable_run(pending)
    assert blocked is None

    ab_status.write_status(folders[0], phase="done")
    pending = ab_queue.list_queued_runs()
    after_done = ab_queue.select_next_dispatchable_run(pending)
    assert after_done is not None
    assert after_done["run_id"] == folders[1].name


def test_select_next_non_batch_not_blocked_by_active_batch(batch_queue_env: Path) -> None:
    batch_id, batch_folders = ab_folder.create_batch_folders(
        _shared_cfg(),
        [{"symbol": "EURUSD", "timeframe": "H1"}],
    )
    solo = ab_folder.new_test_folder({
        **_shared_cfg(),
        "symbol": "GBPUSD",
        "timeframe": "H1",
    })
    pending = [
        _queued_item(batch_folders[0], batch_id, 0, 1),
        _queued_item(solo, "", 0, 1),
    ]
    ab_status.write_status(batch_folders[0], phase="tick")
    picked = ab_queue.select_next_dispatchable_run(pending)
    assert picked is not None
    assert picked["run_id"] == solo.name


def test_dispatch_once_picks_batch_index_zero_first(batch_queue_env: Path, monkeypatch) -> None:
    _, folders = ab_folder.create_batch_folders(
        _shared_cfg(),
        [
            {"symbol": "EURUSD", "timeframe": "H1"},
            {"symbol": "US500", "timeframe": "M5"},
        ],
    )
    spawned: list[Path] = []

    def _fake_spawn(f: Path) -> int:
        spawned.append(f)
        ab_status.write_status(f, phase="dispatching", spawn_pid=424242)
        return 424242

    monkeypatch.setattr(ab_queue, "spawn_runner", _fake_spawn)
    monkeypatch.setattr("psutil.pid_exists", lambda pid: pid == 424242)
    started = ab_queue.dispatch_once()
    assert len(started) == 1
    assert spawned[0].name == folders[0].name


def test_create_batch_test_api(client, monkeypatch) -> None:
    from autobacktests import queue as ab_queue

    monkeypatch.setattr(ab_queue, "dispatch_once", lambda: [])
    r = client.post(
        "/api/tests/batch",
        json={
            "ea": "example_strategy",
            "start_date": "2024-01-01",
            "end_date": "2025-01-01",
            "wfa_train_days": 30,
            "wfa_test_days": 30,
            "dispatch": False,
            "targets": [
                {"symbol": "EURUSD", "timeframe": "H1"},
                {"symbol": "US500", "timeframe": "M5"},
            ],
            "batch_label": "api batch",
        },
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["total"] == 2
    assert data["batch_label"] == "api batch"
    assert len(data["runs"]) == 2
    for run in data["runs"]:
        cfg = run["config"]
        assert cfg["batch_id"] == data["batch_id"]
        assert cfg["batch_total"] == 2


def test_create_batch_test_wfa_preflight_400(client, monkeypatch) -> None:
    from autobacktests import queue as ab_queue

    monkeypatch.setattr(ab_queue, "dispatch_once", lambda: [])
    r = client.post(
        "/api/tests/batch",
        json={
            "ea": "example_strategy",
            "start_date": "2024-01-01",
            "end_date": "2024-02-28",
            "wfa_train_days": 30,
            "wfa_test_days": 30,
            "dispatch": False,
            "targets": [
                {"symbol": "EURUSD", "timeframe": "H1"},
                {"symbol": "US500", "timeframe": "M5"},
            ],
        },
    )
    assert r.status_code == 400
    detail = r.json()["detail"]
    assert "EURUSD" in detail
    assert "US500" in detail


def test_queue_endpoint_exposes_batch_fields(client, monkeypatch) -> None:
    from autobacktests import queue as ab_queue

    monkeypatch.setattr(ab_queue, "dispatch_once", lambda: [])
    client.post(
        "/api/tests/batch",
        json={
            "ea": "example_strategy",
            "start_date": "2024-01-01",
            "end_date": "2025-01-01",
            "wfa_train_days": 30,
            "wfa_test_days": 30,
            "dispatch": False,
            "targets": [{"symbol": "EURUSD", "timeframe": "H1"}],
        },
    )
    q = client.get("/api/queue").json()
    assert len(q["queued"]) == 1
    item = q["queued"][0]
    assert item["symbol"] == "EURUSD"
    assert item["timeframe"] == "H1"
    assert item["batch_id"]
    assert item["batch_index"] == 0
    assert item["batch_total"] == 1
