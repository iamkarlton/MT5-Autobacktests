"""Walk-forward validation phase."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Mapping

from mt5 import set_generator
from mt5 import ini_generator
from utils.config_loader import load_wfa_config
from utils.exceptions import ConfigError, MT5ExecutionError, MT5ResearchError, WFAError
from wfa import wfa_aggregator
from wfa.select_best import select_best_from_train
from wfa.window_generator import generate_wfa_windows

from autobacktests.models import WfaCandidateResult, WfaCycleResult
from autobacktests.params import build_full_candidate_params
from autobacktests.mt5_adapter import (
    LegSpec,
    TesterPaths,
    build_mt5_cfg,
    launch_and_parse,
    launch_optimization_and_parse_passes,
    make_job_dict,
    read_tester_inputs,
)
from autobacktests.pipeline.ohlc import _resolve_drawdown, _safe_cfg
from autobacktests.status import append_log

log = logging.getLogger(__name__)


def _normalize_wfa_config(wfa_cfg: Mapping[str, Any]) -> dict[str, Any]:
    """Map wfa.yaml keys to wfa_aggregator acceptance names."""
    cfg = dict(wfa_cfg)
    accept = dict((cfg.get("acceptance") or {}))
    if "min_pass_rate" in accept and "min_profitable_cycles_ratio" not in accept:
        accept["min_profitable_cycles_ratio"] = accept["min_pass_rate"]
    if "min_oos_trades" in accept and "min_total_oos_trades" not in accept:
        accept["min_total_oos_trades"] = accept["min_oos_trades"]
    cfg["acceptance"] = accept
    return cfg


def effective_wfa_config(
    config: Mapping[str, Any],
    base_cfg: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Merge per-test WFA window overrides into global wfa.yaml."""
    if base_cfg is None:
        try:
            base_cfg = load_wfa_config()
        except Exception:  # noqa: BLE001
            base_cfg = {}
    cfg = dict(base_cfg)
    window = dict((cfg.get("window") or {}))
    train = config.get("wfa_train_days")
    test = config.get("wfa_test_days")
    if train is not None:
        window["in_sample_days"] = int(train)
    if test is not None:
        window["out_of_sample_days"] = int(test)
        window["step_days"] = int(test)
    cfg["window"] = window
    return cfg


def format_wfa_window_error(info: Mapping[str, Any]) -> str:
    avail = int(info.get("available_days", 0))
    train = int(info.get("train_days", 0))
    suggested_test = max(1, avail - train)
    return (
        f"Date range too short for WFA: {dict(info)}. "
        f"Jours requis = train + test ({train} + test). "
        f"Avec {avail} jour(s) disponibles, essayez par ex. train={train}, test={suggested_test}."
    )


def _wfa_train_model(config: Mapping[str, Any], wfa_cfg: Mapping[str, Any]) -> str:
    if config.get("wfa_train_model"):
        return str(config["wfa_train_model"])
    return str(wfa_cfg.get("train_model") or "1_min_ohlc")


def _wfa_test_model(config: Mapping[str, Any]) -> str:
    if config.get("validation_model"):
        return str(config["validation_model"])
    from utils.config_loader import load_pipeline_config
    pipeline_cfg = _safe_cfg(load_pipeline_config, "pipeline") or {}
    return (pipeline_cfg.get("validation") or {}).get("test_model", "every_tick_real")


def _cycle_passes_acceptance(
    cycle: Mapping[str, Any],
    acceptance: Mapping[str, Any],
) -> bool:
    oos_np = cycle.get("oos_net_profit")
    pf = cycle.get("oos_profit_factor")
    trades = int(cycle.get("oos_trades") or 0)
    min_pf = float(acceptance.get("min_oos_profit_factor", 1.0))
    min_trades = acceptance.get("min_oos_trades")
    if oos_np is None or oos_np <= 0:
        return False
    if pf is not None and float(pf) < min_pf:
        return False
    if min_trades is not None and trades < int(min_trades):
        return False
    return True


def check_wfa_window_fits(
    start_date: str,
    end_date: str,
    wfa_cfg: Mapping[str, Any] | None = None,
) -> tuple[bool, dict[str, Any]]:
    from datetime import date as _date

    cfg = wfa_cfg
    if cfg is None:
        try:
            cfg = load_wfa_config()
        except Exception:  # noqa: BLE001
            cfg = {}
    window = (cfg or {}).get("window") or {}
    train_days = int(window.get("in_sample_days") or window.get("train_days") or 180)
    test_days = int(window.get("out_of_sample_days") or window.get("test_days") or 60)
    step_days = int(window.get("step_days") or 60)
    required = train_days + test_days

    try:
        sd = _date.fromisoformat(str(start_date))
        ed = _date.fromisoformat(str(end_date))
        available = (ed - sd).days
    except (TypeError, ValueError):
        available = 0

    info = {
        "available_days": available,
        "required_days": required,
        "train_days": train_days,
        "test_days": test_days,
        "step_days": step_days,
        "shortfall_days": max(0, required - available),
    }
    return available >= required, info


def _wfa_mode(wfa_cfg: Mapping[str, Any]) -> str:
    mode = str(wfa_cfg.get("wfa_mode") or "fixed_params").lower()
    if mode not in ("fixed_params", "reoptimize"):
        return "fixed_params"
    return mode


def _run_one_wfa_cycle(
    config: Mapping[str, Any],
    candidate: Mapping[str, Any],
    window: Mapping[str, Any],
    *,
    strategy_cfg: Mapping[str, Any],
    train_mt5_cfg: Mapping[str, Any],
    test_mt5_cfg: Mapping[str, Any],
    wfa_cfg: Mapping[str, Any],
    cycle_dir: Path,
    instance_path: Path,
    timeout: int,
) -> WfaCycleResult:
    cycle_n = int(window["cycle"])
    partial_params = candidate["params"]
    full_specs, _ = build_full_candidate_params(strategy_cfg, partial_params)
    full_params = {name: spec["default"] for name, spec in full_specs.items()}
    acceptance = (wfa_cfg.get("acceptance") or {})
    mode = _wfa_mode(wfa_cfg)

    if mode == "fixed_params":
        train_paths = TesterPaths(
            ini_path=cycle_dir / "train_config.ini",
            set_path=cycle_dir / "train_params.set",
            report_path=cycle_dir / "train_report.html",
            log_path=cycle_dir / "train_mt5.log",
        )
        set_generator.generate_fixed_set(full_specs, train_paths.set_path)
        train_job = make_job_dict(
            config,
            LegSpec(
                job_id=2000 + cycle_n,
                job_type="wfa",
                optimization=False,
                start_date=window["train_start"],
                end_date=window["train_end"],
                cycle=cycle_n,
            ),
        )
        train_metrics = launch_and_parse(
            instance_path=instance_path,
            paths=train_paths,
            job=train_job,
            mt5_cfg=train_mt5_cfg,
            timeout=timeout,
            tester_inputs=None,
        )
        best_params = dict(full_params)
    else:
        train_paths = TesterPaths(
            ini_path=cycle_dir / "train_config.ini",
            set_path=cycle_dir / "train_params.set",
            report_path=cycle_dir / "train_report.html",
            log_path=cycle_dir / "train_mt5.log",
        )
        set_generator.generate_wfa_train_set(strategy_cfg, full_params, train_paths.set_path)
        tester_inputs = read_tester_inputs(train_paths.set_path)
        train_job = make_job_dict(
            config,
            LegSpec(
                job_id=2000 + cycle_n,
                job_type="wfa",
                optimization=True,
                start_date=window["train_start"],
                end_date=window["train_end"],
                cycle=cycle_n,
            ),
        )
        train_metrics, train_passes = launch_optimization_and_parse_passes(
            instance_path=instance_path,
            paths=train_paths,
            job=train_job,
            mt5_cfg=train_mt5_cfg,
            timeout=timeout,
            tester_inputs=tester_inputs,
        )
        train_metrics["_passes"] = train_passes
        selection_snapshot = {"selection_metric": wfa_cfg.get("selection_metric", "score")}
        best_params = select_best_from_train(train_metrics, selection_snapshot)

    test_paths = TesterPaths(
        ini_path=cycle_dir / "test_config.ini",
        set_path=cycle_dir / "test_params.set",
        report_path=cycle_dir / "test_report.html",
        log_path=cycle_dir / "test_mt5.log",
    )
    set_generator.generate_fixed_set(best_params, test_paths.set_path)
    test_job = make_job_dict(
        config,
        LegSpec(
            job_id=3000 + cycle_n,
            job_type="wfa",
            optimization=False,
            start_date=window["test_start"],
            end_date=window["test_end"],
            cycle=cycle_n,
        ),
    )
    test_metrics = launch_and_parse(
        instance_path=instance_path,
        paths=test_paths,
        job=test_job,
        mt5_cfg=test_mt5_cfg,
        timeout=timeout,
        tester_inputs=None,
    )

    is_m = dict(train_metrics)
    oos_m = dict(test_metrics)
    if is_m.get("drawdown_pct") is None:
        is_m["drawdown_pct"] = _resolve_drawdown(is_m)
    if oos_m.get("drawdown_pct") is None:
        oos_m["drawdown_pct"] = _resolve_drawdown(oos_m)

    cycle_dict = {
        "oos_net_profit": oos_m.get("net_profit"),
        "oos_profit_factor": oos_m.get("profit_factor"),
        "oos_drawdown_pct": oos_m.get("drawdown_pct"),
        "oos_trades": oos_m.get("trades") or 0,
        "is_net_profit": is_m.get("net_profit"),
    }
    passed = _cycle_passes_acceptance(cycle_dict, acceptance)

    return WfaCycleResult(
        cycle=cycle_n,
        train_start=window["train_start"],
        train_end=window["train_end"],
        test_start=window["test_start"],
        test_end=window["test_end"],
        is_metrics=is_m,
        oos_metrics=oos_m,
        selected_params=best_params,
        passed=passed,
    )


def run_wfa_phase(
    folder: Path,
    config: Mapping[str, Any],
    candidates: list[Mapping[str, Any]],
    *,
    strategy_cfg: Mapping[str, Any],
    instance_path: Path,
    timeout: int,
    progress_cb=None,
) -> list[WfaCandidateResult]:
    wfa_cfg = _normalize_wfa_config(effective_wfa_config(config))
    wfa_mode = _wfa_mode(wfa_cfg)
    train_model = _wfa_train_model(config, wfa_cfg)
    test_model = _wfa_test_model(config)
    train_mt5_cfg = build_mt5_cfg(strategy_cfg, train_model)
    test_mt5_cfg = build_mt5_cfg(strategy_cfg, test_model)

    window_cfg = wfa_cfg.get("window") or {}
    windows = generate_wfa_windows(
        config["start_date"], config["end_date"],
        train_days=(window_cfg.get("in_sample_days") or window_cfg.get("train_days")),
        test_days=(window_cfg.get("out_of_sample_days") or window_cfg.get("test_days")),
        step_days=window_cfg.get("step_days"),
        min_cycles=int(wfa_cfg.get("min_cycles", 1)),
        max_cycles=(int(wfa_cfg["max_windows"]) if wfa_cfg.get("max_windows") else None),
    )
    if not windows:
        append_log(
            folder,
            f"[wfa] warning — 0 windows fit in "
            f"[{config['start_date']} .. {config['end_date']}]",
        )
        return []
    append_log(folder, f"[wfa] {len(windows)} windows × {len(candidates)} candidates (mode={wfa_mode}, train={train_model})")

    wfa_dir = folder / "wfa"
    out: list[WfaCandidateResult] = []
    total_steps = len(candidates) * len(windows)
    step = 0

    for ci, cand in enumerate(candidates, start=1):
        cand_dir = wfa_dir / f"candidate_{ci:02d}"
        cand_dir.mkdir(parents=True, exist_ok=True)
        full_specs, param_audit = build_full_candidate_params(
            strategy_cfg, cand["params"],
        )
        full_params = {
            name: spec["default"] for name, spec in full_specs.items()
        }
        (cand_dir / "params_partial.json").write_text(
            json.dumps(cand["params"], indent=2, default=str, ensure_ascii=False),
            encoding="utf-8",
        )
        (cand_dir / "params.json").write_text(
            json.dumps(full_params, indent=2, default=str, ensure_ascii=False),
            encoding="utf-8",
        )
        (cand_dir / "params_audit.json").write_text(
            json.dumps(param_audit, indent=2, default=str, ensure_ascii=False),
            encoding="utf-8",
        )
        wfa_cand = {**cand, "params": full_params}

        cycles: list[WfaCycleResult] = []
        for window in windows:
            step += 1
            cycle_n = int(window["cycle"])
            cycle_dir = cand_dir / f"cycle_{cycle_n:02d}"
            cycle_dir.mkdir(exist_ok=True)
            append_log(folder, f"[wfa] cand {ci}/{len(candidates)} cycle {cycle_n}/{len(windows)}")
            if progress_cb:
                progress_cb(step, total_steps)
            try:
                rec = _run_one_wfa_cycle(
                    config, wfa_cand, window,
                    strategy_cfg=strategy_cfg,
                    train_mt5_cfg=train_mt5_cfg,
                    test_mt5_cfg=test_mt5_cfg,
                    wfa_cfg=wfa_cfg,
                    cycle_dir=cycle_dir,
                    instance_path=instance_path,
                    timeout=timeout,
                )
            except WFAError as e:
                append_log(folder, f"[wfa] cycle {cycle_n} FAILED — {e}")
                rec = WfaCycleResult(
                    cycle=cycle_n,
                    train_start=window["train_start"],
                    train_end=window["train_end"],
                    test_start=window["test_start"],
                    test_end=window["test_end"],
                    is_metrics={},
                    oos_metrics={},
                    selected_params=full_params,
                    passed=False,
                    error=f"{type(e).__name__}: {e}",
                )
            except Exception as e:  # noqa: BLE001
                append_log(folder, f"[wfa] cycle {cycle_n} FAILED — {e}")
                rec = WfaCycleResult(
                    cycle=cycle_n,
                    train_start=window["train_start"],
                    train_end=window["train_end"],
                    test_start=window["test_start"],
                    test_end=window["test_end"],
                    is_metrics={},
                    oos_metrics={},
                    selected_params=full_params,
                    passed=False,
                    error=f"{type(e).__name__}: {e}",
                )
            cycles.append(rec)

        cycle_dicts = [c.to_dict() for c in cycles]
        for c in cycle_dicts:
            c["strategy"] = config["ea"]
            c["symbol"] = config["symbol"]
            c["timeframe"] = config["timeframe"]

        try:
            summary, reasons = wfa_aggregator.aggregate_cycles(cycle_dicts, wfa_cfg)
        except Exception as e:  # noqa: BLE001
            summary = {"error": str(e), "final_wfa_score": 0.0, "passed_wfa": 0}
            reasons = [str(e)]

        summary_path = cand_dir / "summary.json"
        summary_path.write_text(
            json.dumps({"summary": summary, "reasons": reasons, "cycles": cycle_dicts},
                       indent=2, default=str, ensure_ascii=False),
            encoding="utf-8",
        )

        out.append(WfaCandidateResult(
            candidate_id=ci,
            params=full_params,
            final_score_tick=cand.get("final_score_tick"),
            final_score_ohlc=cand.get("final_score_ohlc"),
            cycles=cycles,
            summary=summary,
            summary_reasons=reasons,
            wfa_mode=wfa_mode,
        ))

    return out
