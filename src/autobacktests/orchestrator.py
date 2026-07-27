"""Subprocess entry point — runs the full autobacktests pipeline for one test."""

from __future__ import annotations

import argparse
import json
import logging
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from utils.config_loader import REPO_ROOT, load_mt5_instances_config, load_scoring_config, load_yaml
from utils.exceptions import ConfigError, MT5ResearchError

from autobacktests.excel_export import build_workbook, copy_workbook_to_exports
from autobacktests.pptx_export import build_pptx, copy_pptx_to_exports
from autobacktests.folder import read_config
from autobacktests.pipeline import (
    pick_best_overall,
    pick_best_robust,
    rank_wfa_candidates,
    run_baseline_phase,
    run_ohlc_phase,
    run_tick_validation,
    run_wfa_phase,
    select_top_for_tick,
    select_top_for_wfa,
)
from autobacktests.pipeline.modes import (
    effective_screening_model,
    pipeline_metadata,
    should_skip_tick_validation,
)
from autobacktests.pipeline.selection import (
    screening_passes_to_wfa_candidates,
)
from autobacktests.pipeline.wfa import (
    check_wfa_window_fits,
    effective_wfa_config,
    format_wfa_window_error,
)
from autobacktests.run_log import log_event
from autobacktests.status import (
    CancelRequested,
    acquire_lock,
    append_log,
    check_cancel,
    clear_cancel,
    is_locked_by_alive_process,
    read_status,
    release_lock,
    write_status,
)

log = logging.getLogger("autobacktests")

_DEFAULT_TIMEOUT_SECONDS = 7200
_DEFAULT_TICK_REAL_TIMEOUT_SECONDS = 28800


# region agent log
def _agent_debug_log(
    folder: Path,
    *,
    hypothesis_id: str,
    location: str,
    message: str,
    data: dict,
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


def _pick_mt5_instance(config: dict) -> tuple[Path, str]:
    try:
        cfg = load_mt5_instances_config()
    except ConfigError as e:
        raise MT5ResearchError(f"could not load mt5_instances.yaml: {e}") from e

    wanted_id = config.get("mt5_instance_id")
    instances = cfg.get("instances") or []
    enabled = [
        inst for inst in instances
        if isinstance(inst, dict) and inst.get("enabled")
    ]
    if wanted_id:
        matched = [i for i in enabled if i.get("id") == wanted_id]
        if not matched:
            available = sorted(
                str(i.get("id"))
                for i in enabled
                if i.get("id")
            )
            raise MT5ResearchError(
                f"requested MT5 instance {wanted_id!r} is not enabled or declared; "
                f"enabled instances: {available}"
            )
        enabled = matched

    for inst in enabled:
        path = inst.get("path")
        if not path:
            continue
        p = Path(path)
        if not p.is_absolute():
            p = REPO_ROOT / p
        if not p.is_dir():
            raise MT5ResearchError(
                f"MT5 instance {inst.get('id')} path does not exist: {p}"
            )
        iid = str(inst.get("id") or "default")
        return p, iid
    raise MT5ResearchError(
        "no enabled MT5 instance in mt5_instances.yaml — set `enabled: true` on one."
    )


def _resolve_strategy_cfg_path(ea_id: str) -> Path:
    p = REPO_ROOT / "strategies" / ea_id / "config.yaml"
    if not p.is_file():
        raise ConfigError(f"strategy YAML not found for EA {ea_id!r}: expected at {p}")
    return p


def _persist_wfa_results(folder: Path, wfa_results: list) -> None:
    payload = {
        "candidates": [
            r.to_dict() if hasattr(r, "to_dict") else r
            for r in wfa_results
        ],
    }
    (folder / "wfa_results.json").write_text(
        json.dumps(payload, indent=2, default=str, ensure_ascii=False),
        encoding="utf-8",
    )


def _record_warning(
    folder: Path,
    warnings: list[str],
    message: str,
    *,
    outcome: str | None = None,
) -> str:
    """Append a warning, log it, and optionally bump outcome severity."""
    warnings.append(message)
    append_log(folder, f"[warn] {message}")
    return outcome or "no_data"


def _finalize_run(
    folder: Path,
    config: dict[str, Any],
    *,
    ohlc_pass_count: int,
    top_ohlc: list[dict[str, Any]],
    tick_dicts: list[dict[str, Any]],
    wfa_dicts: list[dict[str, Any]],
    warnings: list[str],
    outcome: str,
    fatal_error: str | None,
) -> None:
    """Always build export artefacts and mark the run done (possibly degraded)."""
    folder = Path(folder)
    write_status(
        folder,
        phase="excel",
        progress_pct=95,
        phase_detail="building artefacts",
        outcome=outcome,
        warnings=warnings,
        error=fatal_error,
        degraded=outcome != "completed",
    )

    try:
        scoring_cfg = load_scoring_config()
    except ConfigError:
        scoring_cfg = {}

    best = pick_best_overall(wfa_dicts, scoring_cfg) if wfa_dicts else None
    best_robust = pick_best_robust(wfa_dicts, scoring_cfg) if wfa_dicts else None
    ranked = rank_wfa_candidates(wfa_dicts, scoring_cfg) if wfa_dicts else []

    wfa_path = folder / "wfa_results.json"
    if not wfa_path.is_file():
        _persist_wfa_results(folder, wfa_dicts)

    rankings_path = folder / "candidate_rankings.json"
    rankings_path.write_text(
        json.dumps(ranked, indent=2, default=str, ensure_ascii=False),
        encoding="utf-8",
    )

    cycles_per_cand = max((len(c.get("cycles") or []) for c in wfa_dicts), default=0)
    excel_data = {
        "config": config,
        "counts": {
            "ohlc_passes": ohlc_pass_count,
            "top_ohlc_kept": len(top_ohlc),
            "tick_candidates": len(tick_dicts),
            "wfa_candidates": len(wfa_dicts),
            "wfa_cycles_per_cand": cycles_per_cand,
        },
        "top_passes": top_ohlc,
        "tick_results": tick_dicts,
        "wfa_results": wfa_dicts,
        "best_wfa": best,
        "best_robust_wfa": best_robust,
        "candidate_rankings": ranked,
    }

    excel_path = folder / "results.xlsx"
    export_path = folder / "results.xlsx"
    pptx_path = folder / "results.pptx"
    pptx_export_path = folder / "results.pptx"

    try:
        build_workbook(excel_data, excel_path)
        append_log(folder, f"[excel] written to {excel_path.name}")
        export_path = copy_workbook_to_exports(config["run_id"], excel_path)
        append_log(folder, f"[excel] exported to {export_path.relative_to(REPO_ROOT)}")
    except Exception as e:  # noqa: BLE001
        log.exception("excel export failed")
        _record_warning(folder, warnings, f"Excel export failed: {type(e).__name__}: {e}")
        if outcome == "completed":
            outcome = "error"

    try:
        build_pptx(excel_data, pptx_path)
        pptx_export_path = copy_pptx_to_exports(config["run_id"], pptx_path)
        append_log(folder, f"[pptx] exported to {pptx_export_path.relative_to(REPO_ROOT)}")
    except Exception as e:  # noqa: BLE001
        log.exception("pptx export failed")
        _record_warning(folder, warnings, f"PPTX export failed: {type(e).__name__}: {e}")
        if outcome == "completed":
            outcome = "error"

    try:
        from autobacktests.run_report import persist_test_report

        report_path = persist_test_report(folder)
        append_log(folder, f"[report] written to {report_path.name}")
    except Exception as e:  # noqa: BLE001
        log.exception("report generation failed")
        _record_warning(folder, warnings, f"Report generation failed: {type(e).__name__}: {e}")
        if outcome == "completed":
            outcome = "error"

    try:
        from autobacktests.analytics import persist_run_analytics

        analytics_path = persist_run_analytics(folder)
        append_log(folder, f"[analytics] written to {analytics_path.name}")
    except Exception as e:  # noqa: BLE001
        log.exception("analytics generation failed")
        _record_warning(folder, warnings, f"Analytics generation failed: {type(e).__name__}: {e}")
        if outcome == "completed":
            outcome = "error"

    try:
        from autobacktests.provenance import finalize_provenance

        provenance_path = finalize_provenance(
            folder,
            outcome=outcome,
            error=fatal_error,
        )
        if provenance_path is not None:
            append_log(folder, f"[provenance] finalized at {provenance_path.name}")
    except Exception as e:  # noqa: BLE001
        log.exception("provenance finalization failed")
        _record_warning(
            folder,
            warnings,
            f"Provenance finalization failed: {type(e).__name__}: {e}",
        )
        fatal_error = fatal_error or f"Provenance finalization failed: {e}"
        outcome = "error"

    try:
        from autobacktests.research_store import build_research_bundle

        bundle_path = build_research_bundle(folder)
        try:
            rel = bundle_path.relative_to(folder.resolve())
        except ValueError:
            rel = bundle_path.name
        append_log(folder, f"[data] research bundle at {rel}")
    except Exception as e:  # noqa: BLE001
        log.exception("research bundle failed")
        _record_warning(folder, warnings, f"Research bundle failed: {type(e).__name__}: {e}")
        if outcome == "completed":
            outcome = "error"

    write_status(
        folder,
        phase="done",
        progress_pct=100,
        phase_detail="finished",
        outcome=outcome,
        warnings=warnings,
        error=fatal_error,
        degraded=outcome != "completed",
        excel_path=str(excel_path) if excel_path.is_file() else None,
        excel_export_path=str(export_path) if Path(export_path).is_file() else None,
        pptx_export_path=str(pptx_export_path) if Path(pptx_export_path).is_file() else None,
        best_candidate_id=(best or {}).get("candidate_id"),
        best_robust_candidate_id=(best_robust or {}).get("candidate_id"),
    )

    try:
        from autobacktests.queue import dispatch_once

        dispatch_once()
    except Exception:  # noqa: BLE001
        log.exception("dispatch_once after finalize failed")


def run_one_test(folder: Path) -> int:
    folder = Path(folder)
    if not (folder / "config.json").is_file():
        print(f"config.json missing in {folder}", file=sys.stderr)
        return 2

    config = read_config(folder)
    try:
        from autobacktests.provenance import initialize_provenance

        initialize_provenance(folder, config)
    except Exception as e:  # noqa: BLE001
        err = f"Provenance initialization failed: {type(e).__name__}: {e}"
        write_status(
            folder,
            phase="failed",
            progress_pct=0,
            phase_detail="provenance initialization failed",
            error=err,
        )
        append_log(folder, f"[provenance] {err}")
        return 3
    screening_override = effective_screening_model(config)
    if screening_override:
        config = {**config, "screening_model": screening_override}
    skip_tick = should_skip_tick_validation(config)
    pipe_meta = pipeline_metadata(config)
    instance_id = str(config.get("mt5_instance_id") or "")

    warnings: list[str] = []
    outcome = "completed"
    fatal_error: str | None = None
    ohlc_pass_count = 0
    top_ohlc: list[dict[str, Any]] = []
    tick_dicts: list[dict[str, Any]] = []
    wfa_dicts: list[dict[str, Any]] = []
    skip_wfa = False
    lock_held = False
    instance_path: Path | None = None

    # region agent log
    _agent_debug_log(
        folder,
        hypothesis_id="H2,H4",
        location="orchestrator.py:run_one_test:mode_resolved",
        message="pipeline mode resolved",
        data={
            "pipeline_mode": config.get("pipeline_mode"),
            "screening_model": config.get("screening_model"),
            "validation_model": config.get("validation_model"),
            "skip_tick_validation": skip_tick,
            "pipe_meta": pipe_meta,
            "mt5_timeout_seconds": config.get("mt5_timeout_seconds", _DEFAULT_TIMEOUT_SECONDS),
            "date_range": [config.get("start_date"), config.get("end_date")],
            "top_pct": config.get("top_pct"),
            "wfa_pct": config.get("wfa_pct"),
            "max_tick_candidates": config.get("max_tick_candidates"),
            "max_wfa_candidates": config.get("max_wfa_candidates"),
        },
    )
    # endregion

    try:
        instance_path, resolved_id = _pick_mt5_instance(config)
        instance_id = instance_id or resolved_id
    except MT5ResearchError as e:
        msg = str(e)
        fatal_error = msg
        outcome = _record_warning(folder, warnings, msg, outcome="error")
        instance_path = None

    if instance_path is not None:
        try:
            acquire_lock(instance_id)
            lock_held = True
        except RuntimeError as e:
            prior = read_status(folder) or {}
            if prior.get("phase") in ("queued", "dispatching"):
                append_log(folder, f"[queue] instance busy — re-queued: {e}")
                write_status(
                    folder,
                    phase="queued",
                    progress_pct=0,
                    phase_detail="waiting for MT5 instance (busy)",
                    error=None,
                    spawn_pid=None,
                    pid=None,
                )
                return 4
            msg = str(e)
            fatal_error = msg
            outcome = _record_warning(folder, warnings, msg, outcome="error")

    if instance_path is None or not lock_held:
        _finalize_run(
            folder,
            config,
            ohlc_pass_count=ohlc_pass_count,
            top_ohlc=top_ohlc,
            tick_dicts=tick_dicts,
            wfa_dicts=wfa_dicts,
            warnings=warnings,
            outcome=outcome,
            fatal_error=fatal_error,
        )
        return 0

    clear_cancel(folder)
    write_status(
        folder,
        phase="baseline",
        pid=os.getpid(),
        progress_pct=0,
        phase_detail="initializing mandatory baseline",
        error=None,
        mt5_instance_id=instance_id,
    )
    log_event(folder, "init", pid=os.getpid(), test_folder=str(folder))

    cancelled = False
    try:
        from autobacktests.params import apply_test_params_to_strategy
        from autobacktests.pipeline.selection_summary import (
            format_selection_failure_message,
            summarize_ohlc_passes,
        )

        strategy_cfg_path = _resolve_strategy_cfg_path(config["ea"])
        strategy_cfg = load_yaml(strategy_cfg_path)
        overrides = config.get("param_overrides")
        strategy_cfg = apply_test_params_to_strategy(strategy_cfg, config["ea"], overrides)
        param_count = len(strategy_cfg.get("parameters") or [])
        append_log(
            folder,
            f"[init] strategy params applied: {param_count} "
            f"({'dashboard overrides' if overrides else 'normalized YAML'})",
        )

        default_timeout = (
            _DEFAULT_TICK_REAL_TIMEOUT_SECONDS
            if skip_tick
            else _DEFAULT_TIMEOUT_SECONDS
        )
        timeout = int(config.get("mt5_timeout_seconds") or default_timeout)
        append_log(folder, f"[init] MT5 instance {instance_id}: {instance_path}")
        append_log(folder, f"[init] MT5 timeout: {timeout}s")

        from autobacktests.provenance import (
            record_baseline,
            record_baseline_failure,
            record_execution_context,
        )

        record_execution_context(
            folder,
            strategy_config_path=strategy_cfg_path,
            strategy_cfg=strategy_cfg,
            instance_path=instance_path,
            instance_id=instance_id,
        )
        check_cancel(folder)
        write_status(
            folder,
            phase="baseline",
            progress_pct=2,
            phase_detail="running fixed parameters on 100% real ticks",
        )
        try:
            baseline_result = run_baseline_phase(
                folder,
                config,
                strategy_cfg=strategy_cfg,
                instance_path=instance_path,
                timeout=timeout,
            )
            record_baseline(folder, baseline_result)
        except Exception as baseline_error:
            record_baseline_failure(folder, baseline_error)
            raise

        wfa_cfg = effective_wfa_config(config)
        fits, info = check_wfa_window_fits(
            config["start_date"], config["end_date"], wfa_cfg=wfa_cfg,
        )
        if not fits:
            skip_wfa = True
            outcome = _record_warning(
                folder,
                warnings,
                format_wfa_window_error(info),
                outcome=outcome if outcome != "completed" else "no_data",
            )

        check_cancel(folder)
        write_status(
            folder,
            phase="ohlc_opti",
            progress_pct=12,
            phase_detail="running genetic optimization",
        )
        append_log(
            folder,
            f"[init] pipeline_mode={pipe_meta['pipeline_mode']} "
            f"screening_model={pipe_meta['screening_model']}",
        )

        ohlc_result = None
        try:
            ohlc_result = run_ohlc_phase(
                folder,
                config,
                strategy_cfg=strategy_cfg,
                instance_path=instance_path,
                timeout=timeout,
            )
            ohlc_pass_count = len(ohlc_result.passes)
        except Exception as e:  # noqa: BLE001
            msg = f"{type(e).__name__}: {e}"
            fatal_error = fatal_error or msg
            outcome = _record_warning(folder, warnings, msg, outcome="error")
            skip_wfa = True

        check_cancel(folder)

        if ohlc_result is not None:
            ohlc_summary = summarize_ohlc_passes(ohlc_result.passes)
            fallback_if_empty = bool(config.get("fallback_if_empty", False))
            append_log(
                folder,
                f"[select] OHLC passes: {ohlc_summary['total_passes']} total, "
                f"{ohlc_summary['passed_filters']} passed filters",
            )

            write_status(
                folder,
                phase="selection",
                progress_pct=30,
                phase_detail="selecting top % for tick" if not skip_tick
                else "selecting top % for WFA (tick-real opti)",
            )
            top_ohlc = select_top_for_tick(
                ohlc_result.passes,
                percent=float(config["top_pct"]),
                max_n=int(config["max_tick_candidates"]),
                fallback_if_empty=fallback_if_empty,
            )

            selection_summary = {
                **ohlc_summary,
                **pipe_meta,
                "fallback_if_empty": fallback_if_empty,
                "selected_count": len(top_ohlc),
                "top_pct": float(config["top_pct"]),
                "max_tick_candidates": int(config["max_tick_candidates"]),
            }
            (folder / "ohlc").mkdir(parents=True, exist_ok=True)
            (folder / "ohlc" / "selection_summary.json").write_text(
                json.dumps(selection_summary, indent=2, default=str, ensure_ascii=False),
                encoding="utf-8",
            )

            if not top_ohlc:
                skip_wfa = True
                outcome = _record_warning(
                    folder,
                    warnings,
                    format_selection_failure_message(
                        selection_summary,
                        fallback_if_empty=fallback_if_empty,
                        selected_count=0,
                    ),
                    outcome=outcome if outcome != "completed" else "no_data",
                )
            else:
                append_log(folder, f"[select] top screening kept: {len(top_ohlc)} candidates")
                check_cancel(folder)

                wfa_pct = float(config.get("wfa_pct", 30))

                if skip_tick:
                    append_log(
                        folder,
                        "[tick] validation skipped — candidates come from tick-real optimization",
                    )
                    pseudo_ticks = screening_passes_to_wfa_candidates(top_ohlc)
                    tick_dir = folder / "tick"
                    tick_dir.mkdir(parents=True, exist_ok=True)
                    (tick_dir / "direct_from_screening.json").write_text(
                        json.dumps(pseudo_ticks, indent=2, default=str, ensure_ascii=False),
                        encoding="utf-8",
                    )
                    tick_dicts = pseudo_ticks
                    write_status(
                        folder,
                        phase="selection",
                        progress_pct=65,
                        phase_detail=f"{len(tick_dicts)} candidates ready for WFA (no tick leg)",
                    )
                    wfa_candidates = (
                        [] if skip_wfa
                        else select_top_for_wfa(
                            tick_dicts,
                            percent=wfa_pct,
                            max_n=int(config["max_wfa_candidates"]),
                        )
                    )
                else:
                    write_status(
                        folder,
                        phase="tick_validation",
                        progress_pct=35,
                        phase_detail=f"0 / {len(top_ohlc)} tick backtests",
                    )

                    def _tick_progress(i, total):
                        check_cancel(folder)
                        pct = 35 + int((i / total) * 30)
                        try:
                            write_status(
                                folder,
                                progress_pct=pct,
                                phase_detail=f"{i} / {total} tick backtests",
                            )
                        except OSError as e:
                            append_log(folder, f"[status] tick progress update skipped: {e}")

                    try:
                        tick_results = run_tick_validation(
                            folder,
                            config,
                            top_ohlc,
                            strategy_cfg=strategy_cfg,
                            instance_path=instance_path,
                            timeout=timeout,
                            progress_cb=_tick_progress,
                        )
                        tick_dicts = [t.to_dict() for t in tick_results]
                    except Exception as e:  # noqa: BLE001
                        msg = f"Tick validation failed: {type(e).__name__}: {e}"
                        fatal_error = fatal_error or msg
                        skip_wfa = True
                        outcome = _record_warning(folder, warnings, msg, outcome="error")
                        tick_dicts = []

                    check_cancel(folder)
                    wfa_candidates = (
                        [] if skip_wfa
                        else select_top_for_wfa(
                            tick_dicts,
                            percent=wfa_pct,
                            max_n=int(config["max_wfa_candidates"]),
                        )
                    )

                append_log(
                    folder,
                    f"[select] WFA kept {len(wfa_candidates)} candidates "
                    f"({wfa_pct}% of {len(tick_dicts)} source results, "
                    f"cap {config['max_wfa_candidates']})",
                )
                if not wfa_candidates and not skip_wfa:
                    skip_wfa = True
                    outcome = _record_warning(
                        folder,
                        warnings,
                        "0 candidat eligible pour le WFA — WFA saute.",
                        outcome=outcome if outcome != "completed" else "no_data",
                    )

                if wfa_candidates and not skip_wfa:
                    write_status(
                        folder,
                        phase="wfa",
                        progress_pct=70,
                        phase_detail="0 cycles done",
                    )

                    def _wfa_progress(step, total):
                        check_cancel(folder)
                        pct = 70 + int((step / total) * 25)
                        try:
                            write_status(
                                folder,
                                progress_pct=pct,
                                phase_detail=f"{step} / {total} cycles done",
                            )
                        except OSError as e:
                            append_log(folder, f"[status] WFA progress update skipped: {e}")

                    try:
                        wfa_results = run_wfa_phase(
                            folder,
                            config,
                            wfa_candidates,
                            strategy_cfg=strategy_cfg,
                            instance_path=instance_path,
                            timeout=timeout,
                            progress_cb=_wfa_progress,
                        )
                        wfa_dicts = [w.to_dict() for w in wfa_results]
                        _persist_wfa_results(folder, wfa_dicts)
                    except Exception as e:  # noqa: BLE001
                        msg = f"WFA phase failed: {type(e).__name__}: {e}"
                        fatal_error = fatal_error or msg
                        outcome = _record_warning(folder, warnings, msg, outcome="error")
                        wfa_dicts = []

                    check_cancel(folder)

    except CancelRequested:
        write_status(folder, phase="cancelled", phase_detail="cancelled by user", error=None)
        clear_cancel(folder)
        cancelled = True
        return 4
    except Exception as e:  # noqa: BLE001
        err = f"{type(e).__name__}: {e}"
        log.exception("run_one_test pipeline error")
        fatal_error = fatal_error or err
        outcome = _record_warning(folder, warnings, err, outcome="error")
    finally:
        if lock_held:
            release_lock(instance_id)

    if not cancelled:
        _finalize_run(
            folder,
            config,
            ohlc_pass_count=ohlc_pass_count,
            top_ohlc=top_ohlc,
            tick_dicts=tick_dicts,
            wfa_dicts=wfa_dicts,
            warnings=warnings,
            outcome=outcome,
            fatal_error=fatal_error,
        )
    return 0


def spawn_runner(folder: Path) -> int:
    folder = Path(folder).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    log_f = open(folder / "runner.log", "a", encoding="utf-8")
    cmd = [sys.executable, "-m", "autobacktests", "run", str(folder)]
    env = os.environ.copy()
    src = REPO_ROOT / "src"
    env["PYTHONPATH"] = f"{src}{os.pathsep}{REPO_ROOT}"
    creationflags = 0
    if sys.platform == "win32":
        creationflags = 0x00000008 | 0x00000200
    proc = subprocess.Popen(
        cmd,
        cwd=str(REPO_ROOT),
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=log_f,
        stderr=subprocess.STDOUT,
        creationflags=creationflags,
        close_fds=True,
    )
    return proc.pid


def retry_test(folder: Path) -> int:
    import shutil
    folder = Path(folder).resolve()
    if not (folder / "config.json").is_file():
        raise FileNotFoundError(f"config.json missing in {folder}")
    locked, holder = is_locked_by_alive_process()
    if locked:
        raise RuntimeError(f"a test is running (pid={holder})")
    for entry in folder.iterdir():
        if entry.name == "config.json":
            continue
        if entry.is_dir():
            shutil.rmtree(entry, ignore_errors=True)
        else:
            try:
                entry.unlink()
            except OSError:
                pass
    for sub in ("baseline", "ohlc", "tick", "wfa"):
        (folder / sub).mkdir(exist_ok=True)
    return spawn_runner(folder)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="MT5 autobacktests runner")
    sub = parser.add_subparsers(dest="command")
    run_p = sub.add_parser("run", help="Run one test folder end-to-end")
    run_p.add_argument("folder", help="Test folder containing config.json")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s | %(message)s",
    )
    if args.command == "run":
        return run_one_test(Path(args.folder))
    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
