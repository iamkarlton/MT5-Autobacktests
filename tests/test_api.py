"""FastAPI smoke tests."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from autobacktests_api.main import app


@pytest.fixture
def client(tmp_tests_root: Path, monkeypatch) -> TestClient:
    from autobacktests import folder as ab_folder
    from autobacktests import status as ab_status

    monkeypatch.setattr(ab_folder, "TESTS_ROOT", tmp_tests_root)
    monkeypatch.setattr(ab_status, "TESTS_ROOT", tmp_tests_root)
    monkeypatch.setattr(ab_status, "LOCKS_DIR", tmp_tests_root / ".locks")
    return TestClient(app)


def test_library_endpoint(client: TestClient, tmp_tests_root: Path, tmp_path: Path, monkeypatch) -> None:
    from autobacktests import folder as ab_folder
    from autobacktests import user_prefs as up

    monkeypatch.setattr(up, "PREFS_PATH", tmp_path / "user_prefs.json")
    folder = ab_folder.new_test_folder({
        "ea": "1_ea_vwaprvoltrend",
        "symbol": "EURUSD",
        "timeframe": "M15",
        "start_date": "2024-01-01",
        "end_date": "2025-01-01",
        "top_pct": 10,
        "max_tick_candidates": 3,
        "max_wfa_candidates": 2,
    })
    (folder / "ohlc" / "passes.json").write_text("[]", encoding="utf-8")

    r = client.get("/api/tests/library")
    assert r.status_code == 200
    body = r.json()
    assert any(item["run_id"] == folder.name for item in body)


def test_artifacts_index(client: TestClient, tmp_tests_root: Path) -> None:
    from autobacktests import folder as ab_folder

    folder = ab_folder.new_test_folder({
        "ea": "1_ea_vwaprvoltrend",
        "symbol": "EURUSD",
        "timeframe": "M15",
        "start_date": "2024-01-01",
        "end_date": "2025-01-01",
        "top_pct": 10,
        "max_tick_candidates": 3,
        "max_wfa_candidates": 2,
    })
    (folder / "results.xlsx").write_bytes(b"x")

    r = client.get(f"/api/tests/{folder.name}/artifacts")
    assert r.status_code == 200
    ids = [i["id"] for i in r.json()["items"]]
    assert "results.xlsx" in ids or any("results" in i for i in ids)


def test_health(client: TestClient) -> None:
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_get_test_rejects_invalid_run_id(client: TestClient) -> None:
    r = client.get("/api/tests/../../etc/passwd")
    assert r.status_code in (400, 404, 422)


def test_get_test_rejects_path_traversal_run_id(client: TestClient) -> None:
    r = client.get("/api/tests/..%2F..%2Fetc")
    assert r.status_code in (400, 404)


def test_get_params_unknown_strategy_404(client: TestClient) -> None:
    r = client.get("/api/strategies/no_such_strategy_xyz/params")
    assert r.status_code == 404


def test_list_strategies(client: TestClient) -> None:
    r = client.get("/api/strategies")
    assert r.status_code == 200
    body = r.json()
    assert isinstance(body, list)
    if body:
        assert "ea_name" in body[0]
        assert "param_count" in body[0]


def test_import_strategy_from_ex5(client: TestClient, tmp_path: Path, monkeypatch) -> None:
    from autobacktests import ea_import as ei_mod
    from autobacktests import folder as ab_folder

    strategies_root = tmp_path / "strategies"
    strategies_root.mkdir()
    monkeypatch.setattr(ei_mod, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(ab_folder, "REPO_ROOT", tmp_path / "test_runs")
    (tmp_path / "test_runs").mkdir(exist_ok=True)

    ex5 = tmp_path / "ImportedEA.ex5"
    ex5.write_bytes(b"x")

    r = client.post(
        "/api/strategies/import",
        json={
            "ea_path": str(ex5),
            "strategy_id": "imported_ea",
            "parameters": [
                {
                    "name": "X",
                    "type": "int",
                    "value": 10,
                    "start": 5,
                    "step": 1,
                    "stop": 20,
                    "optimize": True,
                }
            ],
        },
    )
    assert r.status_code == 200
    data = r.json()
    assert data["strategy_id"] == "imported_ea"

    listed = client.get("/api/strategies").json()
    ids = [s["id"] for s in listed]
    assert "imported_ea" in ids


def test_preview_folder_endpoint(client: TestClient, tmp_path: Path) -> None:
    folder = tmp_path / "Experts"
    folder.mkdir()
    (folder / "Test.ex5").write_bytes(b"1")
    r = client.post(
        "/api/strategies/preview-folder",
        json={"folder_path": str(folder), "recursive": True},
    )
    assert r.status_code == 200
    assert r.json()["total_ex5"] == 1


def test_preview_folder_quoted_path(client: TestClient, tmp_path: Path) -> None:
    folder = tmp_path / "Experts2"
    folder.mkdir()
    (folder / "Q.ex5").write_bytes(b"1")
    r = client.post(
        "/api/strategies/preview-folder",
        json={"folder_path": f'"{folder}"', "recursive": True},
    )
    assert r.status_code == 200
    assert r.json()["total_ex5"] == 1


def test_import_folder_endpoint(client: TestClient, tmp_path: Path, monkeypatch) -> None:
    from autobacktests import ea_import as ei_mod

    monkeypatch.setattr(ei_mod, "REPO_ROOT", tmp_path)
    folder = tmp_path / "Experts"
    folder.mkdir()
    (folder / "A.ex5").write_bytes(b"1")
    (folder / "A.set").write_text("X=1||0||1||5||Y\n", encoding="utf-8")
    (folder / "B.ex5").write_bytes(b"2")

    r = client.post(
        "/api/strategies/import-folder",
        json={"folder_path": str(folder), "recursive": True},
    )
    assert r.status_code == 200
    data = r.json()
    assert data["total_ex5"] == 2
    assert data["imported"] == 2
    listed = client.get("/api/strategies").json()
    ids = {s["id"] for s in listed}
    assert "a" in ids
    assert "b" in ids


def test_archive_restore_strategy_endpoints(client: TestClient, tmp_path: Path, monkeypatch) -> None:
    from autobacktests import ea_import as ei_mod

    monkeypatch.setattr(ei_mod, "REPO_ROOT", tmp_path)
    sid = "api_archived_ea"
    ei_mod.write_strategy_config(
        sid,
        {
            "strategy": {"id": sid, "ea_name": "ApiArchived.ex5", "source": "imported"},
            "parameters": [],
        },
    )

    listed = client.get("/api/strategies").json()
    assert sid in {s["id"] for s in listed}

    arch = client.post(f"/api/strategies/{sid}/archive")
    assert arch.status_code == 200
    assert arch.json()["archived"] is True

    listed_active = client.get("/api/strategies").json()
    assert sid not in {s["id"] for s in listed_active}

    listed_all = client.get("/api/strategies?include_archived=true").json()
    row = next(s for s in listed_all if s["id"] == sid)
    assert row["archived"] is True

    restore = client.post(f"/api/strategies/{sid}/restore")
    assert restore.status_code == 200
    assert restore.json()["archived"] is False

    listed_after = client.get("/api/strategies").json()
    assert sid in {s["id"] for s in listed_after}


def test_archive_all_active_endpoint(client: TestClient, tmp_path: Path, monkeypatch) -> None:
    from autobacktests import ea_import as ei_mod

    monkeypatch.setattr(ei_mod, "REPO_ROOT", tmp_path)
    for sid in ("bulk_a", "bulk_b"):
        ei_mod.write_strategy_config(
            sid,
            {
                "strategy": {"id": sid, "ea_name": f"{sid}.ex5", "source": "imported"},
                "parameters": [],
            },
        )

    r = client.post("/api/strategies/archive-all-active")
    assert r.status_code == 200
    data = r.json()
    assert data["archived_count"] == 2
    assert data["skipped_count"] == 0

    listed = client.get("/api/strategies").json()
    assert listed == []

    archived = client.get("/api/strategies?include_archived=true").json()
    assert {s["id"] for s in archived} == {"bulk_a", "bulk_b"}
    assert all(s["archived"] for s in archived)


def test_import_folder_with_selection(client: TestClient, tmp_path: Path, monkeypatch) -> None:
    from autobacktests import ea_import as ei_mod

    monkeypatch.setattr(ei_mod, "REPO_ROOT", tmp_path)
    folder = tmp_path / "ExpertsSel"
    folder.mkdir()
    (folder / "One.ex5").write_bytes(b"1")
    (folder / "Two.ex5").write_bytes(b"2")

    r = client.post(
        "/api/strategies/import-folder",
        json={
            "folder_path": str(folder),
            "recursive": True,
            "strategy_ids": ["one"],
        },
    )
    assert r.status_code == 200
    data = r.json()
    assert data["total_ex5"] == 1
    assert data["imported"] == 1
    listed = client.get("/api/strategies").json()
    ids = {s["id"] for s in listed}
    assert "one" in ids
    assert "two" not in ids


def test_parse_set_endpoint(client: TestClient, tmp_path: Path) -> None:
    set_file = tmp_path / "p.set"
    set_file.write_text("A=1||2||1||10||Y\n", encoding="utf-8")
    r = client.post("/api/strategies/parse-set", json={"path": str(set_file)})
    assert r.status_code == 200
    assert r.json()["count"] == 1


def test_put_params_endpoint(client: TestClient, tmp_path: Path, monkeypatch) -> None:
    from autobacktests import ea_import as ei_mod
    from autobacktests import params as params_mod

    monkeypatch.setattr(ei_mod, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(params_mod, "REPO_ROOT", tmp_path)
    monkeypatch.setattr("utils.config_loader.REPO_ROOT", tmp_path)

    strat_dir = tmp_path / "strategies" / "put_ea"
    strat_dir.mkdir(parents=True)
    (strat_dir / "config.yaml").write_text(
        "strategy:\n  id: put_ea\nparameters:\n"
        "  - name: X\n    type: int\n    value: 1\n    optimize: false\n",
        encoding="utf-8",
    )

    r = client.put(
        "/api/strategies/put_ea/params",
        json=[{
            "name": "X",
            "type": "int",
            "value": 42,
            "start": 10,
            "step": 1,
            "stop": 50,
            "optimize": False,
        }],
    )
    assert r.status_code == 200
    got = client.get("/api/strategies/put_ea/params").json()
    assert got[0]["value"] == 42
    assert got[0]["start"] == 10


def test_refresh_mq5_endpoint(client: TestClient, tmp_path: Path, monkeypatch) -> None:
    from autobacktests import ea_import as ei_mod
    from autobacktests import params as params_mod

    monkeypatch.setattr(ei_mod, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(params_mod, "REPO_ROOT", tmp_path)
    monkeypatch.setattr("utils.config_loader.REPO_ROOT", tmp_path)

    strat_dir = tmp_path / "strategies" / "api_enum_ea"
    strat_dir.mkdir(parents=True)
    mq5 = tmp_path / "api_enum_ea.mq5"
    mq5.write_text(
        "enum E { A, B };\ninput E X = A;\n",
        encoding="utf-8",
    )
    ex5 = tmp_path / "api_enum_ea.ex5"
    ex5.write_bytes(b"1")
    (strat_dir / "config.yaml").write_text(
        f"strategy:\n  id: api_enum_ea\n  ea_path: {ex5.as_posix()}\nparameters: []\n",
        encoding="utf-8",
    )

    r = client.post(
        "/api/strategies/api_enum_ea/params/refresh-mq5",
        json={"mq5_path": str(mq5)},
    )
    assert r.status_code == 200
    data = r.json()
    assert data["enum_count"] == 1
    assert data["param_count"] == 1
    assert data["parameters"][0]["options"]

    params_r = client.get("/api/strategies/api_enum_ea/params")
    assert params_r.status_code == 200
    assert params_r.json()[0]["type"] == "enum"


def test_wfa_preview_endpoint(client: TestClient) -> None:
    r = client.post(
        "/api/tests/wfa-preview",
        json={
            "start_date": "2024-01-01",
            "end_date": "2025-01-01",
            "wfa_train_days": 30,
            "wfa_test_days": 30,
        },
    )
    assert r.status_code == 200
    data = r.json()
    assert data["fits"] is True
    assert data["cycle_count"] >= 1
    assert data["wfa_mode"] == "fixed_params"


def test_create_test_rejects_short_wfa_window(client: TestClient) -> None:
    r = client.post(
        "/api/tests",
        json={
            "ea": "example_strategy",
            "symbol": "EURUSD",
            "timeframe": "H1",
            "start_date": "2024-01-01",
            "end_date": "2024-02-28",
            "wfa_train_days": 30,
            "wfa_test_days": 30,
            "dispatch": False,
        },
    )
    assert r.status_code == 400
    assert "too short for WFA" in r.json()["detail"]


def test_create_test_accepts_short_range_with_custom_wfa_days(
    client: TestClient, monkeypatch,
) -> None:
    from autobacktests import queue as ab_queue

    monkeypatch.setattr(ab_queue, "dispatch_once", lambda: [])
    r = client.post(
        "/api/tests",
        json={
            "ea": "example_strategy",
            "symbol": "EURUSD",
            "timeframe": "H1",
            "start_date": "2024-01-01",
            "end_date": "2024-02-28",
            "wfa_train_days": 30,
            "wfa_test_days": 28,
            "dispatch": False,
        },
    )
    assert r.status_code == 200


def test_create_test_queued(client: TestClient, monkeypatch) -> None:
    from autobacktests import queue as ab_queue

    monkeypatch.setattr(ab_queue, "dispatch_once", lambda: [])
    r = client.post(
        "/api/tests",
        json={
            "ea": "example_strategy",
            "symbol": "EURUSD",
            "timeframe": "H1",
            "start_date": "2024-01-01",
            "end_date": "2025-01-01",
            "top_pct": 1,
            "wfa_pct": 30,
            "dispatch": False,
        },
    )
    assert r.status_code == 200
    body = r.json()
    assert body["phase"] == "queued"


def test_create_test_accepts_tick_real_direct_pipeline(
    client: TestClient, monkeypatch
) -> None:
    from autobacktests import queue as ab_queue

    monkeypatch.setattr(ab_queue, "dispatch_once", lambda: [])
    r = client.post(
        "/api/tests",
        json={
            "ea": "example_strategy",
            "symbol": "EURUSD",
            "timeframe": "H1",
            "start_date": "2024-01-01",
            "end_date": "2025-01-01",
            "top_pct": 1,
            "wfa_pct": 30,
            "pipeline_mode": "tick_real_direct",
            "screening_model": "every_tick_real",
            "skip_tick_validation": True,
            "dispatch": False,
        },
    )
    assert r.status_code == 200
    cfg = r.json()["config"]
    assert cfg.get("pipeline_mode") == "tick_real_direct"
    assert cfg.get("screening_model") == "every_tick_real"
    assert cfg.get("skip_tick_validation") is True


def test_queue_endpoint(client: TestClient) -> None:
    r = client.get("/api/queue")
    assert r.status_code == 200
    body = r.json()
    assert "queued" in body
    assert "scheduler" in body


def test_scheduler_stop_start(client: TestClient) -> None:
    r = client.get("/api/scheduler")
    assert r.status_code == 200
    assert "enabled" in r.json()

    r = client.post("/api/scheduler/stop")
    assert r.status_code == 200
    assert r.json()["status"] == "stopped"
    assert r.json()["enabled"] is False

    r = client.post("/api/scheduler/start")
    assert r.status_code == 200
    assert r.json()["status"] == "started"
    assert r.json()["enabled"] is True


def test_runner_instances(client: TestClient) -> None:
    r = client.get("/api/runner/instances")
    assert r.status_code == 200
    body = r.json()
    assert "instances" in body
    assert "scheduler" in body


def test_get_test_report_pending(client: TestClient, tmp_tests_root: Path) -> None:
    from autobacktests import folder as ab_folder
    from autobacktests import status as ab_status

    folder = ab_folder.new_test_folder(
        {
            "ea": "example_strategy",
            "symbol": "EURUSD",
            "timeframe": "H1",
            "start_date": "2024-01-01",
            "end_date": "2025-01-01",
            "top_pct": 1.0,
            "wfa_pct": 30.0,
            "max_tick_candidates": 10,
            "max_wfa_candidates": 10,
        }
    )
    ab_status.write_status(folder, phase="wfa", progress_pct=50)
    r = client.get(f"/api/tests/{folder.name}/report")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "pending"
    assert body.get("sections") == []


def test_get_test_report_ready(client: TestClient, tmp_tests_root: Path) -> None:
    import json

    from autobacktests import folder as ab_folder
    from autobacktests import status as ab_status

    folder = ab_folder.new_test_folder(
        {
            "ea": "example_strategy",
            "symbol": "EURUSD",
            "timeframe": "H1",
            "start_date": "2024-01-01",
            "end_date": "2025-01-01",
            "top_pct": 1.0,
            "wfa_pct": 30.0,
            "max_tick_candidates": 10,
            "max_wfa_candidates": 10,
        }
    )
    (folder / "wfa_results.json").write_text(
        json.dumps(
            {
                "candidates": [
                    {
                        "candidate_id": 1,
                        "params": {},
                        "summary": {
                            "final_wfa_score": 0.0,
                            "passed_wfa": 0,
                            "total_oos_profit": -1,
                            "win_cycle_ratio": 0.3,
                        },
                        "summary_reasons": ["total_oos_profit <= 0"],
                        "cycles": [{"cycle": 1, "oos_net_profit": -1}],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    ab_status.write_status(folder, phase="done", progress_pct=100)
    r = client.get(f"/api/tests/{folder.name}/report")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ready"
    assert body["verdict"] == "FAIL"
    assert len(body["sections"]) >= 4
    assert body["conclusion_fr"]
    assert body.get("copy_params")


def test_download_recommended_set(client: TestClient, tmp_tests_root: Path) -> None:
    import json

    from autobacktests import folder as ab_folder
    from autobacktests import status as ab_status

    folder = ab_folder.new_test_folder(
        {
            "ea": "example_strategy",
            "symbol": "EURUSD",
            "timeframe": "H1",
            "start_date": "2024-01-01",
            "end_date": "2025-01-01",
            "top_pct": 1.0,
            "wfa_pct": 30.0,
            "max_tick_candidates": 10,
            "max_wfa_candidates": 10,
        }
    )
    (folder / "wfa_results.json").write_text(
        json.dumps(
            {
                "candidates": [
                    {
                        "candidate_id": 1,
                        "params": {"ATR_Periode": "16"},
                        "summary": {
                            "final_wfa_score": 0.0,
                            "passed_wfa": 0,
                            "total_oos_profit": -1,
                            "win_cycle_ratio": 0.3,
                        },
                        "summary_reasons": [],
                        "cycles": [
                            {
                                "cycle": 1,
                                "params": {"ATR_Periode": "18", "Macro_Mode_Actif": "MACRO_RISK_ON"},
                            }
                        ],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    ab_status.write_status(folder, phase="done", progress_pct=100)
    r = client.get(f"/api/tests/{folder.name}/artifacts/recommended.set")
    assert r.status_code == 200
    assert "ATR_Periode=18" in r.text
    assert "Macro_Mode_Actif=MACRO_RISK_ON" in r.text
