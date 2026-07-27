"""Tests for the mandatory baseline gate and provenance manifest."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from autobacktests.models import BaselineResult
from autobacktests.pipeline import baseline
from autobacktests import provenance
from utils.exceptions import MT5ExecutionError


def _real_tick_metrics(*, trades: int = 12) -> dict:
    return {
        "net_profit": 42.0,
        "trades": trades,
        "raw_metrics": {
            "Qualité de l'historique": "100% ticks réels",
            "Courtier": "Test Broker",
            "Symbole": "EURUSD",
            "Période": "H1",
        },
    }


def test_validate_baseline_accepts_proven_real_ticks() -> None:
    evidence = baseline.validate_baseline(_real_tick_metrics(), min_trades=10)

    assert evidence["gate_passed"] is True
    assert evidence["history_quality"] == "100% ticks réels"
    assert evidence["trades"] == 12
    assert evidence["minimum_trades"] == 10


@pytest.mark.parametrize(
    "metrics, message",
    [
        (
            {"trades": 12, "raw_metrics": {"History Quality": "99.9%"}},
            "does not prove 100% real-tick",
        ),
        (
            {"trades": 0, "raw_metrics": {"History Quality": "100% real ticks"}},
            "minimum required is 1",
        ),
        (
            {
                "trades": None,
                "raw_metrics": {"History Quality": "100% real ticks"},
            },
            "no usable trade count",
        ),
    ],
)
def test_validate_baseline_fails_closed(metrics: dict, message: str) -> None:
    with pytest.raises(MT5ExecutionError, match=message):
        baseline.validate_baseline(metrics, min_trades=1)


def test_run_baseline_phase_forces_fixed_real_tick_run(
    tmp_path: Path,
    monkeypatch,
) -> None:
    captured: dict = {}

    def _fake_launch_and_parse(**kwargs):
        captured.update(kwargs)
        paths = kwargs["paths"]
        paths.report_path.write_text("<html>baseline</html>", encoding="utf-8")
        paths.log_path.write_text("ok\n", encoding="utf-8")
        return _real_tick_metrics()

    monkeypatch.setattr(baseline, "launch_and_parse", _fake_launch_and_parse)
    strategy_cfg = {
        "strategy": {"id": "fake", "ea_name": "FakeEA"},
        "tester": {"deposit": 10_000, "currency": "USD", "leverage": 100},
        "parameters": [
            {
                "name": "Period",
                "type": "int",
                "value": 14,
                "start": 5,
                "step": 1,
                "stop": 30,
                "optimize": True,
            },
        ],
    }
    config = {
        "ea": "fake",
        "symbol": "EURUSD",
        "timeframe": "H1",
        "start_date": "2024-01-01",
        "end_date": "2025-01-01",
        "baseline_min_trades": 10,
    }

    result = baseline.run_baseline_phase(
        tmp_path,
        config,
        strategy_cfg=strategy_cfg,
        instance_path=tmp_path / "instance",
        timeout=60,
    )

    assert captured["job"]["payload"]["optimization"] is False
    assert captured["mt5_cfg"]["default_test_model"] == "every_tick_real"
    assert result.model == "every_tick_real"
    assert result.params == {"Period": 14}
    assert result.evidence["gate_passed"] is True
    assert (tmp_path / "baseline" / "params.set").is_file()
    summary = json.loads(
        (tmp_path / "baseline" / "summary.json").read_text(encoding="utf-8")
    )
    assert summary["optimization"] is False
    assert summary["evidence"]["minimum_trades"] == 10


def test_sha256_file_is_full_and_content_sensitive(tmp_path: Path) -> None:
    artifact = tmp_path / "artifact.bin"
    artifact.write_bytes(b"first")
    first = provenance.sha256_file(artifact)
    artifact.write_bytes(b"second")
    second = provenance.sha256_file(artifact)

    assert len(first) == 64
    assert len(second) == 64
    assert first != second


def test_provenance_records_inputs_baseline_and_artifacts(
    tmp_path: Path,
    monkeypatch,
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "requirements.txt").write_text("pytest==9.1.1\n", encoding="utf-8")
    monkeypatch.setattr(provenance, "REPO_ROOT", repo)

    folder = repo / "test_runs" / "run_1"
    folder.mkdir(parents=True)
    config = {"run_id": "run_1", "symbol": "EURUSD", "timeframe": "H1"}
    (folder / "config.json").write_text(json.dumps(config), encoding="utf-8")
    strategy_path = repo / "strategy.yaml"
    strategy_path.write_text(
        "strategy: {id: fake, ea_name: FakeEA}\n",
        encoding="utf-8",
    )
    instance = repo / "mt5"
    (instance / "MQL5" / "Experts").mkdir(parents=True)
    (instance / "terminal64.exe").write_bytes(b"fake terminal")
    (instance / "portable").write_text("", encoding="utf-8")
    (instance / "MQL5" / "Experts" / "FakeEA.ex5").write_bytes(b"fake expert")

    provenance.initialize_provenance(folder, config)
    provenance.record_execution_context(
        folder,
        strategy_config_path=strategy_path,
        strategy_cfg={"strategy": {"ea_name": "FakeEA"}},
        instance_path=instance,
        instance_id="mt5_01",
    )

    baseline_dir = folder / "baseline"
    baseline_dir.mkdir()
    report = baseline_dir / "report.html"
    report.write_text("<html>baseline</html>", encoding="utf-8")
    log = baseline_dir / "mt5.log"
    log.write_text("ok\n", encoding="utf-8")
    result = BaselineResult(
        metrics=_real_tick_metrics(),
        report_path=report,
        mt5_log=log,
        model="every_tick_real",
        params={"Period": 14},
        evidence=baseline.validate_baseline(
            _real_tick_metrics(),
            min_trades=1,
        ),
    )
    provenance.record_baseline(folder, result)
    provenance.finalize_provenance(folder, outcome="completed", error=None)

    manifest = json.loads(
        (folder / "provenance.json").read_text(encoding="utf-8")
    )
    assert manifest["inputs"]["expert"]["sha256"] == provenance.sha256_file(
        instance / "MQL5" / "Experts" / "FakeEA.ex5"
    )
    assert manifest["mt5"]["terminal"]["sha256"] == provenance.sha256_file(
        instance / "terminal64.exe"
    )
    assert manifest["baseline"]["status"] == "passed"
    assert manifest["execution"]["baseline_gate_passed"] is True
    assert manifest["execution"]["execution_authorized"] is False
    assert manifest["execution"]["research_only"] is True
    assert "baseline/report.html" in manifest["artifacts"]
