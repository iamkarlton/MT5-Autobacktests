"""OHLC genetic optimization phase."""

from __future__ import annotations

import json
import logging
import time
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Mapping

from mt5 import launcher, log_scanner, preflight, set_generator
from parsing import html_parser
from scoring import filters as filters_mod
from scoring import scorer as scorer_mod
from utils.config_loader import load_filters_config, load_pipeline_config, load_scoring_config
from utils.exceptions import ConfigError, MT5ExecutionError, MT5ResearchError

from autobacktests.models import OhlcResult, ScoredPass
from autobacktests.mt5_adapter import (
    LegSpec,
    TesterPaths,
    build_mt5_cfg,
    make_job_dict,
    read_tester_inputs,
)
from mt5 import ini_generator
from autobacktests.status import append_log

log = logging.getLogger(__name__)


# region agent log
def _agent_debug_log(
    folder: Path,
    *,
    hypothesis_id: str,
    location: str,
    message: str,
    data: dict[str, Any],
) -> None:
    try:
        with (Path.cwd() / "debug-40c528.log").open("a", encoding="utf-8") as f:
            f.write(json.dumps({
                "sessionId": "40c528",
                "runId": folder.name,
                "hypothesisId": hypothesis_id,
                "location": location,
                "message": message,
                "data": data,
                "timestamp": int(time.time() * 1000),
            }, default=str, ensure_ascii=False) + "\n")
    except OSError:
        pass
# endregion


def _safe_cfg(loader, label: str) -> dict | None:
    try:
        return loader()
    except ConfigError as e:
        log.warning("could not load %s config (using defaults): %s", label, e)
        return None


def _resolve_drawdown(metrics: Mapping[str, Any]) -> float | None:
    for k in ("drawdown_pct", "equity_drawdown_pct", "balance_drawdown_pct"):
        v = metrics.get(k)
        if v is not None:
            return v
    return None


def _score_pass(metrics: Mapping[str, Any], filters_cfg, scoring_cfg) -> ScoredPass:
    merged = dict(metrics)
    if merged.get("drawdown_pct") is None:
        merged["drawdown_pct"] = _resolve_drawdown(merged)
    passed, reasons = filters_mod.apply_hard_filters(merged, filters_cfg)
    score_out = scorer_mod.compute_score(merged, scoring_cfg)
    return ScoredPass(
        params={},
        metrics=merged,
        final_score=score_out["final_score"],
        passed_filters=1 if passed else 0,
        filter_reasons=reasons,
    )


def _screening_model(config: Mapping[str, Any]) -> str:
    if config.get("screening_model"):
        return str(config["screening_model"])
    pipeline_cfg = _safe_cfg(load_pipeline_config, "pipeline") or {}
    return (pipeline_cfg.get("screening") or {}).get("test_model", "1_min_ohlc")


def run_ohlc_phase(
    folder: Path,
    config: Mapping[str, Any],
    *,
    strategy_cfg: Mapping[str, Any],
    instance_path: Path,
    timeout: int,
) -> OhlcResult:
    ohlc_dir = folder / "ohlc"
    paths = TesterPaths(
        ini_path=ohlc_dir / "config.ini",
        set_path=ohlc_dir / "params.set",
        report_path=ohlc_dir / "report.html",
        log_path=ohlc_dir / "mt5.log",
    )
    ohlc_model = _screening_model(config)
    mt5_cfg = build_mt5_cfg(strategy_cfg, ohlc_model)

    append_log(folder, f"[ohlc] generating .set + .ini (model={ohlc_model})")
    set_generator.generate_optimization_set(strategy_cfg, paths.set_path)
    tester_inputs = read_tester_inputs(paths.set_path)
    applied = strategy_cfg.get("parameters") or []
    (ohlc_dir / "applied_params.json").write_text(
        json.dumps(applied, indent=2, default=str, ensure_ascii=False),
        encoding="utf-8",
    )
    opt_count = sum(1 for ln in tester_inputs if ln.strip().endswith("||Y"))
    optimized_lines = [ln.strip() for ln in tester_inputs if ln.strip().endswith("||Y")]
    # region agent log
    _agent_debug_log(
        folder,
        hypothesis_id="H1,H2,H3",
        location="pipeline/ohlc.py:run_ohlc_phase:before_ini",
        message="optimization workload prepared",
        data={
            "model": ohlc_model,
            "timeout_seconds": timeout,
            "start_date": config.get("start_date"),
            "end_date": config.get("end_date"),
            "input_count": len(tester_inputs),
            "optimized_count": opt_count,
            "optimized_lines": optimized_lines[:12],
        },
    )
    # endregion
    append_log(
        folder,
        f"[ohlc] params.set written ({len(tester_inputs)} inputs, {opt_count} optimized)",
    )
    for preview in tester_inputs[:8]:
        line = preview.strip()
        if line:
            append_log(folder, f"[ohlc]   {line}")
    if len(tester_inputs) > 8:
        append_log(folder, f"[ohlc]   … +{len(tester_inputs) - 8} more")

    job = make_job_dict(
        config,
        LegSpec(job_id=1, job_type="optimization", optimization=True),
    )
    ini_generator.generate_ini(
        job, paths.ini_path, paths.set_path, paths.report_path,
        mt5_config=mt5_cfg, tester_inputs=tester_inputs,
    )

    ea_name = mt5_cfg.get("ea_name")
    if ea_name:
        preflight.resolve_expert_ex5(instance_path, str(ea_name))

    if config.get("reuse_existing_ohlc_report") and paths.report_path.is_file():
        append_log(folder, f"[ohlc] reusing existing report {paths.report_path}")
        # region agent log
        _agent_debug_log(
            folder,
            hypothesis_id="H6",
            location="pipeline/ohlc.py:run_ohlc_phase:reuse_existing_report",
            message="reusing existing ohlc report",
            data={
                "report_path": str(paths.report_path),
                "report_size": paths.report_path.stat().st_size,
            },
        )
        # endregion
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        res = SimpleNamespace(
            success=True,
            return_code=0,
            duration_seconds=0.0,
            error_message=None,
            started_at=now,
            finished_at=now,
        )
    else:
        append_log(folder, "[ohlc] launching MT5…")
        # region agent log
        _agent_debug_log(
            folder,
            hypothesis_id="H2,H3",
            location="pipeline/ohlc.py:run_ohlc_phase:before_launch",
            message="launching mt5 optimization",
            data={
                "ini_path": str(paths.ini_path),
                "set_path": str(paths.set_path),
                "report_path": str(paths.report_path),
                "log_path": str(paths.log_path),
                "model": ohlc_model,
                "timeout_seconds": timeout,
            },
        )
        # endregion
        res = launcher.run_mt5_batch(
            instance_path, paths.ini_path, timeout, log_path=paths.log_path,
        )
    cache_dir = instance_path / "Tester" / "cache"
    opt_cache_rows: list[dict[str, Any]] = []
    if cache_dir.is_dir():
        for opt_path in sorted(
            cache_dir.glob("*.opt"),
            key=lambda p: p.stat().st_mtime if p.is_file() else 0,
            reverse=True,
        )[:5]:
            try:
                st = opt_path.stat()
                opt_cache_rows.append({
                    "name": opt_path.name,
                    "size": st.st_size,
                    "mtime": datetime.fromtimestamp(st.st_mtime).isoformat(),
                })
            except OSError:
                pass
    # region agent log
    _agent_debug_log(
        folder,
        hypothesis_id="H2,H3",
        location="pipeline/ohlc.py:run_ohlc_phase:after_launch",
        message="mt5 optimization finished",
        data={
            "success": res.success,
            "return_code": res.return_code,
            "duration_seconds": res.duration_seconds,
            "error_message": res.error_message,
            "report_exists": paths.report_path.is_file(),
            "log_exists": paths.log_path.is_file(),
            "latest_opt_caches": opt_cache_rows,
        },
    )
    # endregion
    if not res.success:
        raise MT5ExecutionError(
            f"OHLC opti failed (rc={res.return_code}): {res.error_message}"
        )
    preflight.require_optimization_report(
        paths.report_path,
        duration_seconds=res.duration_seconds,
        log_path=paths.log_path,
    )

    try:
        def _to_dt(s):
            if isinstance(s, datetime):
                return s
            if not s:
                return datetime.now(timezone.utc)
            return datetime.fromisoformat(str(s).replace("Z", "+00:00"))

        scan = log_scanner.scan_tester_log_for_run(
            instance_path, _to_dt(res.started_at), _to_dt(res.finished_at),
        )
    except Exception as e:  # noqa: BLE001
        log.warning("log scanner failed: %s", e)
        scan = {"total_passes": 0, "error_passes": 0, "error_ratio": 0.0}

    (ohlc_dir / "log_scan.json").write_text(
        json.dumps(scan, indent=2, default=str, ensure_ascii=False),
        encoding="utf-8",
    )

    append_log(folder, "[ohlc] parsing all passes…")
    raw_passes = html_parser.parse_mt5_optimization_passes(paths.report_path)
    if not raw_passes:
        warn_msg = (
            f"OHLC report at {paths.report_path} contains no usable passes."
        )
        if scan["total_passes"] >= 10 and scan["error_ratio"] >= 0.9:
            sample = scan.get("sample_error") or "unknown"
            from autobacktests.error_diagnosis import format_mt5_failure, suggest_fixes, parse_mt5_error
            diag = format_mt5_failure(paths.log_path, sample)
            tips = suggest_fixes(parse_mt5_error(sample), config)
            hint = tips.get("actions", [""])[0] if tips.get("actions") else ""
            warn_msg = (
                f"EA failed on {config['symbol']}/{config['timeframe']}: "
                f"{scan['error_passes']}/{scan['total_passes']} genetic passes failed. "
                f"MT5 error: {sample}. "
                f"Diagnosis: {diag}."
                + (f" Suggestion: {hint}" if hint else "")
            )
        append_log(folder, f"[ohlc] warning — {warn_msg}")
        (ohlc_dir / "passes.json").write_text("[]", encoding="utf-8")
        return OhlcResult(passes=[], report_path=paths.report_path, mt5_log=paths.log_path)
    if scan["total_passes"] >= 10 and scan["error_ratio"] >= 0.9:
        append_log(
            folder,
            "[ohlc] log scanner reported mostly init errors, "
            f"but report has {len(raw_passes)} optimization passes; continuing",
        )

    filters_cfg = _safe_cfg(load_filters_config, "filters")
    scoring_cfg = _safe_cfg(load_scoring_config, "scoring")

    scored: list[ScoredPass] = []
    serializable: list[dict[str, Any]] = []
    for p in raw_passes:
        s = _score_pass(p["metrics"], filters_cfg, scoring_cfg)
        s.params = dict(p["params"])
        scored.append(s)
        row = s.to_dict()
        row["params"] = s.params
        serializable.append(row)

    (ohlc_dir / "passes.json").write_text(
        json.dumps(serializable, indent=2, default=str, ensure_ascii=False),
        encoding="utf-8",
    )
    append_log(folder, f"[ohlc] {len(scored)} passes scored, written to ohlc/passes.json")
    return OhlcResult(passes=scored, report_path=paths.report_path, mt5_log=paths.log_path)
