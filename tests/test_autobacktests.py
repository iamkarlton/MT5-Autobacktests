"""Tests for src.autobacktests.

Cover the pure parts (folder, status, pipeline selection, excel_export, the
new wfa_aggregator.aggregate_cycles pure helper). MT5 calls in the pipeline
phases are monkey-patched — no real backtest runs.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pandas as pd
import pytest

from autobacktests import excel_export, folder as ab_folder, run_report, status as ab_status
from autobacktests import orchestrator as orchestrator_mod
from autobacktests.pipeline import selection as pipeline_selection
from autobacktests.pipeline import ohlc as pipeline_ohlc
from autobacktests.pipeline import tick as pipeline_tick
from autobacktests.pipeline import wfa as pipeline_wfa
from autobacktests.pipeline import check_wfa_window_fits, select_top_for_tick, select_top_for_wfa
from wfa import wfa_aggregator


# --- folder.py -------------------------------------------------------------


@pytest.fixture
def tmp_tests_root(tmp_path, monkeypatch):
    """Redirect TESTS_ROOT + LOCK_FILE onto a tmp dir for every test."""
    root = tmp_path / "test_runs"
    root.mkdir()
    monkeypatch.setattr(ab_folder, "TESTS_ROOT", root)
    monkeypatch.setattr(ab_status, "TESTS_ROOT", root)
    monkeypatch.setattr(ab_status, "LOCK_FILE", root / ".running.lock")
    monkeypatch.setattr(ab_status, "LOCKS_DIR", root / ".locks")
    return root


def _minimal_config() -> dict:
    # End date must keep the period >= train+test (240d by default) so the
    # runner's WFA preflight check doesn't reject the test before it starts.
    return {
        "ea":                    "1_ea_vwaprvoltrend",
        "symbol":                "EURUSD",
        "timeframe":             "M15",
        "start_date":            "2024-01-01",
        "end_date":              "2025-01-01",
        "top_pct":               10,
        "max_tick_candidates":   3,
        "max_wfa_candidates":    2,
    }


def _install_fake_baseline(monkeypatch) -> None:
    """Stub the mandatory baseline while preserving its on-disk contract."""
    from autobacktests.models import BaselineResult

    def _fake_baseline(folder, config, **kwargs):
        baseline_dir = Path(folder) / "baseline"
        baseline_dir.mkdir(parents=True, exist_ok=True)
        report = baseline_dir / "report.html"
        report.write_text("<html>100% real ticks</html>", encoding="utf-8")
        log_path = baseline_dir / "mt5.log"
        log_path.write_text("baseline ok\n", encoding="utf-8")
        metrics = {
            "net_profit": 10,
            "trades": 10,
            "raw_metrics": {"History Quality": "100% real ticks"},
        }
        evidence = {
            "history_quality": "100% real ticks",
            "broker": None,
            "symbol": config.get("symbol"),
            "period": config.get("timeframe"),
            "trades": 10,
            "minimum_trades": int(config.get("baseline_min_trades", 1)),
            "gate_passed": True,
        }
        (baseline_dir / "summary.json").write_text(
            json.dumps({
                "status": "passed",
                "model": "every_tick_real",
                "optimization": False,
                "params": {},
                "evidence": evidence,
                "metrics": metrics,
            }),
            encoding="utf-8",
        )
        return BaselineResult(
            metrics=metrics,
            report_path=report,
            mt5_log=log_path,
            model="every_tick_real",
            params={},
            evidence=evidence,
        )

    monkeypatch.setattr(orchestrator_mod, "run_baseline_phase", _fake_baseline)


def test_build_run_id_is_slug_safe() -> None:
    rid = ab_folder.build_run_id(
        "1_ea_vwaprvoltrend", "EUR USD!", "M15",
        stamp="20260526_120000",
    )
    # Should be lowercase, alphanum+underscore only after the stamp
    assert rid.startswith("20260526_120000_")
    body = rid[len("20260526_120000_"):]
    assert all(c.isalnum() or c == "_" for c in body)
    assert "vwaprvoltrend" in body


def test_validate_run_id_rejects_traversal() -> None:
    with pytest.raises(ValueError):
        ab_folder.validate_run_id("../escape")
    with pytest.raises(ValueError):
        ab_folder.validate_run_id("")


def test_resolve_test_folder_stays_under_root(tmp_tests_root: Path) -> None:
    folder = ab_folder.new_test_folder(_minimal_config())
    resolved = ab_folder.resolve_test_folder(folder.name)
    assert resolved.is_dir()
    assert resolved.parent == tmp_tests_root


def test_suggest_optimization_range_int() -> None:
    from autobacktests.params import suggest_optimization_range

    start, step, stop = suggest_optimization_range(30, "int")
    assert start < 30 < stop
    assert step >= 1


def test_new_test_folder_writes_config(tmp_tests_root: Path) -> None:
    folder = ab_folder.new_test_folder(_minimal_config())
    assert folder.is_dir()
    assert (folder / "config.json").is_file()
    assert (folder / "baseline").is_dir()
    assert (folder / "ohlc").is_dir()
    assert (folder / "tick").is_dir()
    assert (folder / "wfa").is_dir()
    cfg = json.loads((folder / "config.json").read_text(encoding="utf-8"))
    assert cfg["ea"] == "1_ea_vwaprvoltrend"
    assert cfg["baseline_min_trades"] == 1
    assert cfg["fallback_if_empty"] is False
    assert "run_id" in cfg
    assert "created_at" in cfg


def test_new_test_folder_rejects_missing_keys(tmp_tests_root: Path) -> None:
    with pytest.raises(ValueError, match="missing config keys"):
        ab_folder.new_test_folder({"ea": "x"})


def test_new_test_folder_handles_collision(tmp_tests_root: Path, monkeypatch) -> None:
    """Two tests with the same stamp + same target → second gets _2 suffix."""
    monkeypatch.setattr(ab_folder, "_now_stamp", lambda: "20260526_120000")
    f1 = ab_folder.new_test_folder(_minimal_config())
    f2 = ab_folder.new_test_folder(_minimal_config())
    assert f1 != f2
    assert f2.name.endswith("_2")


def test_list_tests_returns_newest_first(tmp_tests_root: Path) -> None:
    ab_folder.new_test_folder(_minimal_config())
    ab_folder.new_test_folder({**_minimal_config(), "symbol": "GBPUSD"})
    tests = ab_folder.list_tests()
    assert len(tests) == 2
    # Newest first by mtime
    assert tests[0]["folder"].stat().st_mtime >= tests[1]["folder"].stat().st_mtime


def test_list_tests_skips_dirs_without_config(tmp_tests_root: Path) -> None:
    bad = tmp_tests_root / "20260526_corrupt"
    bad.mkdir()
    ab_folder.new_test_folder(_minimal_config())
    tests = ab_folder.list_tests()
    assert len(tests) == 1  # the bad one is silently skipped


# --- status.py -------------------------------------------------------------


def test_write_status_creates_then_merges(tmp_tests_root: Path) -> None:
    folder = ab_folder.new_test_folder(_minimal_config())
    ab_status.write_status(folder, phase="ohlc_opti", progress_pct=10)
    s1 = ab_status.read_status(folder)
    assert s1["phase"] == "ohlc_opti"
    assert s1["progress_pct"] == 10
    assert "started_at" in s1
    ab_status.write_status(folder, progress_pct=50)
    s2 = ab_status.read_status(folder)
    assert s2["progress_pct"] == 50
    assert s2["phase"] == "ohlc_opti"  # preserved
    # started_at must not move on subsequent writes
    assert s2["started_at"] == s1["started_at"]


def test_atomic_write_retries_on_permission_error(
    tmp_tests_root: Path, monkeypatch,
) -> None:
    folder = ab_folder.new_test_folder(_minimal_config())
    path = folder / "status.json"
    calls = {"n": 0}
    real_replace = os.replace

    def flaky_replace(src, dst):
        calls["n"] += 1
        if calls["n"] == 1:
            raise PermissionError(13, "access denied", str(src), str(dst))
        return real_replace(src, dst)

    monkeypatch.setattr(ab_status.os, "replace", flaky_replace)
    ab_status.write_status(folder, phase="tick_validation", progress_pct=40)
    assert calls["n"] >= 2
    assert ab_status.read_status(folder)["progress_pct"] == 40


def test_write_status_sets_finished_at_on_done(tmp_tests_root: Path) -> None:
    folder = ab_folder.new_test_folder(_minimal_config())
    ab_status.write_status(folder, phase="ohlc_opti")
    ab_status.write_status(folder, phase="done", progress_pct=100)
    s = ab_status.read_status(folder)
    assert "finished_at" in s


def test_append_log_and_tail(tmp_tests_root: Path) -> None:
    folder = ab_folder.new_test_folder(_minimal_config())
    for i in range(5):
        ab_status.append_log(folder, f"line {i}")
    tail = ab_status.tail_log(folder, lines=3)
    assert "line 4" in tail
    assert "line 2" in tail
    assert "line 0" not in tail  # truncated by tail


def test_acquire_lock_refuses_when_alive_pid_holds(tmp_tests_root: Path, monkeypatch) -> None:
    ab_status.acquire_lock("mt5_01", pid=99999)
    # Pretend 99999 is alive
    monkeypatch.setattr("psutil.pid_exists", lambda pid: pid == 99999)
    with pytest.raises(RuntimeError, match="busy"):
        ab_status.acquire_lock("mt5_01", pid=88888)


def test_acquire_lock_message_includes_active_run(tmp_tests_root: Path, monkeypatch) -> None:
    folder = ab_folder.new_test_folder({
        "ea": "example_strategy",
        "symbol": "EURUSD",
        "timeframe": "H1",
        "start_date": "2024-01-01",
        "end_date": "2025-01-01",
        "top_pct": 1,
        "max_tick_candidates": 3,
        "max_wfa_candidates": 2,
    })
    ab_status.write_status(
        folder,
        phase="ohlc_opti",
        mt5_instance_id="mt5_01",
        pid=99999,
    )
    ab_status.acquire_lock("mt5_01", pid=99999)
    monkeypatch.setattr("psutil.pid_exists", lambda pid: pid == 99999)
    with pytest.raises(RuntimeError, match="OHLC genetic optimization") as exc:
        ab_status.acquire_lock("mt5_01", pid=88888)
    assert folder.name in str(exc.value)


def test_acquire_lock_overrides_stale_lock(tmp_tests_root: Path, monkeypatch) -> None:
    ab_status.acquire_lock("mt5_01", pid=99999)
    monkeypatch.setattr("psutil.pid_exists", lambda pid: False)
    ab_status.acquire_lock("mt5_01", pid=88888)
    assert ab_status._lock_path("mt5_01").read_text(encoding="utf-8").strip() == "88888"


def test_release_lock_only_when_owner(tmp_tests_root: Path) -> None:
    ab_status.acquire_lock("mt5_01", pid=99999)
    ab_status.release_lock("mt5_01", pid=88888)
    assert ab_status._lock_path("mt5_01").is_file()
    ab_status.release_lock("mt5_01", pid=99999)
    assert not ab_status._lock_path("mt5_01").is_file()


# --- pipeline.py — selection helpers --------------------------------------


def test_select_top_for_tick_respects_max_n() -> None:
    scored = [
        {"final_score": s, "passed_filters": 1, "metrics": {}, "params": {"x": i}}
        for i, s in enumerate([0.9, 0.85, 0.8, 0.7, 0.6, 0.5, 0.4])
    ]
    out = pipeline_selection.select_top_for_tick(scored, percent=50, max_n=3)
    assert len(out) == 3
    # Highest scores first, with rank_ohlc populated
    assert out[0]["rank_ohlc"] == 1
    assert out[0]["final_score"] == 0.9
    assert out[2]["final_score"] == 0.8


def test_select_top_for_tick_drops_failed_filters() -> None:
    scored = [
        {"final_score": 0.9, "passed_filters": 0, "metrics": {}, "params": {}},  # filtered out
        {"final_score": 0.8, "passed_filters": 1, "metrics": {}, "params": {}},
        {"final_score": 0.7, "passed_filters": 1, "metrics": {}, "params": {}},
    ]
    out = pipeline_selection.select_top_for_tick(scored, percent=100, max_n=10)
    assert len(out) == 2
    assert out[0]["final_score"] == 0.8


def test_select_top_for_tick_defaults_to_no_fallback() -> None:
    scored = [
        {"final_score": 0.9, "passed_filters": 0, "metrics": {}, "params": {}},
    ]
    assert pipeline_selection.select_top_for_tick(
        scored,
        percent=100,
        max_n=10,
    ) == []


def test_pick_mt5_instance_rejects_unknown_requested_id(
    tmp_path: Path,
    monkeypatch,
) -> None:
    from utils.exceptions import MT5ResearchError

    enabled_path = tmp_path / "mt5_01"
    enabled_path.mkdir()
    monkeypatch.setattr(
        orchestrator_mod,
        "load_mt5_instances_config",
        lambda: {
            "instances": [
                {"id": "mt5_01", "path": str(enabled_path), "enabled": True},
            ],
        },
    )

    with pytest.raises(MT5ResearchError, match="mt5_missing") as exc:
        orchestrator_mod._pick_mt5_instance({"mt5_instance_id": "mt5_missing"})
    assert "mt5_01" in str(exc.value)


def test_select_top_for_wfa_skips_failed_tick() -> None:
    tick = [
        {"candidate_id": 1, "final_score_tick": 0.5},
        {"candidate_id": 2, "final_score_tick": None},  # failed
        {"candidate_id": 3, "final_score_tick": 0.7},
    ]
    out = pipeline_selection.select_top_for_wfa(tick, n=5)
    assert [c["candidate_id"] for c in out] == [3, 1]


def test_select_top_for_wfa_caps_at_n() -> None:
    tick = [
        {"candidate_id": i, "final_score_tick": float(i)}
        for i in range(10)
    ]
    out = pipeline_selection.select_top_for_wfa(tick, n=3)
    assert len(out) == 3
    # Highest scores first
    assert [c["candidate_id"] for c in out] == [9, 8, 7]


# --- wfa_aggregator.aggregate_cycles parity -------------------------------


def test_aggregate_cycles_pure_matches_legacy() -> None:
    """The new pure function must produce the same summary as the old SQL-backed one."""
    cycles = [
        {"cycle": 1, "oos_net_profit": 100, "oos_drawdown_pct": 5, "oos_trades": 20,
         "is_net_profit": 200, "is_oos_ratio": 0.5, "passed_cycle": 1,
         "strategy": "s", "symbol": "EURUSD", "timeframe": "H1"},
        {"cycle": 2, "oos_net_profit": -50, "oos_drawdown_pct": 8, "oos_trades": 15,
         "is_net_profit": 150, "is_oos_ratio": -3.0, "passed_cycle": 0,
         "strategy": "s", "symbol": "EURUSD", "timeframe": "H1"},
        {"cycle": 3, "oos_net_profit": 80, "oos_drawdown_pct": 4, "oos_trades": 25,
         "is_net_profit": 120, "is_oos_ratio": 1.5, "passed_cycle": 1,
         "strategy": "s", "symbol": "EURUSD", "timeframe": "H1"},
    ]
    summary, reasons = wfa_aggregator.aggregate_cycles(cycles, wfa_config={})
    assert summary["total_cycles"] == 3
    assert summary["profitable_cycles"] == 2
    assert abs(summary["win_cycle_ratio"] - 2/3) < 1e-9
    assert summary["total_oos_profit"] == 130
    assert "final_wfa_score" in summary
    assert "passed_wfa" in summary
    assert isinstance(reasons, list)


# --- excel_export.py -------------------------------------------------------


def _sample_data() -> dict:
    return {
        "config": {
            "run_id":     "20260526_120000_demo_eurusd_m15",
            "ea":         "demo",
            "symbol":     "EURUSD",
            "timeframe":  "M15",
            "start_date": "2024-01-01",
            "end_date":   "2024-06-01",
        },
        "counts": {
            "ohlc_passes":         500,
            "top_ohlc_kept":       50,
            "tick_candidates":     5,
            "wfa_candidates":      2,
            "wfa_cycles_per_cand": 4,
        },
        "top_passes": [
            {
                "final_score": 0.8,
                "passed_filters": 1,
                "metrics": {"net_profit": 100, "profit_factor": 1.5,
                            "drawdown_pct": 5, "trades": 50,
                            "sharpe": 1.2, "recovery_factor": 3.0},
                "params": {"ma_period": 20, "tp": 50},
            },
            {
                "final_score": 0.7,
                "passed_filters": 1,
                "metrics": {"net_profit": 80, "profit_factor": 1.4,
                            "drawdown_pct": 6, "trades": 40,
                            "sharpe": 1.0, "recovery_factor": 2.5},
                "params": {"ma_period": 25, "tp": 60},
            },
        ],
        "tick_results": [
            {
                "candidate_id":     1,
                "rank_ohlc":        1,
                "final_score_ohlc": 0.8,
                "final_score_tick": 0.85,
                "tick_metrics": {"net_profit": 95, "profit_factor": 1.45,
                                 "drawdown_pct": 5.5, "trades": 48, "sharpe": 1.15},
                "passed_filters": 1,
                "params": {"ma_period": 20, "tp": 50},
            },
        ],
        "wfa_results": [
            {
                "candidate_id":     1,
                "params":           {"ma_period": 20, "tp": 50},
                "final_score_tick": 0.85,
                "cycles": [
                    {"cycle": 1, "train_start": "2024-01-01", "train_end": "2024-02-15",
                     "test_start": "2024-02-15", "test_end": "2024-03-01",
                     "oos_net_profit": 50, "oos_profit_factor": 1.3,
                     "oos_drawdown_pct": 4, "oos_trades": 10,
                     "is_net_profit": 100, "is_oos_ratio": 0.5, "passed_cycle": 1},
                ],
                "summary": {
                    "total_cycles": 1, "profitable_cycles": 1,
                    "win_cycle_ratio": 1.0, "total_oos_profit": 50,
                    "average_oos_profit": 50, "worst_cycle_profit": 50,
                    "max_oos_drawdown_pct": 4, "stability_score": 1.0,
                    "overfit_penalty": 1.0, "final_wfa_score": 0.85, "passed_wfa": 1,
                },
            },
        ],
        "best_wfa": None,
    }


def test_build_workbook_creates_5_sheets(tmp_path: Path) -> None:
    data = _sample_data()
    data["best_wfa"] = data["wfa_results"][0]
    out = excel_export.build_workbook(data, tmp_path / "x.xlsx")
    assert out.is_file()
    sheets = pd.read_excel(out, sheet_name=None, engine="openpyxl")
    assert "Summary" in sheets
    assert "Top_OHLC_Passes" in sheets
    assert "Tick_Validation" in sheets
    assert "WFA_Cycles" in sheets
    assert "WFA_Verdict" in sheets


def test_build_workbook_has_professional_summary_and_filters(tmp_path: Path) -> None:
    from openpyxl import load_workbook

    data = _sample_data()
    data["best_wfa"] = data["wfa_results"][0]
    out = excel_export.build_workbook(data, tmp_path / "x.xlsx")
    wb = load_workbook(out)
    summary = wb["Summary"]
    assert summary["A1"].value == "MT5 Autobacktests Report"
    assert summary["A4"].value == "PASS"
    assert summary.sheet_view.showGridLines is False
    table = wb["Top_OHLC_Passes"]
    assert table.freeze_panes == "A2"
    assert table.auto_filter.ref is not None


def test_copy_workbook_to_exports_uses_project_exports_dir(tmp_path: Path, monkeypatch) -> None:
    source = tmp_path / "results.xlsx"
    source.write_bytes(b"workbook")
    exports = tmp_path / "exports_excel"
    monkeypatch.setattr(excel_export, "EXCEL_EXPORTS_DIR", exports)

    copied = excel_export.copy_workbook_to_exports("run/id demo", source)

    assert copied == exports / "run_id_demo_results.xlsx"
    assert copied.read_bytes() == b"workbook"


def test_build_workbook_top_passes_has_params_columns(tmp_path: Path) -> None:
    data = _sample_data()
    out = excel_export.build_workbook(data, tmp_path / "x.xlsx")
    df = pd.read_excel(out, sheet_name="Top_OHLC_Passes", engine="openpyxl")
    assert "rank_ohlc" in df.columns
    assert "final_score_ohlc" in df.columns
    # params splayed with p_ prefix
    assert "p_ma_period" in df.columns
    assert "p_tp" in df.columns
    assert len(df) == 2


def test_build_workbook_wfa_verdict_carries_params(tmp_path: Path) -> None:
    data = _sample_data()
    out = excel_export.build_workbook(data, tmp_path / "x.xlsx")
    df = pd.read_excel(out, sheet_name="WFA_Verdict", engine="openpyxl")
    assert "candidate_id" in df.columns
    assert "final_wfa_score" in df.columns
    assert "passed_wfa" in df.columns
    assert "p_ma_period" in df.columns


def test_pick_best_wfa_picks_highest_score() -> None:
    results = [
        {"candidate_id": 1, "summary": {"final_wfa_score": 0.3}},
        {"candidate_id": 2, "summary": {"final_wfa_score": 0.7}},
        {"candidate_id": 3, "summary": {"final_wfa_score": 0.5}},
    ]
    best = excel_export.pick_best_wfa(results)
    assert best["candidate_id"] == 2


def test_pick_best_wfa_handles_empty() -> None:
    assert excel_export.pick_best_wfa([]) is None


# --- cancel / retry --------------------------------------------------------


def test_cancel_flag_round_trip(tmp_tests_root: Path) -> None:
    folder = ab_folder.new_test_folder(_minimal_config())
    assert not ab_status.is_cancel_requested(folder)
    ab_status.request_cancel(folder)
    assert ab_status.is_cancel_requested(folder)
    with pytest.raises(ab_status.CancelRequested):
        ab_status.check_cancel(folder)
    ab_status.clear_cancel(folder)
    assert not ab_status.is_cancel_requested(folder)


def test_status_finished_at_set_on_cancelled(tmp_tests_root: Path) -> None:
    folder = ab_folder.new_test_folder(_minimal_config())
    ab_status.write_status(folder, phase="ohlc_opti")
    ab_status.write_status(folder, phase="cancelled")
    s = ab_status.read_status(folder)
    assert "finished_at" in s


def test_retry_test_wipes_state_but_keeps_config(
    tmp_tests_root: Path, monkeypatch
) -> None:
    """retry_test should clean status/log/subfolders and re-spawn."""
    from autobacktests import orchestrator as orchestrator_mod
    folder = ab_folder.new_test_folder(_minimal_config())
    # Simulate a failed run with leftover artifacts
    ab_status.write_status(folder, phase="failed", error="boom")
    ab_status.append_log(folder, "old log entry")
    (folder / "ohlc" / "report.html").write_text("old", encoding="utf-8")
    ab_status.request_cancel(folder)

    # Mock spawn_runner so we don't actually launch a subprocess
    monkeypatch.setattr(orchestrator_mod, "spawn_runner", lambda f: 99999)
    pid = orchestrator_mod.retry_test(folder)
    assert pid == 99999

    # config.json preserved
    assert (folder / "config.json").is_file()
    # status.json wiped
    assert not (folder / "status.json").exists()
    # log wiped
    assert not (folder / "log.txt").exists()
    # cancel.flag wiped
    assert not (folder / "cancel.flag").exists()
    # subfolders recreated, empty
    assert (folder / "ohlc").is_dir()
    assert not (folder / "ohlc" / "report.html").exists()


def test_retry_test_refuses_when_other_test_running(
    tmp_tests_root: Path, monkeypatch
) -> None:
    from autobacktests import orchestrator as orchestrator_mod
    folder = ab_folder.new_test_folder(_minimal_config())
    ab_status.acquire_lock("mt5_01", pid=99999)
    monkeypatch.setattr("psutil.pid_exists", lambda pid: True)
    with pytest.raises(RuntimeError, match="running"):
        orchestrator_mod.retry_test(folder)


# --- AI bridge -------------------------------------------------------------


def test_build_data_for_test_run_shapes_correctly(tmp_tests_root: Path) -> None:
    """The bridge must produce a dict matching analyzer's expected shape."""
    from autobacktests import ai_bridge
    folder = ab_folder.new_test_folder(_minimal_config())
    # Seed a passes.json
    passes_path = folder / "ohlc" / "passes.json"
    passes_path.write_text(json.dumps([
        {"params": {"x": 1}, "metrics": {"net_profit": 100, "profit_factor": 1.5,
                                          "drawdown_pct": 5, "trades": 20,
                                          "sharpe": 1.0, "recovery_factor": 2.0},
         "final_score": 0.7, "passed_filters": 1, "filter_reasons": []},
    ]), encoding="utf-8")
    # Seed a WFA candidate folder with params.json
    cand_dir = folder / "wfa" / "candidate_01"
    cand_dir.mkdir()
    (cand_dir / "params.json").write_text(json.dumps({"x": 1}), encoding="utf-8")

    data = ai_bridge.build_data_for_test_run(folder)
    assert data["strategy"] == "1_ea_vwaprvoltrend"
    assert data["symbol"] == "EURUSD"
    assert data["timeframe"] == "M15"
    assert len(data["results"]) == 1
    assert data["results"][0]["net_profit"] == 100
    assert len(data["candidates"]) == 1
    assert data["candidates"][0]["params"] == {"x": 1}
    # No xlsx → no wfa_cycles
    assert data["wfa_cycles"] == []


def test_analyze_test_run_passes_through_to_analyzer(
    tmp_tests_root: Path, monkeypatch
) -> None:
    """analyze_test_run should call analyze_group(data=...) and bypass DB."""
    from autobacktests import ai_bridge
    folder = ab_folder.new_test_folder(_minimal_config())
    # Need at least one passes.json so build_data has results
    (folder / "ohlc" / "passes.json").write_text(json.dumps([
        {"params": {"x": 1}, "metrics": {"net_profit": 100},
         "final_score": 0.5, "passed_filters": 1, "filter_reasons": []},
    ]), encoding="utf-8")

    captured = {}
    def _fake_analyze_group(group_id, **kw):
        captured["group_id"] = group_id
        captured["kw"] = kw
        return {"response_text": "stub", "from_cache": False}
    monkeypatch.setattr("ai_analysis.analyzer.analyze_group",
                        _fake_analyze_group)
    out = ai_bridge.analyze_test_run(folder)
    assert out["response_text"] == "stub"
    # data was injected
    assert "data" in captured["kw"]
    assert captured["kw"]["data"]["strategy"] == "1_ea_vwaprvoltrend"


# --- E2E runner ------------------------------------------------------------


def test_run_one_test_end_to_end_with_mocked_mt5(
    tmp_tests_root: Path, tmp_path: Path, monkeypatch
) -> None:
    """Exercise runner.run_one_test() with every MT5 call stubbed out.

    Verifies the orchestration (lock, phase transitions, status.json,
    results.xlsx) without ever touching MT5.
    """
    from autobacktests import orchestrator as orchestrator_mod
    

    # --- 1) Set up a fake MT5 instance dir so _pick_mt5_instance is happy
    fake_instance = tmp_path / "fake_mt5"
    fake_instance.mkdir()
    (fake_instance / "terminal64.exe").write_bytes(b"fake terminal")
    experts = fake_instance / "MQL5" / "Experts"
    experts.mkdir(parents=True)
    (experts / "FakeEA.ex5").write_bytes(b"fake")
    _install_fake_baseline(monkeypatch)
    monkeypatch.setattr(
        orchestrator_mod, "_pick_mt5_instance", lambda config: (fake_instance, "mt5_01")
    )

    # --- 2) Stub strategy YAML resolution
    fake_strategy_yaml = tmp_path / "strategy.yaml"
    fake_strategy_yaml.write_text(
        "strategy:\n"
        "  id: 1_ea_vwaprvoltrend\n"
        "  ea_name: FakeEA\n"
        "tester:\n"
        "  model: 1\n"
        "  deposit: 10000\n"
        "  currency: USD\n"
        "  leverage: 100\n"
        "parameters:\n"
        "  - name: A\n"
        "    type: int\n"
        "    value: 10\n"
        "    start: 5\n"
        "    step: 1\n"
        "    stop: 15\n"
        "    optimize: true\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(orchestrator_mod, "_resolve_strategy_cfg_path",
                        lambda ea_id: fake_strategy_yaml)

    # --- 3) Stub every MT5 + parser call in pipeline
    class _FakeRun:
        def __init__(self, ok=True):
            self.success = ok
            self.return_code = 0
            self.error_message = None
            self.started_at = "2026-05-26T12:00:00+00:00"
            self.finished_at = "2026-05-26T12:00:10+00:00"
            self.duration_seconds = 10.0

    def _fake_launcher(instance, ini_path, timeout, log_path=None):
        # Touch the report so any caller that checks file existence is happy
        report = ini_path.parent.parent / "output"
        return _FakeRun()
    monkeypatch.setattr("mt5.launcher.run_mt5_batch",
                        _fake_launcher)
    monkeypatch.setattr(
        "mt5.preflight.require_optimization_report",
        lambda *a, **k: None,
    )

    # log_scanner returns OK (no error passes)
    monkeypatch.setattr(
        "mt5.log_scanner.scan_tester_log_for_run",
        lambda inst, s, e: {"total_passes": 100, "error_passes": 0,
                            "error_ratio": 0.0, "sample_error": None,
                            "logs_scanned": []},
    )

    # html_parser returns 3 fake passes for the OHLC phase
    fake_passes = [
        {"params": {"A": 10}, "metrics": {"net_profit": 200, "profit_factor": 1.6,
                                           "drawdown_pct": 5, "trades": 50,
                                           "sharpe": 1.2}},
        {"params": {"A": 11}, "metrics": {"net_profit": 150, "profit_factor": 1.4,
                                           "drawdown_pct": 6, "trades": 40,
                                           "sharpe": 1.0}},
        {"params": {"A": 12}, "metrics": {"net_profit": 100, "profit_factor": 1.2,
                                           "drawdown_pct": 7, "trades": 30,
                                           "sharpe": 0.8}},
    ]
    monkeypatch.setattr(
        "parsing.html_parser.parse_mt5_optimization_passes",
        lambda path: list(fake_passes),
    )

    # Single-run parse returns the first fake pass's metrics
    monkeypatch.setattr(
        "parsing.html_parser.parse_mt5_html_report",
        lambda path: {"net_profit": 180, "profit_factor": 1.5,
                      "drawdown_pct": 5.5, "trades": 55, "sharpe": 1.1,
                      "recovery_factor": 2.0, "raw_metrics": {}},
    )

    # set_generator writes a stub set file so pipeline reads back tester_inputs
    def _fake_set(*args, **kwargs):
        # Last positional arg is set_path in both generate_optimization_set and
        # generate_wfa_train_set / generate_fixed_set
        set_path = args[-1]
        Path(set_path).parent.mkdir(parents=True, exist_ok=True)
        Path(set_path).write_text("A=10||5||1||15||Y\n", encoding="utf-16")
        return ["A"]
    monkeypatch.setattr(
        "mt5.set_generator.generate_optimization_set",
        _fake_set,
    )
    monkeypatch.setattr(
        "mt5.set_generator.generate_wfa_train_set",
        lambda strategy_cfg, candidate_params, set_path: _fake_set(set_path),
    )
    monkeypatch.setattr(
        "mt5.set_generator.generate_fixed_set",
        lambda params, set_path: _fake_set(set_path),
    )

    # ini_generator writes a stub ini file
    def _fake_ini(job, ini_path, set_path, report_path, **kwargs):
        Path(ini_path).parent.mkdir(parents=True, exist_ok=True)
        Path(ini_path).write_text("[Tester]\n", encoding="utf-16")
        return Path(ini_path)
    monkeypatch.setattr(
        "mt5.ini_generator.generate_ini",
        _fake_ini,
    )

    # --- 4) Make WFA window generator return just 1 cycle to keep the test fast
    monkeypatch.setattr(
        "wfa.window_generator.generate_wfa_windows",
        lambda *a, **kw: [
            {"cycle": 1, "train_start": "2024-01-01", "train_end": "2024-04-01",
             "test_start": "2024-04-01", "test_end": "2024-06-01"},
        ],
    )

    # --- 5) Build the test folder + run
    # End date is set to clear the WFA preflight (>= 240d period).
    config = {
        "ea":                    "1_ea_vwaprvoltrend",
        "symbol":                "EURUSD",
        "timeframe":             "M15",
        "start_date":            "2024-01-01",
        "end_date":              "2025-01-01",
        "top_pct":               100,  # keep all 3 fake passes
        "max_tick_candidates":   2,
        "max_wfa_candidates":    1,
    }
    folder = ab_folder.new_test_folder(config)
    rc = orchestrator_mod.run_one_test(folder)

    assert rc == 0, f"runner returned {rc}"
    st = ab_status.read_status(folder)
    assert st["phase"] == "done"
    assert st["progress_pct"] == 100
    assert (folder / "results.xlsx").is_file()
    assert (folder / "results.pptx").is_file()
    assert (folder / "candidate_rankings.json").is_file()
    assert (folder / "analytics.json").is_file()
    # Lock should be released
    assert not ab_status.LOCK_FILE.exists()

    # Excel sanity check
    sheets = pd.read_excel(folder / "results.xlsx", sheet_name=None, engine="openpyxl")
    assert "Summary" in sheets
    assert "Candidate_Ranking" in sheets
    assert "WFA_Timeline" in sheets
    assert "Notice" in sheets
    assert "Top_OHLC_Passes" in sheets
    assert "Tick_Validation" in sheets
    assert "WFA_Cycles" in sheets
    assert "WFA_Verdict" in sheets


def test_run_one_test_tick_real_direct_skips_tick_validation(
    tmp_tests_root: Path, tmp_path: Path, monkeypatch
) -> None:
    """Tick-real direct mode must skip run_tick_validation and still reach WFA."""
    import json

    from autobacktests import orchestrator as orchestrator_mod
    from autobacktests import status as ab_status

    fake_instance = tmp_path / "fake_mt5"
    fake_instance.mkdir()
    (fake_instance / "terminal64.exe").write_bytes(b"fake terminal")
    experts = fake_instance / "MQL5" / "Experts"
    experts.mkdir(parents=True)
    (experts / "FakeEA.ex5").write_bytes(b"fake")
    _install_fake_baseline(monkeypatch)
    monkeypatch.setattr(
        orchestrator_mod, "_pick_mt5_instance", lambda config: (fake_instance, "mt5_01")
    )

    fake_strategy_yaml = tmp_path / "strategy.yaml"
    fake_strategy_yaml.write_text(
        "strategy:\n  id: 1_ea_vwaprvoltrend\n  ea_name: FakeEA\n"
        "parameters:\n  - name: A\n    type: int\n    value: 10\n"
        "    start: 5\n    step: 1\n    stop: 15\n    optimize: true\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(orchestrator_mod, "_resolve_strategy_cfg_path", lambda ea_id: fake_strategy_yaml)

    class _FakeRun:
        success = True
        return_code = 0
        error_message = None
        started_at = "2026-05-26T12:00:00+00:00"
        finished_at = "2026-05-26T12:00:10+00:00"
        duration_seconds = 10.0

    monkeypatch.setattr("mt5.launcher.run_mt5_batch", lambda *a, **k: _FakeRun())
    monkeypatch.setattr("mt5.preflight.require_optimization_report", lambda *a, **k: None)
    monkeypatch.setattr(
        "mt5.log_scanner.scan_tester_log_for_run",
        lambda *a, **k: {"total_passes": 10, "error_passes": 0, "error_ratio": 0.0},
    )
    fake_passes = [
        {"params": {"A": 10}, "metrics": {"net_profit": 200, "profit_factor": 1.6,
                                           "drawdown_pct": 5, "trades": 50}},
        {"params": {"A": 11}, "metrics": {"net_profit": 150, "profit_factor": 1.4,
                                           "drawdown_pct": 6, "trades": 40}},
    ]
    monkeypatch.setattr(
        "parsing.html_parser.parse_mt5_optimization_passes",
        lambda path: list(fake_passes),
    )
    monkeypatch.setattr(
        "parsing.html_parser.parse_mt5_html_report",
        lambda path: {"net_profit": 180, "profit_factor": 1.5, "drawdown_pct": 5.5,
                      "trades": 55},
    )

    def _fake_set(*args, **kwargs):
        set_path = args[-1]
        Path(set_path).parent.mkdir(parents=True, exist_ok=True)
        Path(set_path).write_text("A=10||5||1||15||Y\n", encoding="utf-16")
        return ["A"]

    monkeypatch.setattr("mt5.set_generator.generate_optimization_set", _fake_set)
    monkeypatch.setattr("mt5.set_generator.generate_wfa_train_set",
                        lambda strategy_cfg, candidate_params, set_path: _fake_set(set_path))
    monkeypatch.setattr("mt5.set_generator.generate_fixed_set",
                        lambda params, set_path: _fake_set(set_path))
    monkeypatch.setattr(
        "mt5.ini_generator.generate_ini",
        lambda job, ini_path, set_path, report_path, **kwargs: (
            Path(ini_path).parent.mkdir(parents=True, exist_ok=True),
            Path(ini_path).write_text("[Tester]\n", encoding="utf-16"),
            Path(ini_path),
        )[2],
    )
    monkeypatch.setattr(
        "wfa.window_generator.generate_wfa_windows",
        lambda *a, **kw: [{
            "cycle": 1, "train_start": "2024-01-01", "train_end": "2024-04-01",
            "test_start": "2024-04-01", "test_end": "2024-06-01",
        }],
    )

    tick_called: list[bool] = []

    def _must_not_run_tick(*args, **kwargs):
        tick_called.append(True)
        raise AssertionError("run_tick_validation must not run in tick_real_direct mode")

    monkeypatch.setattr(orchestrator_mod, "run_tick_validation", _must_not_run_tick)

    config = {
        "ea": "1_ea_vwaprvoltrend",
        "symbol": "EURUSD",
        "timeframe": "M15",
        "start_date": "2024-01-01",
        "end_date": "2025-01-01",
        "top_pct": 100,
        "max_tick_candidates": 2,
        "max_wfa_candidates": 1,
        "pipeline_mode": "tick_real_direct",
        "screening_model": "every_tick_real",
        "skip_tick_validation": True,
    }
    folder = ab_folder.new_test_folder(config)
    rc = orchestrator_mod.run_one_test(folder)

    assert rc == 0
    assert tick_called == []
    sel = json.loads((folder / "ohlc" / "selection_summary.json").read_text(encoding="utf-8"))
    assert sel.get("tick_validation_skipped") is True
    assert sel.get("pipeline_mode") == "tick_real_direct"
    assert (folder / "tick" / "direct_from_screening.json").is_file()
    assert (folder / "wfa_results.json").is_file()
    st = ab_status.read_status(folder)
    assert st["phase"] == "done"


# --- params editor --------------------------------------------------------


def test_load_params_for_ea_returns_list_form(tmp_path: Path, monkeypatch) -> None:
    """Both list and mapping YAML shapes should yield the same normalized list."""
    from autobacktests import params as sr_params

    list_yaml = tmp_path / "strategies" / "list_ea" / "config.yaml"
    list_yaml.parent.mkdir(parents=True)
    list_yaml.write_text(
        "strategy: {id: list_ea}\n"
        "parameters:\n"
        "  - name: A\n    type: int\n    value: 10\n    start: 5\n    step: 1\n    stop: 15\n    optimize: true\n"
        "  - name: B\n    type: bool\n    value: true\n",
        encoding="utf-8",
    )
    map_yaml = tmp_path / "strategies" / "map_ea" / "config.yaml"
    map_yaml.parent.mkdir(parents=True)
    map_yaml.write_text(
        "strategy: {id: map_ea}\n"
        "parameters:\n"
        "  A: {type: int, default: 10, start: 5, step: 1, stop: 15, optimize: true}\n"
        "  B: {type: bool, default: true}\n",
        encoding="utf-8",
    )
    monkeypatch.setattr("autobacktests.params.REPO_ROOT", tmp_path)

    list_params = sr_params.load_params_for_ea("list_ea")
    map_params = sr_params.load_params_for_ea("map_ea")
    assert len(list_params) == 2 and len(map_params) == 2
    assert [p["name"] for p in list_params] == ["A", "B"]
    assert [p["name"] for p in map_params] == ["A", "B"]
    # Both forms put the optimize flag on A only
    assert list_params[0]["optimize"] is True
    assert list_params[1]["optimize"] is False
    assert map_params[0]["optimize"] is True


def test_validate_params_catches_all_classic_mistakes() -> None:
    from autobacktests import params as sr_params
    errs = sr_params.validate_params([
        {"name": "", "type": "int", "value": 1},                       # empty name
        {"name": "X", "type": "bogus", "value": 1},                    # bad type
        {"name": "Y", "type": "int"},                                  # missing value
        {"name": "Z", "type": "string", "value": "s", "optimize": True},  # non-numeric opti
        {"name": "W", "type": "int", "value": 1, "optimize": True,     # start>=stop
         "start": 10, "stop": 5, "step": 1},
        {"name": "V", "type": "int", "value": 1, "optimize": True,     # step<=0
         "start": 1, "stop": 10, "step": 0},
        {"name": "U", "type": "int", "value": 1, "optimize": True,     # missing range
         "start": 1, "stop": 10},
        {"name": "X", "type": "int", "value": 2},                      # duplicate name
    ])
    msgs = "\n".join(errs)
    assert "Empty param name" in msgs
    assert "type 'bogus'" in msgs
    assert "Y: value is required" in msgs
    assert "non-numeric" not in msgs and "numeric type" in msgs  # Z
    assert "W: start (10.0) must be < stop (5.0)" in msgs
    assert "V: step (0.0) must be > 0" in msgs
    assert "U: optimize=true requires start, step, stop" in msgs
    assert "Duplicate param name: X" in msgs


def test_validate_params_accepts_clean_input() -> None:
    from autobacktests import params as sr_params
    assert sr_params.validate_params([
        {"name": "A", "type": "int", "value": 10, "optimize": True,
         "start": 5, "step": 1, "stop": 15},
        {"name": "B", "type": "bool", "value": True, "optimize": False},
    ]) == []


def test_normalize_override_bool_string_not_float() -> None:
    from autobacktests.params import _normalize_override_entry

    entry = _normalize_override_entry({
        "name": "UseInternalPrecisionTrend",
        "type": "float",
        "value": "true",
        "optimize": False,
        "source_type": "numeric",
    })
    assert entry is not None
    assert entry["type"] == "bool"
    assert entry["value"] is True


def test_merge_overrides_full_replace() -> None:
    from autobacktests import params as sr_params
    base = {
        "strategy": {"ea_name": "EA"},
        "parameters": [{"name": "A", "type": "int", "value": 1}],
    }
    overrides = [
        {"name": "A", "type": "int", "value": 99, "optimize": True,
         "start": 1, "step": 1, "stop": 100},
        {"name": "B", "type": "bool", "value": False},
    ]
    merged = sr_params.merge_overrides_into_strategy(base, overrides)
    assert merged["strategy"]["ea_name"] == "EA"  # preserved
    assert len(merged["parameters"]) == 2
    assert merged["parameters"][0]["name"] == "A"
    assert merged["parameters"][0]["value"] == 99
    assert merged["parameters"][0]["default"] == 99
    assert merged["parameters"][0]["optimize"] is True
    assert merged["parameters"][1]["name"] == "B"
    assert merged["parameters"][1]["optimize"] is False


def test_merge_overrides_fixes_enum_stored_as_bool(tmp_path: Path) -> None:
    from autobacktests import params as sr_params
    from mt5.set_generator import generate_optimization_set

    base = {"strategy": {"ea_name": "EA"}, "parameters": []}
    overrides = [
        {
            "name": "EntryTimeframe",
            "type": "bool",
            "value": "PERIOD_H1",
            "optimize": False,
            "source_type": "enum",
            "options": [{"value": "PERIOD_M5", "label": "M5"}, {"value": "PERIOD_H1", "label": "H1"}],
        },
    ]
    merged = sr_params.merge_overrides_into_strategy(base, overrides)
    assert merged["parameters"][0]["type"] == "enum"
    generate_optimization_set(merged, tmp_path / "p.set")
    content = (tmp_path / "p.set").read_text(encoding="utf-16").strip()
    assert content.splitlines()[0] == "EntryTimeframe=PERIOD_H1||0||0||49153||N"


def test_merge_overrides_coerces_string_optimize_ranges(tmp_path: Path) -> None:
    from autobacktests import params as sr_params
    from mt5.set_generator import generate_optimization_set

    base = {"strategy": {"ea_name": "EA"}, "parameters": []}
    overrides = [
        {
            "name": "RiskPct",
            "type": "float",
            "value": "0.6",
            "start": "0.3",
            "step": "0.06",
            "stop": "0.9",
            "optimize": True,
            "source_type": "numeric",
        },
    ]
    merged = sr_params.merge_overrides_into_strategy(base, overrides)
    generate_optimization_set(merged, tmp_path / "p.set")
    content = (tmp_path / "p.set").read_text(encoding="utf-16").strip()
    assert content.splitlines()[0] == "RiskPct=0.6||0.3||0.06||0.9||Y"


def test_merge_overrides_empty_returns_original() -> None:
    from autobacktests import params as sr_params
    base = {"strategy": {}, "parameters": [{"name": "A", "value": 1}]}
    assert sr_params.merge_overrides_into_strategy(base, None) == base
    assert sr_params.merge_overrides_into_strategy(base, []) == base


def test_build_full_candidate_params_merges_partial_ohlc(tmp_path: Path) -> None:
    from autobacktests import params as sr_params
    from mt5.set_generator import generate_fixed_set

    strategy_cfg = {
        "parameters": [
            {
                "name": "EntryTimeframe",
                "type": "enum",
                "value": "PERIOD_M5",
                "optimize": False,
            },
            {
                "name": "SessionStartHHMM",
                "type": "string",
                "value": "16:30",
                "optimize": False,
            },
            {
                "name": "FlatMinutesBeforeClose",
                "type": "int",
                "value": 10,
                "optimize": True,
                "start": 5,
                "step": 1,
                "stop": 15,
            },
            {
                "name": "RiskPerTradePct",
                "type": "float",
                "value": 0.6,
                "optimize": False,
            },
        ],
    }
    partial = {"FlatMinutesBeforeClose": "6"}

    full_specs, audit = sr_params.build_full_candidate_params(strategy_cfg, partial)

    assert len(full_specs) == 4
    assert audit["candidate_partial_count"] == 1
    assert audit["overridden_by_ohlc"] == ["FlatMinutesBeforeClose"]
    assert "EntryTimeframe" in audit["inherited_from_dashboard"]
    assert full_specs["EntryTimeframe"]["default"] == "PERIOD_M5"
    assert full_specs["FlatMinutesBeforeClose"]["default"] == 6

    generate_fixed_set(full_specs, tmp_path / "tick.set")
    lines = (tmp_path / "tick.set").read_text(encoding="utf-16").splitlines()
    names = [ln.split("=")[0] for ln in lines if "=" in ln]
    assert names == [
        "EntryTimeframe",
        "SessionStartHHMM",
        "FlatMinutesBeforeClose",
        "RiskPerTradePct",
    ]
    assert any(ln.startswith("EntryTimeframe=PERIOD_M5") for ln in lines)
    assert any(ln.startswith("FlatMinutesBeforeClose=6") for ln in lines)


def test_tick_validation_uses_full_parameter_set(tmp_path: Path, monkeypatch) -> None:
    captured: list[dict] = []

    def _capture_fixed_set(params, set_path):
        captured.append(dict(params))
        Path(set_path).parent.mkdir(parents=True, exist_ok=True)
        Path(set_path).write_text("FlatMinutesBeforeClose=6\n", encoding="utf-16")
        return list(params.keys())

    monkeypatch.setattr(
        "autobacktests.pipeline.tick.set_generator.generate_fixed_set",
        _capture_fixed_set,
    )
    monkeypatch.setattr(
        "autobacktests.pipeline.tick.launch_and_parse",
        lambda **kwargs: {
            "net_profit": 100,
            "profit_factor": 1.5,
            "drawdown_pct": 10,
            "trades": 50,
        },
    )

    strategy_cfg = {
        "strategy": {"ea_name": "EA.ex5"},
        "parameters": [
            {"name": "EntryTimeframe", "type": "enum", "value": "PERIOD_M5", "optimize": False},
            {"name": "FlatMinutesBeforeClose", "type": "int", "value": 10, "optimize": True},
        ],
    }
    config = {
        "ea": "ea",
        "symbol": "EURUSD",
        "timeframe": "H1",
        "start_date": "2024-01-01",
        "end_date": "2025-01-01",
    }
    folder = tmp_path / "run"
    folder.mkdir()
    (folder / "tick").mkdir()

    results = pipeline_tick.run_tick_validation(
        folder,
        config,
        [{"params": {"FlatMinutesBeforeClose": "6"}, "final_score": 0.9, "rank_ohlc": 1}],
        strategy_cfg=strategy_cfg,
        instance_path=tmp_path / "mt5",
        timeout=60,
    )

    assert len(captured) == 1
    assert set(captured[0]) == {"EntryTimeframe", "FlatMinutesBeforeClose"}
    assert captured[0]["EntryTimeframe"]["default"] == "PERIOD_M5"
    assert captured[0]["FlatMinutesBeforeClose"]["default"] == 6
    assert results[0].params["EntryTimeframe"] == "PERIOD_M5"
    assert (folder / "tick" / "candidate_01" / "params_partial.json").is_file()
    assert (folder / "tick" / "candidate_01" / "params_audit.json").is_file()
    audit = json.loads((folder / "tick" / "candidate_01" / "params_audit.json").read_text())
    assert audit["total_params"] == 2
    assert audit["overridden_by_ohlc"] == ["FlatMinutesBeforeClose"]


def test_save_params_to_yaml_preserves_other_sections(tmp_path, monkeypatch) -> None:
    """Saving params must not nuke the strategy/universe/tester sections."""
    from autobacktests import params as sr_params

    yaml_path = tmp_path / "strategies" / "ea1" / "config.yaml"
    yaml_path.parent.mkdir(parents=True)
    yaml_path.write_text(
        "strategy:\n  id: ea1\n  ea_name: MyEA\n"
        "universe:\n  symbols: [EURUSD]\n  timeframes: [H1]\n"
        "tester:\n  model: 1\n  deposit: 10000\n"
        "parameters:\n"
        "  - name: A\n    type: int\n    value: 10\n    optimize: false\n",
        encoding="utf-8",
    )
    monkeypatch.setattr("autobacktests.params.REPO_ROOT", tmp_path)

    sr_params.save_params_to_yaml("ea1", [
        {"name": "A", "type": "int", "value": 20, "optimize": True,
         "start": 5, "step": 1, "stop": 30},
        {"name": "B", "type": "float", "value": 0.5, "optimize": False},
    ])
    import yaml as _yaml
    written = _yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
    assert written["strategy"]["ea_name"] == "MyEA"        # preserved
    assert written["universe"]["symbols"] == ["EURUSD"]    # preserved
    assert written["tester"]["model"] == 1                 # preserved
    assert len(written["parameters"]) == 2
    assert written["parameters"][0]["value"] == 20
    assert written["parameters"][0]["start"] == 5


def test_save_params_to_yaml_refuses_invalid(tmp_path, monkeypatch) -> None:
    from autobacktests import params as sr_params
    yaml_path = tmp_path / "strategies" / "ea1" / "config.yaml"
    yaml_path.parent.mkdir(parents=True)
    yaml_path.write_text(
        "strategy: {id: ea1}\nparameters: []\n", encoding="utf-8",
    )
    monkeypatch.setattr("autobacktests.params.REPO_ROOT", tmp_path)

    from utils.exceptions import ConfigError
    with pytest.raises(ConfigError, match="invalid params"):
        sr_params.save_params_to_yaml("ea1", [
            {"name": "X", "type": "int", "value": 1, "optimize": True,
             "start": 10, "stop": 5, "step": 1},  # start >= stop
        ])


def test_new_test_folder_accepts_param_overrides(tmp_tests_root: Path) -> None:
    cfg = _minimal_config()
    cfg["param_overrides"] = [
        {"name": "A", "type": "int", "value": 10, "optimize": True,
         "start": 5, "step": 1, "stop": 15},
    ]
    folder = ab_folder.new_test_folder(cfg)
    saved = json.loads((folder / "config.json").read_text(encoding="utf-8"))
    assert saved["param_overrides"][0]["name"] == "A"


def test_new_test_folder_rejects_non_list_overrides(tmp_tests_root: Path) -> None:
    cfg = _minimal_config()
    cfg["param_overrides"] = {"not": "a list"}
    with pytest.raises(ValueError, match="param_overrides"):
        ab_folder.new_test_folder(cfg)


# --- error_diagnosis -------------------------------------------------------


def test_parse_mt5_runtime_error_full_format() -> None:
    """The most common form: 'critical runtime error N in FUNCTION ...'."""
    from autobacktests.error_diagnosis import parse_mt5_error
    msg = (
        "critical runtime error 502 in OnInit function (array out of range, "
        "module Experts\\1-EA_VwapRvolTrend.ex5, file CRegime.mqh, "
        "line 26, col 18)"
    )
    p = parse_mt5_error(msg)
    assert p["kind"] == "runtime_error"
    assert p["code"] == 502
    assert p["function"] == "OnInit"
    assert p["summary"] == "array out of range"
    assert p["module"] == "Experts\\1-EA_VwapRvolTrend.ex5"
    assert p["file"] == "CRegime.mqh"
    assert p["line"] == 26
    assert p["col"] == 18


def test_parse_mt5_runtime_error_minimal_format() -> None:
    """Some MT5 builds emit a shorter form without function/file context."""
    from autobacktests.error_diagnosis import parse_mt5_error
    p = parse_mt5_error("runtime error 4101 (invalid trade volume)")
    assert p["kind"] == "runtime_error"
    assert p["code"] == 4101
    assert p["summary"] == "invalid trade volume"
    assert p["function"] is None
    assert p["file"] is None


def test_parse_oninit_nonzero() -> None:
    from autobacktests.error_diagnosis import parse_mt5_error
    p = parse_mt5_error("OnInit returned non-zero code 1")
    assert p["kind"] == "oninit_nonzero"
    assert p["retcode"] == 1
    assert p["function"] == "OnInit"


def test_parse_unknown_returns_unknown_kind() -> None:
    from autobacktests.error_diagnosis import parse_mt5_error
    p = parse_mt5_error("some random unparseable text")
    assert p["kind"] == "unknown"
    assert p["raw"] == "some random unparseable text"


def test_parse_empty_returns_unknown() -> None:
    from autobacktests.error_diagnosis import parse_mt5_error
    p = parse_mt5_error(None)
    assert p["kind"] == "unknown"
    p = parse_mt5_error("")
    assert p["kind"] == "unknown"


def test_suggest_fixes_for_known_code() -> None:
    from autobacktests.error_diagnosis import parse_mt5_error, suggest_fixes
    p = parse_mt5_error("critical runtime error 502 in OnInit function (array out of range)")
    fix = suggest_fixes(p)
    assert "Array out of range" in fix["title"]
    assert any("history" in s.lower() or "warm up" in s.lower() for s in fix["likely"])
    assert len(fix["actions"]) >= 2
    assert "mql5.com" in fix["doc_url"]


def test_suggest_fixes_for_oninit_nonzero_offers_whitelist_hint() -> None:
    from autobacktests.error_diagnosis import parse_mt5_error, suggest_fixes
    p = parse_mt5_error("OnInit returned non-zero code 1")
    fix = suggest_fixes(p)
    # Should mention the whitelist param pattern (Symboles_Tradables etc.)
    combined = " ".join(fix["likely"] + fix["actions"]).lower()
    assert "whitelist" in combined or "tradab" in combined


def test_suggest_fixes_for_unknown_code_falls_back_gracefully() -> None:
    from autobacktests.error_diagnosis import parse_mt5_error, suggest_fixes
    p = parse_mt5_error("runtime error 9999 (mystery)")
    fix = suggest_fixes(p)
    assert "9999" in fix["title"]
    assert "mql5.com" in fix["doc_url"]


def test_has_known_diagnosis_flags_correctly() -> None:
    from autobacktests.error_diagnosis import has_known_diagnosis, parse_mt5_error
    assert has_known_diagnosis(parse_mt5_error(
        "critical runtime error 502 in OnInit function (array out of range)"
    )) is True
    assert has_known_diagnosis(parse_mt5_error("OnInit returned non-zero code 1")) is True
    assert has_known_diagnosis(parse_mt5_error("runtime error 9999 (mystery)")) is False
    assert has_known_diagnosis(parse_mt5_error(None)) is False


# --- log_scanner.tail_tester_log ------------------------------------------


def test_tail_tester_log_returns_last_n_lines(tmp_path: Path) -> None:
    from mt5.log_scanner import tail_tester_log
    import codecs
    instance = tmp_path / "mt5_x"
    logs = instance / "Tester" / "Logs"
    logs.mkdir(parents=True)
    lines = [f"line {i}" for i in range(200)]
    text = "\n".join(lines)
    (logs / "20260526.log").write_bytes(
        codecs.BOM_UTF16_LE + text.encode("utf-16-le")
    )
    out = tail_tester_log(instance, lines=10)
    out_lines = out.splitlines()
    assert len(out_lines) == 10
    assert "line 199" in out_lines[-1]
    assert "line 190" in out_lines[0]


def test_tail_tester_log_returns_empty_when_no_logs(tmp_path: Path) -> None:
    from mt5.log_scanner import tail_tester_log
    out = tail_tester_log(tmp_path / "nope")
    assert out == ""


# --- WFA window pre-flight ------------------------------------------------


def test_check_wfa_window_fits_when_period_long_enough() -> None:
    """3 years vs 240d requirement → easy fit."""
    from autobacktests.pipeline import check_wfa_window_fits
    fits, info = check_wfa_window_fits(
        "2024-01-01", "2026-12-31",
        wfa_cfg={"window": {"in_sample_days": 180, "out_of_sample_days": 60,
                             "step_days": 60}},
    )
    assert fits is True
    assert info["available_days"] >= info["required_days"]
    assert info["shortfall_days"] == 0
    assert info["required_days"] == 240


def test_check_wfa_window_rejects_short_period() -> None:
    """The user's bug: Jan→May (143d) with default 240d window."""
    from autobacktests.pipeline import check_wfa_window_fits
    fits, info = check_wfa_window_fits(
        "2026-01-01", "2026-05-23",
        wfa_cfg={"window": {"in_sample_days": 180, "out_of_sample_days": 60,
                             "step_days": 60}},
    )
    assert fits is False
    assert info["available_days"] == 142
    assert info["required_days"] == 240
    assert info["shortfall_days"] == 98


def test_check_wfa_window_handles_invalid_dates() -> None:
    """Garbage dates → available_days=0 (and reported as not fitting)."""
    from autobacktests.pipeline import check_wfa_window_fits
    fits, info = check_wfa_window_fits("garbage", "also garbage",
                                       wfa_cfg={"window": {}})
    assert fits is False
    assert info["available_days"] == 0


def test_check_wfa_window_falls_back_to_defaults_when_no_cfg() -> None:
    """No wfa_cfg → defaults (180/60/60), still works."""
    from autobacktests.pipeline import check_wfa_window_fits
    fits, info = check_wfa_window_fits("2020-01-01", "2025-01-01")
    assert info["train_days"] >= 1
    assert info["test_days"] >= 1


def test_check_wfa_window_accepts_train_days_alias() -> None:
    """`train_days`/`test_days` keys must work alongside `in_sample_days` etc."""
    from autobacktests.pipeline import check_wfa_window_fits
    _, info = check_wfa_window_fits(
        "2024-01-01", "2025-01-01",
        wfa_cfg={"window": {"train_days": 100, "test_days": 30, "step_days": 30}},
    )
    assert info["train_days"] == 100
    assert info["test_days"] == 30


def test_effective_wfa_config_overrides_per_test_window() -> None:
    from autobacktests.pipeline import check_wfa_window_fits, effective_wfa_config

    cfg = {
        "wfa_train_days": 30,
        "wfa_test_days": 28,
    }
    wfa_cfg = effective_wfa_config(cfg, base_cfg={"window": {"in_sample_days": 30, "out_of_sample_days": 30}})
    window = wfa_cfg["window"]
    assert window["in_sample_days"] == 30
    assert window["out_of_sample_days"] == 28
    assert window["step_days"] == 28
    fits, info = check_wfa_window_fits("2024-01-01", "2024-02-28", wfa_cfg=wfa_cfg)
    assert fits is True
    assert info["available_days"] == 58
    assert info["required_days"] == 58


def _stub_orchestrator_basics(tmp_path: Path, monkeypatch) -> None:
    fake_instance = tmp_path / "fake_mt5"
    fake_instance.mkdir()
    (fake_instance / "terminal64.exe").write_bytes(b"fake terminal")
    experts = fake_instance / "MQL5" / "Experts"
    experts.mkdir(parents=True)
    (experts / "x.ex5").write_bytes(b"fake expert")
    _install_fake_baseline(monkeypatch)
    monkeypatch.setattr(
        orchestrator_mod, "_pick_mt5_instance", lambda config: (fake_instance, "mt5_01")
    )
    fake_yaml = tmp_path / "strategy.yaml"
    fake_yaml.write_text(
        "strategy:\n  id: s\n  ea_name: x\ntester:\n  model: 1\nparameters: []\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(orchestrator_mod, "_resolve_strategy_cfg_path", lambda ea: fake_yaml)


def test_run_one_test_baseline_failure_stops_before_optimization(
    tmp_tests_root: Path,
    tmp_path: Path,
    monkeypatch,
) -> None:
    """A failed mandatory baseline must fail closed before OHLC optimization."""
    from utils.exceptions import MT5ExecutionError

    _stub_orchestrator_basics(tmp_path, monkeypatch)
    ohlc_called = False

    def _reject_baseline(*args, **kwargs):
        raise MT5ExecutionError(
            "baseline rejected: report does not prove 100% real-tick history"
        )

    def _unexpected_ohlc(*args, **kwargs):
        nonlocal ohlc_called
        ohlc_called = True
        raise AssertionError("OHLC optimization must not run after baseline failure")

    monkeypatch.setattr(orchestrator_mod, "run_baseline_phase", _reject_baseline)
    monkeypatch.setattr(orchestrator_mod, "run_ohlc_phase", _unexpected_ohlc)

    folder = ab_folder.new_test_folder(_minimal_config())
    rc = orchestrator_mod.run_one_test(folder)

    assert rc == 0
    assert ohlc_called is False
    status = ab_status.read_status(folder)
    assert status["phase"] == "done"
    assert status["outcome"] == "error"
    manifest = json.loads(
        (folder / "provenance.json").read_text(encoding="utf-8")
    )
    assert manifest["baseline"]["status"] == "failed"
    assert manifest["execution"]["baseline_gate_passed"] is False
    assert manifest["execution"]["execution_authorized"] is False


def test_run_one_test_selection_failure_empty_ohlc_passes(
    tmp_tests_root: Path, tmp_path: Path, monkeypatch
) -> None:
    """0 scored passes → done with warnings and selection_summary.json."""
    from autobacktests.models import OhlcResult

    _stub_orchestrator_basics(tmp_path, monkeypatch)

    def _empty_ohlc(folder, config, **kw):
        ohlc_dir = folder / "ohlc"
        ohlc_dir.mkdir(parents=True, exist_ok=True)
        report = ohlc_dir / "report.html"
        report.write_text("<html></html>", encoding="utf-8")
        log_path = ohlc_dir / "tester.log"
        log_path.write_text("", encoding="utf-8")
        return OhlcResult(passes=[], report_path=report, mt5_log=log_path)

    monkeypatch.setattr("autobacktests.orchestrator.run_ohlc_phase", _empty_ohlc)

    folder = ab_folder.new_test_folder(_minimal_config())
    rc = orchestrator_mod.run_one_test(folder)
    assert rc == 0
    st = ab_status.read_status(folder)
    assert st["phase"] == "done"
    assert st.get("degraded") is True
    assert any("0 OHLC" in w for w in (st.get("warnings") or []))
    summary_path = folder / "ohlc" / "selection_summary.json"
    assert summary_path.is_file()
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    assert summary["total_passes"] == 0
    assert summary["selected_count"] == 0
    assert (folder / "report.json").is_file()
    assert (folder / "results.xlsx").is_file()


def test_run_one_test_selection_failure_all_filtered_no_fallback(
    tmp_tests_root: Path, tmp_path: Path, monkeypatch
) -> None:
    """Passes exist but none selected when fallback is disabled."""
    from autobacktests.models import OhlcResult, ScoredPass

    _stub_orchestrator_basics(tmp_path, monkeypatch)

    def _filtered_only_ohlc(folder, config, **kw):
        ohlc_dir = folder / "ohlc"
        ohlc_dir.mkdir(parents=True, exist_ok=True)
        report = ohlc_dir / "report.html"
        report.write_text("<html></html>", encoding="utf-8")
        log_path = ohlc_dir / "tester.log"
        log_path.write_text("", encoding="utf-8")
        passes = [
            ScoredPass(
                params={"A": i},
                metrics={"net_profit": 10, "trades": 5},
                final_score=0.9 - i * 0.01,
                passed_filters=0,
                filter_reasons=[f"min_trades: {i} < 20"],
            )
            for i in range(10)
        ]
        return OhlcResult(passes=passes, report_path=report, mt5_log=log_path)

    monkeypatch.setattr("autobacktests.orchestrator.run_ohlc_phase", _filtered_only_ohlc)

    cfg = _minimal_config()
    cfg["fallback_if_empty"] = False
    cfg["top_pct"] = 100
    folder = ab_folder.new_test_folder(cfg)
    rc = orchestrator_mod.run_one_test(folder)
    assert rc == 0
    st = ab_status.read_status(folder)
    assert st["phase"] == "done"
    assert st.get("degraded") is True
    joined = " ".join(st.get("warnings") or [])
    assert "10 passes scored" in joined
    assert "0 passed filters" in joined
    summary = json.loads((folder / "ohlc" / "selection_summary.json").read_text(encoding="utf-8"))
    assert summary["total_passes"] == 10
    assert summary["passed_filters"] == 0
    assert (folder / "report.json").is_file()


def test_run_one_test_zero_wfa_candidates_completes(
    tmp_tests_root: Path, tmp_path: Path, monkeypatch
) -> None:
    """Tick survivors exist but none eligible for WFA → done, WFA skipped."""
    from autobacktests.models import OhlcResult, ScoredPass, TickResult

    _stub_orchestrator_basics(tmp_path, monkeypatch)

    def _ohlc_with_passes(folder, config, **kw):
        ohlc_dir = folder / "ohlc"
        ohlc_dir.mkdir(parents=True, exist_ok=True)
        report = ohlc_dir / "report.html"
        report.write_text("<html></html>", encoding="utf-8")
        log_path = ohlc_dir / "tester.log"
        log_path.write_text("", encoding="utf-8")
        passes = [
            ScoredPass(
                params={"A": i},
                metrics={"net_profit": 10, "trades": 20},
                final_score=0.9 - i * 0.01,
                passed_filters=1,
                filter_reasons=[],
            )
            for i in range(3)
        ]
        return OhlcResult(passes=passes, report_path=report, mt5_log=log_path)

    def _tick_with_score(folder, config, top_ohlc, **kw):
        return [
            TickResult(
                candidate_id=i + 1,
                rank_ohlc=i + 1,
                params={"A": i},
                metrics={"net_profit": 1, "trades": 5},
                final_score_ohlc=0.5,
                final_score_tick=0.4,
                passed_filters=0,
                error="",
            )
            for i in range(len(top_ohlc))
        ]

    monkeypatch.setattr("autobacktests.orchestrator.run_ohlc_phase", _ohlc_with_passes)
    monkeypatch.setattr("autobacktests.orchestrator.run_tick_validation", _tick_with_score)
    monkeypatch.setattr("autobacktests.orchestrator.select_top_for_wfa", lambda *a, **kw: [])

    folder = ab_folder.new_test_folder(_minimal_config())
    rc = orchestrator_mod.run_one_test(folder)
    assert rc == 0
    st = ab_status.read_status(folder)
    assert st["phase"] == "done"
    assert st.get("degraded") is True
    assert any("WFA" in w for w in (st.get("warnings") or []))
    report = json.loads((folder / "report.json").read_text(encoding="utf-8"))
    assert report["verdict"] == "INCONCLUSIVE"
    assert (folder / "results.xlsx").is_file()
    assert (folder / "results.pptx").is_file()
    wfa_payload = json.loads((folder / "wfa_results.json").read_text(encoding="utf-8"))
    assert wfa_payload.get("candidates") == []


def test_runner_preflights_wfa_window_before_mt5(
    tmp_tests_root: Path, tmp_path: Path, monkeypatch
) -> None:
    """Short date range → run completes with WFA skipped and warning."""
    from autobacktests import orchestrator as orchestrator_mod
    from autobacktests.models import OhlcResult, ScoredPass

    fake_instance = tmp_path / "fake_mt5"; fake_instance.mkdir()
    (fake_instance / "terminal64.exe").write_bytes(b"fake terminal")
    experts = fake_instance / "MQL5" / "Experts"
    experts.mkdir(parents=True)
    (experts / "x.ex5").write_bytes(b"fake expert")
    _install_fake_baseline(monkeypatch)
    monkeypatch.setattr(
        orchestrator_mod, "_pick_mt5_instance", lambda config: (fake_instance, "mt5_01")
    )
    fake_yaml = tmp_path / "strategy.yaml"
    fake_yaml.write_text(
        "strategy: {id: s, ea_name: x}\ntester: {model: 1}\nparameters: []\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(orchestrator_mod, "_resolve_strategy_cfg_path",
                        lambda ea: fake_yaml)

    def _minimal_ohlc(folder, config, **kw):
        ohlc_dir = folder / "ohlc"
        ohlc_dir.mkdir(parents=True, exist_ok=True)
        report = ohlc_dir / "report.html"
        report.write_text("<html></html>", encoding="utf-8")
        log_path = ohlc_dir / "tester.log"
        log_path.write_text("", encoding="utf-8")
        passes = [
            ScoredPass(
                params={"A": 1},
                metrics={"net_profit": 10, "trades": 20},
                final_score=0.8,
                passed_filters=1,
                filter_reasons=[],
            )
        ]
        return OhlcResult(passes=passes, report_path=report, mt5_log=log_path)

    monkeypatch.setattr("autobacktests.orchestrator.run_ohlc_phase", _minimal_ohlc)
    monkeypatch.setattr("autobacktests.orchestrator.run_tick_validation", lambda *a, **kw: [])
    monkeypatch.setattr("autobacktests.orchestrator.run_wfa_phase", lambda *a, **kw: [])

    cfg = _minimal_config()
    cfg["start_date"] = "2026-01-01"
    cfg["end_date"] = "2026-02-01"
    folder = ab_folder.new_test_folder(cfg)
    rc = orchestrator_mod.run_one_test(folder)

    assert rc == 0
    st = ab_status.read_status(folder)
    assert st["phase"] == "done"
    assert st.get("degraded") is True
    assert any("Date range too short" in w for w in (st.get("warnings") or []))
    assert not ab_status.LOCK_FILE.exists()


def test_run_one_test_handles_cancel_between_phases(
    tmp_tests_root: Path, tmp_path: Path, monkeypatch
) -> None:
    """If cancel.flag is written, the runner should stop with phase=cancelled."""
    from autobacktests import orchestrator as orchestrator_mod

    # Make the OHLC phase set the cancel flag mid-way (after it returns)
    def _fake_ohlc_phase(folder, config, **kw):
        # Pretend opti ran and produced 1 pass, but request cancel immediately
        ab_status.request_cancel(folder)
        return [{"params": {"A": 10}, "metrics": {"net_profit": 100},
                 "final_score": 0.5, "passed_filters": 1, "filter_reasons": []}]
    monkeypatch.setattr("autobacktests.orchestrator.run_ohlc_phase", _fake_ohlc_phase)

    fake_instance = tmp_path / "fake_mt5"; fake_instance.mkdir()
    (fake_instance / "terminal64.exe").write_bytes(b"fake terminal")
    experts = fake_instance / "MQL5" / "Experts"
    experts.mkdir(parents=True)
    (experts / "x.ex5").write_bytes(b"fake expert")
    _install_fake_baseline(monkeypatch)
    monkeypatch.setattr(
        orchestrator_mod, "_pick_mt5_instance", lambda config: (fake_instance, "mt5_01")
    )
    fake_strategy_yaml = tmp_path / "strategy.yaml"
    fake_strategy_yaml.write_text(
        "strategy:\n  id: s\n  ea_name: x\ntester:\n  model: 1\nparameters: []\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(orchestrator_mod, "_resolve_strategy_cfg_path",
                        lambda ea: fake_strategy_yaml)

    folder = ab_folder.new_test_folder(_minimal_config())
    rc = orchestrator_mod.run_one_test(folder)
    assert rc == 4
    st = ab_status.read_status(folder)
    assert st["phase"] == "cancelled"
    assert not ab_status.LOCK_FILE.exists()
    # cancel.flag wiped by the cancel handler
    assert not (folder / "cancel.flag").exists()


# --- run_report.py -----------------------------------------------------------


def _minimal_run_folder(tmp_path: Path, *, passed_wfa: int = 0) -> Path:
    folder = tmp_path / "test_run_report"
    folder.mkdir()
    config = {
        "run_id": folder.name,
        "ea": "example_strategy",
        "symbol": "EURUSD",
        "timeframe": "H1",
        "start_date": "2024-01-01",
        "end_date": "2025-01-01",
        "top_pct": 1.0,
        "wfa_pct": 30.0,
        "wfa_train_days": 30,
        "wfa_test_days": 30,
        "max_tick_candidates": 10,
    }
    (folder / "config.json").write_text(json.dumps(config), encoding="utf-8")
    (folder / "ohlc").mkdir()
    (folder / "ohlc" / "selection_summary.json").write_text(
        json.dumps({"total_passes": 100, "passed_filters": 80, "selected_count": 5}),
        encoding="utf-8",
    )
    wfa = {
        "candidates": [
            {
                "candidate_id": 1,
                "params": {"ma_period": 20},
                "final_score_tick": 0.4,
                "cycles": [{"cycle": 1, "params": {"ma_period": 20}}],
                "summary": {
                    "final_wfa_score": 0.1,
                    "passed_wfa": passed_wfa,
                    "total_oos_profit": -10,
                    "win_cycle_ratio": 0.4,
                    "max_oos_drawdown_pct": 5,
                },
                "summary_reasons": ["total_oos_profit <= 0"],
            },
        ],
    }
    (folder / "wfa_results.json").write_text(json.dumps(wfa), encoding="utf-8")
    ab_status.write_status(folder, phase="done", progress_pct=100)
    return folder


def test_build_test_report_from_wfa_results(tmp_path: Path) -> None:
    folder = _minimal_run_folder(tmp_path, passed_wfa=0)
    report = run_report.build_test_report(folder)
    assert report["status"] == "ready"
    assert report["verdict"] == "FAIL"
    assert report["decision_fr"] == "À rejeter"
    assert len(report["sections"]) == 5
    assert report["conclusion_fr"]
    assert report["conclusion_en"]
    assert report["action_recommended_fr"]
    assert report["copy_params"]["audit_only"] is True
    assert "total_oos_profit <= 0" in report["reasons"][0]
    assert report["reasons_translated_fr"]


def test_persist_test_report_writes_json(tmp_path: Path) -> None:
    folder = _minimal_run_folder(tmp_path, passed_wfa=1)
    path = run_report.persist_test_report(folder)
    assert path.name == "report.json"
    cached = run_report.load_cached_report(folder)
    assert cached is not None
    assert cached["verdict"] == "PASS"


def test_load_params_prefers_mq5_over_set(tmp_path: Path) -> None:
    from autobacktests.ea_import import _load_params_for_ex5

    folder = tmp_path / "Experts"
    folder.mkdir()
    ex5 = folder / "MyEA.ex5"
    ex5.write_bytes(b"x")
    mq5 = folder / "MyEA.mq5"
    mq5.write_text(
        """
        enum TF_Trading { PERIOD_H1, PERIOD_M15 };
        input TF_Trading TF = PERIOD_M15;
        """,
        encoding="utf-8",
    )
    set_file = folder / "MyEA.set"
    set_file.write_text("TF=PERIOD_H1\n", encoding="utf-8")

    params, source, _ = _load_params_for_ex5(ex5, folder, recursive=False)
    assert source == "mq5+set"
    by_name = {p["name"]: p for p in params}
    assert by_name["TF"]["type"] == "enum"
    assert len(by_name["TF"]["options"]) == 2
    assert by_name["TF"]["value"] == "PERIOD_H1"


def test_refresh_params_from_mq5_preserves_valid_value(
    tmp_path: Path, monkeypatch,
) -> None:
    from autobacktests import ea_import
    from autobacktests.params import load_params_for_ea, save_params_to_yaml

    monkeypatch.setattr(ea_import, "REPO_ROOT", tmp_path)
    monkeypatch.setattr("autobacktests.params.REPO_ROOT", tmp_path)
    monkeypatch.setattr("utils.config_loader.REPO_ROOT", tmp_path)

    strat_dir = tmp_path / "strategies" / "refresh_ea"
    strat_dir.mkdir(parents=True)
    mq5 = tmp_path / "refresh_ea.mq5"
    mq5.write_text(
        """
        enum Mode { ALPHA, BETA };
        input Mode P = ALPHA;
        """,
        encoding="utf-8",
    )
    ex5 = tmp_path / "refresh_ea.ex5"
    ex5.write_bytes(b"x")
    (strat_dir / "config.yaml").write_text(
        f"""
strategy:
  id: refresh_ea
  ea_path: {ex5.as_posix()}
parameters:
  - name: P
    type: string
    value: BETA
    optimize: false
""",
        encoding="utf-8",
    )

    result = ea_import.refresh_params_from_mq5("refresh_ea", str(mq5))
    assert result["enum_count"] == 1
    loaded = load_params_for_ea("refresh_ea")
    assert loaded[0]["type"] == "enum"
    assert loaded[0]["value"] == "BETA"
    assert len(loaded[0]["options"]) == 2


def test_parse_mq5_enums_and_inputs(tmp_path: Path) -> None:
    from autobacktests.ea_import import parse_mq5_inputs

    mq5 = tmp_path / "sample.mq5"
    mq5.write_text(
        """
        enum MacroMode {
          MACRO_DXY_INVERSE,
          MACRO_RISK_ON = 1
        };
        input MacroMode Macro_Mode_Actif = MACRO_DXY_INVERSE;
        input string VWAP_Mode = "VWAP_MODE_DAILY";
        input bool UseNews = true;
        input int ATR_Periode = 16;
        """,
        encoding="utf-8",
    )
    params = parse_mq5_inputs(str(mq5))
    by_name = {p["name"]: p for p in params}
    assert by_name["Macro_Mode_Actif"]["type"] == "enum"
    assert by_name["Macro_Mode_Actif"]["source_type"] == "enum"
    assert len(by_name["Macro_Mode_Actif"]["options"]) == 2
    assert by_name["VWAP_Mode"]["type"] == "string"
    assert by_name["UseNews"]["type"] == "bool"
    assert by_name["ATR_Periode"]["type"] == "int"


def test_coerce_entry_enum_ignores_stale_source_type_text(
    tmp_path: Path, monkeypatch,
) -> None:
    from autobacktests.params import load_params_for_ea

    monkeypatch.setattr("autobacktests.params.REPO_ROOT", tmp_path)
    monkeypatch.setattr("utils.config_loader.REPO_ROOT", tmp_path)

    strat_dir = tmp_path / "strategies" / "stale_enum"
    strat_dir.mkdir(parents=True)
    (strat_dir / "config.yaml").write_text(
        """
strategy:
  id: stale_enum
parameters:
  - name: Mode
    type: enum
    source_type: text
    value: ALPHA
    options:
      - value: ALPHA
        label: ALPHA
      - value: BETA
        label: BETA
    optimize: false
""",
        encoding="utf-8",
    )
    loaded = load_params_for_ea("stale_enum")
    assert loaded[0]["source_type"] == "enum"
    assert len(loaded[0]["options"]) == 2


def test_validate_enum_requires_options() -> None:
    from autobacktests.params import validate_params

    errors = validate_params([{
        "name": "X",
        "type": "enum",
        "value": "A",
        "optimize": False,
    }])
    assert any("options" in e for e in errors)


def test_save_params_preserves_enum_options(tmp_path: Path, monkeypatch) -> None:
    from autobacktests.params import load_params_for_ea, save_params_to_yaml

    strat_dir = tmp_path / "strategies" / "enum_ea"
    strat_dir.mkdir(parents=True)
    cfg = {
        "strategy": {"id": "enum_ea", "ea_name": "x.ex5"},
        "parameters": [],
    }
    (strat_dir / "config.yaml").write_text(
        "strategy:\n  id: enum_ea\nparameters: []\n", encoding="utf-8"
    )
    monkeypatch.setattr(
        "autobacktests.params.REPO_ROOT", tmp_path,
    )
    monkeypatch.setattr(
        "utils.config_loader.REPO_ROOT", tmp_path,
    )

    params = [{
        "name": "Macro_Mode_Actif",
        "type": "enum",
        "value": "MACRO_DXY_INVERSE",
        "optimize": False,
        "source_type": "enum",
        "options": [
            {"value": "MACRO_DXY_INVERSE", "label": "MACRO_DXY_INVERSE"},
            {"value": "MACRO_RISK_ON", "label": "MACRO_RISK_ON"},
        ],
    }]
    save_params_to_yaml("enum_ea", params)
    loaded = load_params_for_ea("enum_ea")
    assert loaded[0]["options"][0]["value"] == "MACRO_DXY_INVERSE"


def test_save_params_keeps_ranges_when_optimize_false(
    tmp_path: Path, monkeypatch,
) -> None:
    from autobacktests.params import load_params_for_ea, save_params_to_yaml
    import yaml

    monkeypatch.setattr("autobacktests.params.REPO_ROOT", tmp_path)
    monkeypatch.setattr("utils.config_loader.REPO_ROOT", tmp_path)

    strat_dir = tmp_path / "strategies" / "range_ea"
    strat_dir.mkdir(parents=True)
    (strat_dir / "config.yaml").write_text(
        "strategy:\n  id: range_ea\nparameters: []\n", encoding="utf-8"
    )

    save_params_to_yaml("range_ea", [{
        "name": "Lots",
        "type": "float",
        "value": 0.2,
        "start": 0.1,
        "step": 0.05,
        "stop": 0.5,
        "optimize": False,
    }])
    cfg = yaml.safe_load((strat_dir / "config.yaml").read_text(encoding="utf-8"))
    row = cfg["parameters"][0]
    assert row["value"] == 0.2
    assert row["start"] == 0.1
    assert row["stop"] == 0.5
    loaded = load_params_for_ea("range_ea")
    assert loaded[0]["start"] == 0.1
