"""Tick validation phase."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Mapping

from mt5 import set_generator
from utils.config_loader import load_filters_config, load_pipeline_config, load_scoring_config
from utils.exceptions import ConfigError, MT5ExecutionError

from autobacktests.error_diagnosis import format_mt5_failure
from autobacktests.models import TickResult
from autobacktests.params import build_full_candidate_params
from autobacktests.mt5_adapter import (
    LegSpec,
    TesterPaths,
    build_mt5_cfg,
    launch_and_parse,
    make_job_dict,
)
from autobacktests.pipeline.ohlc import _resolve_drawdown, _safe_cfg, _score_pass
from autobacktests.status import append_log

log = logging.getLogger(__name__)


def _validation_model(config: Mapping[str, Any]) -> str:
    if config.get("validation_model"):
        return str(config["validation_model"])
    pipeline_cfg = _safe_cfg(load_pipeline_config, "pipeline") or {}
    return (pipeline_cfg.get("validation") or {}).get("test_model", "every_tick_real")


def run_tick_validation(
    folder: Path,
    config: Mapping[str, Any],
    candidates: list[Mapping[str, Any]],
    *,
    strategy_cfg: Mapping[str, Any],
    instance_path: Path,
    timeout: int,
    progress_cb=None,
) -> list[TickResult]:
    tick_model = _validation_model(config)
    mt5_cfg = build_mt5_cfg(strategy_cfg, tick_model)
    filters_cfg = _safe_cfg(load_filters_config, "filters")
    scoring_cfg = _safe_cfg(load_scoring_config, "scoring")
    tick_dir = folder / "tick"
    out: list[TickResult] = []

    for i, cand in enumerate(candidates, start=1):
        cand_dir = tick_dir / f"candidate_{i:02d}"
        cand_dir.mkdir(parents=True, exist_ok=True)
        partial_params = cand["params"]
        full_specs, param_audit = build_full_candidate_params(
            strategy_cfg, partial_params,
        )
        full_params = {
            name: spec["default"] for name, spec in full_specs.items()
        }
        (cand_dir / "params_partial.json").write_text(
            json.dumps(partial_params, indent=2, default=str, ensure_ascii=False),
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

        paths = TesterPaths(
            ini_path=cand_dir / "config.ini",
            set_path=cand_dir / "params.set",
            report_path=cand_dir / "report.html",
            log_path=cand_dir / "mt5.log",
        )

        try:
            set_generator.generate_fixed_set(full_specs, paths.set_path)
            job = make_job_dict(
                config,
                LegSpec(job_id=100 + i, job_type="optimization", optimization=False),
            )
            append_log(folder, f"[tick] candidate {i}/{len(candidates)}: launching MT5…")
            if progress_cb:
                progress_cb(i, len(candidates))

            metrics = launch_and_parse(
                instance_path=instance_path,
                paths=paths,
                job=job,
                mt5_cfg=mt5_cfg,
                timeout=timeout,
                tester_inputs=None,
            )
            scored = _score_pass(metrics, filters_cfg, scoring_cfg)
            out.append(TickResult(
                candidate_id=i,
                params=full_params,
                metrics=scored.metrics,
                final_score_ohlc=cand.get("final_score"),
                final_score_tick=scored.final_score,
                passed_filters=scored.passed_filters,
                rank_ohlc=cand.get("rank_ohlc", i),
            ))
        except Exception as e:  # noqa: BLE001
            err = f"{type(e).__name__}: {e}"
            append_log(folder, f"[tick] candidate {i}: FAILED — {err}")
            diag = format_mt5_failure(paths.log_path, err)
            if diag:
                append_log(folder, f"[tick] diagnosis: {diag}")
            err_doc = {"error": err, "diagnosis": diag}
            (cand_dir / "error.json").write_text(
                json.dumps(err_doc, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
            out.append(TickResult(
                candidate_id=i,
                params=full_params,
                metrics={},
                final_score_ohlc=cand.get("final_score"),
                final_score_tick=None,
                passed_filters=0,
                error=err,
                rank_ohlc=cand.get("rank_ohlc", i),
            ))

    survivors = sum(1 for t in out if t.final_score_tick is not None)
    min_survivors = int(config.get("min_tick_survivors", 1))
    if survivors < min_survivors:
        raise MT5ExecutionError(
            f"tick validation: only {survivors} survivor(s), need at least {min_survivors}"
        )
    return out
