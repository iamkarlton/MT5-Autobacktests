"""Thin adapter between autobacktests run config and MT5 ini/set/launcher helpers."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from mt5 import ini_generator, launcher, preflight
from mt5.launcher import MT5RunResult
from parsing import html_parser
from utils.exceptions import MT5ExecutionError


@dataclass(frozen=True)
class LegSpec:
    job_id: int
    job_type: str
    optimization: bool
    start_date: str | None = None
    end_date: str | None = None
    cycle: int | None = None


@dataclass
class TesterPaths:
    ini_path: Path
    set_path: Path
    report_path: Path
    log_path: Path


def build_mt5_cfg(strategy_cfg: Mapping[str, Any], model: str) -> dict[str, Any]:
    tester = strategy_cfg.get("tester") or {}
    section = strategy_cfg.get("strategy") or {}
    out: dict[str, Any] = {"default_test_model": model}
    ea = section.get("ea_name") or section.get("expert_file")
    if ea:
        out["ea_name"] = ea
    for k in ("deposit", "currency", "leverage"):
        v = tester.get(k)
        if v is not None:
            out[k] = v
    return out


def make_job_dict(run_config: Mapping[str, Any], leg: LegSpec) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "start_date": leg.start_date or run_config["start_date"],
        "end_date": leg.end_date or run_config["end_date"],
        "optimization": bool(leg.optimization),
    }
    if leg.cycle is not None:
        payload["cycle"] = int(leg.cycle)
    return {
        "id": int(leg.job_id),
        "type": leg.job_type,
        "strategy": run_config["ea"],
        "symbol": run_config["symbol"],
        "timeframe": run_config["timeframe"],
        "payload": payload,
    }


def read_tester_inputs(set_path: Path) -> list[str]:
    try:
        return set_path.read_text(encoding="utf-16").splitlines()
    except (UnicodeError, OSError):
        return set_path.read_text(encoding="utf-8", errors="replace").splitlines()


def _preflight_expert(instance_path: Path, mt5_cfg: Mapping[str, Any]) -> None:
    ea = mt5_cfg.get("ea_name")
    if ea:
        preflight.resolve_expert_ex5(instance_path, str(ea))


def _require_report(paths: TesterPaths, res: MT5RunResult) -> None:
    preflight.require_optimization_report(
        paths.report_path,
        duration_seconds=res.duration_seconds,
        log_path=paths.log_path,
    )


def launch_and_parse(
    *,
    instance_path: Path,
    paths: TesterPaths,
    job: dict[str, Any],
    mt5_cfg: Mapping[str, Any],
    timeout: int,
    tester_inputs: list[str] | None,
) -> dict[str, Any]:
    _preflight_expert(instance_path, mt5_cfg)
    ini_generator.generate_ini(
        job,
        paths.ini_path,
        paths.set_path,
        paths.report_path,
        mt5_config=mt5_cfg,
        tester_inputs=tester_inputs,
    )
    res = launcher.run_mt5_batch(
        instance_path,
        paths.ini_path,
        timeout,
        log_path=paths.log_path,
    )
    if not res.success:
        raise MT5ExecutionError(
            f"MT5 leg failed (rc={res.return_code}): {res.error_message}"
        )
    _require_report(paths, res)
    return html_parser.parse_mt5_html_report(paths.report_path)


def launch_optimization_and_parse_passes(
    *,
    instance_path: Path,
    paths: TesterPaths,
    job: dict[str, Any],
    mt5_cfg: Mapping[str, Any],
    timeout: int,
    tester_inputs: list[str],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    _preflight_expert(instance_path, mt5_cfg)
    ini_generator.generate_ini(
        job,
        paths.ini_path,
        paths.set_path,
        paths.report_path,
        mt5_config=mt5_cfg,
        tester_inputs=tester_inputs,
    )
    res = launcher.run_mt5_batch(
        instance_path,
        paths.ini_path,
        timeout,
        log_path=paths.log_path,
    )
    if not res.success:
        raise MT5ExecutionError(
            f"MT5 leg failed (rc={res.return_code}): {res.error_message}"
        )
    _require_report(paths, res)
    metrics = html_parser.parse_mt5_html_report(paths.report_path)
    passes = html_parser.parse_mt5_optimization_passes(paths.report_path)
    return metrics, passes
