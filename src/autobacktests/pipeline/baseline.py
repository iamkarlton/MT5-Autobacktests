"""Mandatory fixed-parameter baseline executed before any optimization."""

from __future__ import annotations

import json
import unicodedata
from pathlib import Path
from typing import Any, Mapping

from mt5 import set_generator
from utils.exceptions import MT5ExecutionError

from autobacktests.models import BaselineResult
from autobacktests.mt5_adapter import (
    LegSpec,
    TesterPaths,
    build_mt5_cfg,
    launch_and_parse,
    make_job_dict,
)
from autobacktests.params import build_full_candidate_params
from autobacktests.status import append_log

BASELINE_MODEL = "every_tick_real"


def _normalize_label(value: Any) -> str:
    text = unicodedata.normalize("NFKD", str(value))
    return "".join(c for c in text if not unicodedata.combining(c)).lower()


def _raw_metric(raw: Mapping[str, Any], *needles: tuple[str, ...]) -> Any:
    for key, value in raw.items():
        normalized = _normalize_label(key)
        if any(all(word in normalized for word in group) for group in needles):
            return value
    return None


def baseline_evidence(metrics: Mapping[str, Any]) -> dict[str, Any]:
    raw = metrics.get("raw_metrics")
    raw = raw if isinstance(raw, Mapping) else {}
    history_quality = _raw_metric(
        raw,
        ("history", "quality"),
        ("qualite", "historique"),
    )
    broker = _raw_metric(raw, ("broker",), ("courtier",))
    symbol = _raw_metric(raw, ("symbol",), ("symbole",))
    period = _raw_metric(raw, ("period",), ("periode",))
    return {
        "history_quality": history_quality,
        "broker": broker,
        "symbol": symbol,
        "period": period,
        "trades": metrics.get("trades"),
    }


def validate_baseline(
    metrics: Mapping[str, Any],
    *,
    min_trades: int,
) -> dict[str, Any]:
    """Fail closed unless the report proves a usable real-tick baseline."""
    evidence = baseline_evidence(metrics)
    quality = _normalize_label(evidence.get("history_quality") or "")
    real_tick = (
        "100%" in quality
        and "tick" in quality
        and ("real" in quality or "reel" in quality)
    )
    if not real_tick:
        raise MT5ExecutionError(
            "baseline rejected: report does not prove 100% real-tick history "
            f"(history_quality={evidence.get('history_quality')!r})"
        )

    try:
        trades = int(float(evidence.get("trades")))
    except (TypeError, ValueError):
        raise MT5ExecutionError(
            "baseline rejected: report has no usable trade count"
        ) from None
    required = max(1, int(min_trades))
    if trades < required:
        raise MT5ExecutionError(
            f"baseline rejected: {trades} trade(s), minimum required is {required}"
        )
    evidence["trades"] = trades
    evidence["minimum_trades"] = required
    evidence["gate_passed"] = True
    return evidence


def run_baseline_phase(
    folder: Path,
    config: Mapping[str, Any],
    *,
    strategy_cfg: Mapping[str, Any],
    instance_path: Path,
    timeout: int,
) -> BaselineResult:
    baseline_dir = Path(folder) / "baseline"
    baseline_dir.mkdir(parents=True, exist_ok=True)
    paths = TesterPaths(
        ini_path=baseline_dir / "config.ini",
        set_path=baseline_dir / "params.set",
        report_path=baseline_dir / "report.html",
        log_path=baseline_dir / "mt5.log",
    )

    fixed_specs, param_audit = build_full_candidate_params(strategy_cfg, {})
    fixed_params = {
        name: spec["default"]
        for name, spec in fixed_specs.items()
    }
    if fixed_specs:
        set_generator.generate_fixed_set(fixed_specs, paths.set_path)
    else:
        paths.set_path.write_text("", encoding="utf-16")

    (baseline_dir / "params.json").write_text(
        json.dumps(fixed_params, indent=2, default=str, ensure_ascii=False),
        encoding="utf-8",
    )
    (baseline_dir / "params_audit.json").write_text(
        json.dumps(param_audit, indent=2, default=str, ensure_ascii=False),
        encoding="utf-8",
    )

    job = make_job_dict(
        config,
        LegSpec(job_id=0, job_type="baseline", optimization=False),
    )
    mt5_cfg = build_mt5_cfg(strategy_cfg, BASELINE_MODEL)
    append_log(
        folder,
        f"[baseline] launching mandatory fixed-parameter run "
        f"(model={BASELINE_MODEL}, params={len(fixed_params)})",
    )
    metrics = launch_and_parse(
        instance_path=instance_path,
        paths=paths,
        job=job,
        mt5_cfg=mt5_cfg,
        timeout=timeout,
        tester_inputs=None,
    )
    evidence = validate_baseline(
        metrics,
        min_trades=int(config.get("baseline_min_trades", 1)),
    )
    summary = {
        "status": "passed",
        "model": BASELINE_MODEL,
        "optimization": False,
        "params": fixed_params,
        "evidence": evidence,
        "metrics": metrics,
    }
    (baseline_dir / "summary.json").write_text(
        json.dumps(summary, indent=2, default=str, ensure_ascii=False),
        encoding="utf-8",
    )
    append_log(
        folder,
        f"[baseline] passed: {evidence['trades']} trade(s), "
        f"history={evidence['history_quality']}",
    )
    return BaselineResult(
        metrics=dict(metrics),
        report_path=paths.report_path,
        mt5_log=paths.log_path,
        model=BASELINE_MODEL,
        params=fixed_params,
        evidence=evidence,
    )
