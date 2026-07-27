"""Task queue tests."""

from __future__ import annotations

from pathlib import Path
from threading import Barrier, Thread

import pytest

from autobacktests import folder as ab_folder
from autobacktests import queue as ab_queue
from autobacktests import status as ab_status


@pytest.fixture
def tmp_tests_root(tmp_path, monkeypatch):
    root = tmp_path / "test_runs"
    root.mkdir()
    monkeypatch.setattr(ab_folder, "TESTS_ROOT", root)
    monkeypatch.setattr(ab_status, "TESTS_ROOT", root)
    monkeypatch.setattr(ab_status, "LOCKS_DIR", root / ".locks")
    monkeypatch.setattr(ab_queue, "enabled_instances", lambda: [{"id": "mt5_01", "enabled": True}])
    return root


def test_new_test_folder_is_queued(tmp_tests_root: Path) -> None:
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
    st = ab_status.read_status(folder)
    assert st["phase"] == "queued"


def test_list_queued_runs(tmp_tests_root: Path) -> None:
    ab_folder.new_test_folder({
        "ea": "example_strategy",
        "symbol": "EURUSD",
        "timeframe": "H1",
        "start_date": "2024-01-01",
        "end_date": "2025-01-01",
        "top_pct": 1,
        "max_tick_candidates": 3,
        "max_wfa_candidates": 2,
    })
    assert len(ab_queue.list_queued_runs()) == 1


def test_list_queued_excludes_dispatching(tmp_tests_root: Path) -> None:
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
    ab_status.write_status(folder, phase="dispatching", spawn_pid=99999)
    assert ab_queue.list_queued_runs() == []


def test_dispatch_once_not_twice_same_run(tmp_tests_root: Path, monkeypatch) -> None:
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
    calls: list[Path] = []

    def _fake_spawn(f: Path) -> int:
        calls.append(f)
        ab_status.write_status(f, phase="dispatching", spawn_pid=424242)
        return 424242

    monkeypatch.setattr(ab_queue, "spawn_runner", _fake_spawn)
    monkeypatch.setattr("psutil.pid_exists", lambda pid: pid == 424242)
    first = ab_queue.dispatch_once()
    second = ab_queue.dispatch_once()
    assert len(first) == 1
    assert second == []
    assert len(calls) == 1


def test_dispatch_once_concurrent_threads(tmp_tests_root: Path, monkeypatch) -> None:
    ab_folder.new_test_folder({
        "ea": "example_strategy",
        "symbol": "EURUSD",
        "timeframe": "H1",
        "start_date": "2024-01-01",
        "end_date": "2025-01-01",
        "top_pct": 1,
        "max_tick_candidates": 3,
        "max_wfa_candidates": 2,
    })
    calls: list[Path] = []
    gate = Barrier(2)

    def _fake_spawn(f: Path) -> int:
        calls.append(f)
        ab_status.write_status(f, phase="dispatching", spawn_pid=424242)
        return 424242

    def _dispatch() -> None:
        gate.wait()
        ab_queue.dispatch_once()

    monkeypatch.setattr(ab_queue, "spawn_runner", _fake_spawn)
    monkeypatch.setattr("psutil.pid_exists", lambda pid: pid == 424242)
    threads = [Thread(target=_dispatch) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(calls) == 1


def test_instance_lock_claim_is_atomic_across_threads(
    tmp_tests_root: Path,
    monkeypatch,
) -> None:
    gate = Barrier(2)
    results: list[tuple[int, bool]] = []

    def _claim(pid: int) -> None:
        gate.wait()
        try:
            ab_status.acquire_lock("mt5_01", pid=pid)
        except RuntimeError:
            results.append((pid, False))
        else:
            results.append((pid, True))

    monkeypatch.setattr("psutil.pid_exists", lambda pid: pid in {11111, 22222})
    threads = [
        Thread(target=_claim, args=(11111,)),
        Thread(target=_claim, args=(22222,)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    winners = [pid for pid, acquired in results if acquired]
    assert len(winners) == 1
    assert ab_status._lock_path("mt5_01").read_text(encoding="utf-8") == str(winners[0])


def test_dispatch_lock_refuses_second_process(
    tmp_tests_root: Path,
    monkeypatch,
) -> None:
    monkeypatch.setattr("psutil.pid_exists", lambda pid: pid == 11111)

    with ab_status.dispatch_lock(pid=11111) as first:
        with ab_status.dispatch_lock(pid=22222) as second:
            assert first is True
            assert second is False

    assert not ab_status._dispatch_lock_path().exists()


def test_run_requeues_on_busy_lock(tmp_tests_root: Path, monkeypatch) -> None:
    from autobacktests import orchestrator as orch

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
    ab_status.write_status(folder, phase="dispatching")
    fake_instance = tmp_tests_root / "fake_mt5"
    fake_instance.mkdir()
    monkeypatch.setattr(orch, "_pick_mt5_instance", lambda cfg: (fake_instance, "mt5_01"))
    monkeypatch.setattr(orch, "_resolve_strategy_cfg_path", lambda ea: tmp_tests_root / "s.yaml")
    (tmp_tests_root / "s.yaml").write_text("strategy: {id: x}\ntester: {}\nparameters: []\n")
    ab_status.acquire_lock("mt5_01", pid=11111)
    monkeypatch.setattr("psutil.pid_exists", lambda pid: pid == 11111)

    rc = orch.run_one_test(folder)
    assert rc == 4
    st = ab_status.read_status(folder)
    assert st["phase"] == "queued"
    assert st.get("error") is None
