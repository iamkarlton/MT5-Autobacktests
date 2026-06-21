"""Build interactive analytics payload for a finished (or partial) test run."""

from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

import numpy as np
import pandas as pd

from autobacktests.copy_fr import build_guided_summary
from autobacktests.pipeline.selection import pick_best_overall, pick_best_robust
from autobacktests.run_report import (
    _acceptance_criteria_lines,
    _build_copy_params,
    _decision,
    _recommended_action,
    _verdict,
    gather_run_report_data,
)
from autobacktests.wfa_preview import build_wfa_preview
from parsing.equity_curve import compute_equity_metrics, extract_equity_curve_from_report
from parsing.html_parser import find_deals_table
from scoring import filters as filters_mod
from utils.config_loader import load_filters_config, load_scoring_config
from utils.exceptions import ConfigError

ANALYTICS_FILENAME = "analytics.json"
_MAX_EQUITY_POINTS = 800
_MAX_OHLC_SCATTER = 500
_MAX_EQUITY_SERIES = 4
_RETURN_BINS = 20


def _read_json(path: Path) -> Any:
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _safe_float(v: Any) -> float | None:
    if v is None or v == "":
        return None
    try:
        f = float(v)
        if math.isnan(f) or math.isinf(f):
            return None
        return f
    except (TypeError, ValueError):
        return None


def _downsample_series(df: pd.DataFrame, max_points: int) -> pd.DataFrame:
    if len(df) <= max_points:
        return df
    idx = np.linspace(0, len(df) - 1, max_points, dtype=int)
    return df.iloc[idx].reset_index(drop=True)


def _series_from_report(report_path: Path) -> dict[str, Any] | None:
    if not report_path.is_file():
        return None
    eq_df = extract_equity_curve_from_report(report_path)
    if eq_df is None or eq_df.empty:
        return None

    col = "equity" if "equity" in eq_df.columns else "balance"
    series = pd.to_numeric(eq_df[col], errors="coerce").dropna()
    if series.empty:
        return None

    running_peak = series.cummax()
    drawdown_pct = (series - running_peak) / running_peak.replace(0, np.nan) * 100.0

    out_df = pd.DataFrame({
        "balance": pd.to_numeric(eq_df.get("balance", series), errors="coerce"),
        "equity": series,
        "drawdown_pct": drawdown_pct,
    })
    if "time" in eq_df.columns:
        out_df["time"] = eq_df["time"].astype(str)

    out_df = _downsample_series(out_df, _MAX_EQUITY_POINTS)
    points = []
    for _, row in out_df.iterrows():
        pt: dict[str, Any] = {
            "balance": _safe_float(row.get("balance")),
            "equity": _safe_float(row.get("equity")),
            "drawdown_pct": _safe_float(row.get("drawdown_pct")),
        }
        if "time" in row and pd.notna(row["time"]):
            pt["time"] = str(row["time"])
        points.append(pt)

    metrics = compute_equity_metrics(eq_df)
    monthly_returns: list[dict[str, Any]] = []
    return_distribution: dict[str, Any] = {"bins": [], "counts": []}

    if "time" in eq_df.columns and len(series) > 1:
        tdf = eq_df.copy()
        tdf["time"] = pd.to_datetime(tdf["time"], errors="coerce")
        tdf = tdf[tdf["time"].notna()].sort_values("time")
        if not tdf.empty:
            tdf["val"] = pd.to_numeric(tdf[col], errors="coerce")
            tdf = tdf[tdf["val"].notna()]
            if len(tdf) > 1:
                monthly = tdf.set_index("time")["val"].resample("ME").last().pct_change().dropna()
                monthly_returns = [
                    {"month": idx.strftime("%Y-%m"), "return_pct": round(float(v) * 100, 4)}
                    for idx, v in monthly.items()
                ]

    if len(series) > 2:
        rets = series.pct_change().dropna()
        if not rets.empty:
            counts, edges = np.histogram(rets.values, bins=_RETURN_BINS)
            return_distribution = {
                "bins": [round(float(edges[i]), 6) for i in range(len(edges) - 1)],
                "counts": [int(c) for c in counts],
            }

    return {
        "source": str(report_path),
        "has_deals": True,
        "points": points,
        "metrics": metrics,
        "monthly_returns": monthly_returns,
        "return_distribution": return_distribution,
    }


def _optimized_param_names(strategy_params: list[Mapping[str, Any]] | None) -> list[str]:
    names: list[str] = []
    for p in strategy_params or []:
        if not isinstance(p, Mapping):
            continue
        if p.get("optimize"):
            names.append(str(p.get("name")))
    return names[:6]


def _ohlc_scatter_sample(
    passes: list[Mapping[str, Any]],
    opt_names: list[str],
    *,
    max_n: int = _MAX_OHLC_SCATTER,
) -> list[dict[str, Any]]:
    if not passes:
        return []
    ranked = sorted(
        passes,
        key=lambda p: p.get("final_score") or float("-inf"),
        reverse=True,
    )[:max_n]
    out: list[dict[str, Any]] = []
    for i, p in enumerate(ranked):
        m = p.get("metrics") or {}
        params = p.get("params") or {}
        row: dict[str, Any] = {
            "idx": i,
            "final_score": p.get("final_score"),
            "profit_factor": m.get("profit_factor"),
            "drawdown_pct": m.get("drawdown_pct") or m.get("equity_drawdown_pct"),
            "trades": m.get("trades"),
            "net_profit": m.get("net_profit"),
            "passed_filters": p.get("passed_filters"),
            "filter_reasons": p.get("filter_reasons") or [],
        }
        for name in opt_names:
            if name in params:
                row[f"param_{name}"] = params[name]
        out.append(row)
    return out


def _param_sensitivity(
    passes: list[Mapping[str, Any]],
    opt_names: list[str],
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for name in opt_names:
        buckets: dict[str, list[float]] = {}
        for p in passes:
            params = p.get("params") or {}
            if name not in params:
                continue
            key = str(params[name])
            score = p.get("final_score")
            if score is None:
                continue
            buckets.setdefault(key, []).append(float(score))
        if not buckets:
            continue
        values = []
        for val, scores in sorted(buckets.items(), key=lambda kv: kv[0]):
            values.append({
                "value": val,
                "count": len(scores),
                "avg_score": round(sum(scores) / len(scores), 4),
                "max_score": round(max(scores), 4),
            })
        out.append({"param": name, "values": values})
    return out


def _tick_candidates(folder: Path, filters_cfg: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    tick_dir = folder / "tick"
    if not tick_dir.is_dir():
        return []
    direct_path = tick_dir / "direct_from_screening.json"
    if direct_path.is_file():
        rows = _read_json(direct_path) or []
        if isinstance(rows, list):
            out: list[dict[str, Any]] = []
            for row in rows:
                if not isinstance(row, dict):
                    continue
                metrics = row.get("tick_metrics") or row.get("metrics") or {}
                out.append({
                    "candidate_id": row.get("candidate_id"),
                    "params": row.get("params") or {},
                    "params_partial": row.get("params") or {},
                    "params_audit": {},
                    "metrics": {
                        "net_profit": metrics.get("net_profit"),
                        "profit_factor": metrics.get("profit_factor"),
                        "drawdown_pct": metrics.get("drawdown_pct"),
                        "trades": metrics.get("trades"),
                    },
                    "passed_filters": row.get("passed_filters", 1),
                    "filter_reasons": [],
                    "eligible_for_wfa": True,
                    "error": row.get("error") or "",
                    "report_path": None,
                    "from_screening_optimization": True,
                })
            return out
    out: list[dict[str, Any]] = []
    for cand_dir in sorted(tick_dir.glob("candidate_*")):
        cid = cand_dir.name.replace("candidate_", "")
        try:
            candidate_id = int(cid)
        except ValueError:
            candidate_id = cid
        partial_path = cand_dir / "params_partial.json"
        full_path = cand_dir / "params.json"
        audit_path = cand_dir / "params_audit.json"
        params = _read_json(full_path) or {}
        partial = _read_json(partial_path) or params
        audit = _read_json(audit_path) or {}

        metrics: dict[str, Any] = {}
        err = ""
        report_path = cand_dir / "report.html"
        if report_path.is_file():
            from parsing.html_parser import parse_mt5_html_report
            try:
                metrics = parse_mt5_html_report(report_path)
            except Exception:  # noqa: BLE001
                metrics = {}
        error_doc = _read_json(cand_dir / "error.json")
        if error_doc:
            err = str(error_doc.get("error") or "")

        passed, reasons = filters_mod.apply_hard_filters(metrics, filters_cfg)
        eligible = passed and metrics.get("profit_factor") is not None

        out.append({
            "candidate_id": candidate_id,
            "params": params,
            "params_partial": partial,
            "params_audit": audit,
            "metrics": {
                "net_profit": metrics.get("net_profit"),
                "profit_factor": metrics.get("profit_factor"),
                "drawdown_pct": metrics.get("drawdown_pct") or metrics.get("equity_drawdown_pct"),
                "trades": metrics.get("trades"),
                "expected_payoff": metrics.get("expected_payoff"),
            },
            "passed_filters": int(passed),
            "filter_reasons": reasons,
            "eligible_for_wfa": eligible,
            "error": err,
            "report_path": str(report_path.relative_to(folder)) if report_path.is_file() else None,
        })
    return out


def _pipeline_notices(sel: Mapping[str, Any], cfg: Mapping[str, Any]) -> dict[str, list[str]]:
    skip_tick = bool(sel.get("tick_validation_skipped") or cfg.get("skip_tick_validation"))
    screening = str(sel.get("screening_model") or cfg.get("screening_model") or "1_min_ohlc")
    if skip_tick or screening == "every_tick_real":
        return {
            "fr": [
                "Optimisation en ticks réels (every_tick_real) — pas d'étape tick séparée.",
                "Les candidats WFA viennent directement des passes d'optimisation.",
                "WFA strict = paramètres optimisés testés tels quels en OOS.",
                "Le ranking research inclut des pénalités si WFA non validé.",
                "Le verdict robust exige passed_wfa = 1.",
            ],
        }
    return {
        "fr": [
            "OHLC = screening rapide (1_min_ohlc).",
            "Tick = validation every_tick_real sur les candidats retenus.",
            "WFA strict = paramètres tick testés tels quels en OOS.",
            "Le ranking research inclut des pénalités si WFA non validé.",
            "Le verdict robust exige passed_wfa = 1.",
        ],
    }


def _wfa_sections(wfa_dicts: list[Mapping[str, Any]]) -> tuple[list[dict], list[dict]]:
    cycles: list[dict[str, Any]] = []
    summaries: list[dict[str, Any]] = []
    for c in wfa_dicts:
        cid = c.get("candidate_id")
        summary = c.get("summary") or {}
        summaries.append({
            "candidate_id": cid,
            "passed_wfa": summary.get("passed_wfa"),
            "final_wfa_score": summary.get("final_wfa_score"),
            "total_oos_profit": summary.get("total_oos_profit"),
            "win_cycle_ratio": summary.get("win_cycle_ratio"),
            "max_oos_drawdown_pct": summary.get("max_oos_drawdown_pct"),
            "summary_reasons": c.get("summary_reasons") or [],
            "wfa_mode": c.get("wfa_mode"),
        })
        for cyc in c.get("cycles") or []:
            cycles.append({
                "candidate_id": cid,
                "cycle": cyc.get("cycle"),
                "train_start": cyc.get("train_start"),
                "train_end": cyc.get("train_end"),
                "test_start": cyc.get("test_start"),
                "test_end": cyc.get("test_end"),
                "oos_net_profit": cyc.get("oos_net_profit"),
                "oos_profit_factor": cyc.get("oos_profit_factor"),
                "oos_drawdown_pct": cyc.get("oos_drawdown_pct"),
                "oos_trades": cyc.get("oos_trades"),
                "passed_cycle": cyc.get("passed_cycle"),
                "is_oos_ratio": cyc.get("is_oos_ratio"),
            })
    return cycles, summaries


def _equity_series_for_run(
    folder: Path,
    wfa_dicts: list[Mapping[str, Any]],
    best_robust: Mapping[str, Any] | None,
    best_research: Mapping[str, Any] | None,
    tick_candidates: list[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    series: list[dict[str, Any]] = []
    seen_sources: set[str] = set()

    def _add(label: str, candidate_id: Any, report_rel: str | None) -> None:
        if not report_rel or report_rel in seen_sources:
            return
        path = folder / report_rel
        built = _series_from_report(path)
        if not built:
            return
        seen_sources.add(report_rel)
        series.append({
            "label": label,
            "candidate_id": candidate_id,
            **built,
        })

    if best_robust:
        cid = best_robust.get("candidate_id")
        cand_dir = folder / "wfa" / f"candidate_{int(cid):02d}" if cid is not None else None
        if cand_dir and cand_dir.is_dir():
            cycles = sorted(
                (best_robust.get("cycles") or []),
                key=lambda c: int(c.get("cycle") or 0),
            )
            if cycles:
                last = cycles[-1]
                cycle_n = int(last.get("cycle") or 1)
                rel = f"wfa/candidate_{int(cid):02d}/cycle_{cycle_n:02d}/test_report.html"
                _add("Best robust OOS", cid, rel)
        tick_match = next((t for t in tick_candidates if t.get("candidate_id") == cid), None)
        if tick_match and tick_match.get("report_path"):
            _add("Best robust tick", cid, str(tick_match["report_path"]))

    if best_research and best_research.get("candidate_id") != (best_robust or {}).get("candidate_id"):
        cid = best_research.get("candidate_id")
        tick_match = next((t for t in tick_candidates if t.get("candidate_id") == cid), None)
        if tick_match and tick_match.get("report_path"):
            _add("Best research tick", cid, str(tick_match["report_path"]))

    if not series and tick_candidates:
        first = tick_candidates[0]
        if first.get("report_path"):
            _add("Tick #1", first.get("candidate_id"), str(first["report_path"]))

    return series[:_MAX_EQUITY_SERIES]


def _pipeline_funnel(
    selection_summary: Mapping[str, Any],
    tick_candidates: list[Mapping[str, Any]],
    wfa_dicts: list[Mapping[str, Any]],
    rankings: list[Mapping[str, Any]],
) -> dict[str, Any]:
    tick_passed = sum(1 for t in tick_candidates if t.get("passed_filters"))
    tick_eligible = sum(1 for t in tick_candidates if t.get("eligible_for_wfa"))
    wfa_passed = sum(1 for w in wfa_dicts if (w.get("summary") or {}).get("passed_wfa") == 1)
    return {
        "ohlc": {
            "total_passes": selection_summary.get("total_passes", 0),
            "passed_filters": selection_summary.get("passed_filters", 0),
            "failed_filters": selection_summary.get("failed_filters", 0),
            "selected_count": selection_summary.get("selected_count", 0),
            "top_rejection_reasons": selection_summary.get("top_rejection_reasons") or {},
        },
        "tick": {
            "candidates_run": len(tick_candidates),
            "passed_filters": tick_passed,
            "eligible_for_wfa": tick_eligible,
            "rejected": [
                {
                    "candidate_id": t.get("candidate_id"),
                    "filter_reasons": t.get("filter_reasons") or [],
                }
                for t in tick_candidates
                if not t.get("eligible_for_wfa")
            ],
        },
        "wfa": {
            "candidates_run": len(wfa_dicts),
            "passed_wfa": wfa_passed,
            "fragile": sum(1 for r in rankings if r.get("status") == "fragile"),
            "rejected": sum(1 for r in rankings if r.get("status") == "rejected"),
        },
    }


def build_run_analytics(folder: Path, *, max_ohlc_sample: int = _MAX_OHLC_SCATTER) -> dict[str, Any]:
    """Aggregate analytics payload from on-disk run artefacts."""
    folder = Path(folder)
    from autobacktests.research_store import (
        ensure_research_bundle,
        load_diagnostics,
        load_manifest,
        load_run_summary,
    )

    bundle_manifest = load_manifest(folder)
    if bundle_manifest is None:
        ensure_research_bundle(folder)
        bundle_manifest = load_manifest(folder)
    bundle_summary = load_run_summary(folder)
    bundle_diagnostics = load_diagnostics(folder)

    report_data = gather_run_report_data(folder)
    cfg = report_data["config"]
    sel = report_data.get("selection_summary") or {}
    wfa_dicts = report_data.get("wfa_results") or []
    status = report_data.get("status") or {}
    run_warnings = list(report_data.get("warnings") or status.get("warnings") or [])
    run_outcome = str(report_data.get("outcome") or status.get("outcome") or "completed")
    run_degraded = bool(report_data.get("degraded")) or run_outcome != "completed"

    try:
        scoring_cfg = load_scoring_config()
    except ConfigError:
        scoring_cfg = {}

    try:
        filters_cfg = load_filters_config()
    except ConfigError:
        filters_cfg = {}

    best_research = pick_best_overall(wfa_dicts, scoring_cfg) if wfa_dicts else None
    best_robust = pick_best_robust(wfa_dicts, scoring_cfg) if wfa_dicts else None
    verdict_source = best_robust or best_research
    verdict = _verdict(verdict_source)
    decision_fr, decision_en = _decision(verdict)
    action_fr, action_en = _recommended_action(verdict)

    rankings_path = folder / "candidate_rankings.json"
    rankings = _read_json(rankings_path) or []

    passes_path = folder / "ohlc" / "passes.json"
    all_passes = _read_json(passes_path) or []
    if not isinstance(all_passes, list):
        all_passes = []

    overrides = cfg.get("param_overrides") or []
    opt_names = _optimized_param_names(overrides if isinstance(overrides, list) else [])

    tick_candidates = _tick_candidates(folder, filters_cfg)
    wfa_cycles, wfa_summaries = _wfa_sections(wfa_dicts)
    equity_series = _equity_series_for_run(
        folder, wfa_dicts, best_robust, best_research, tick_candidates,
    )

    wfa_preview = build_wfa_preview(cfg)
    crit_fr, _ = _acceptance_criteria_lines(report_data.get("wfa_config") or {})
    copy_params = _build_copy_params(verdict_source, verdict)

    best_summary = (verdict_source or {}).get("summary") or {}
    reasons = list((verdict_source or {}).get("summary_reasons") or [])

    data_coverage = {
        "ohlc_passes": len(all_passes),
        "tick_reports": sum(1 for t in tick_candidates if t.get("report_path")),
        "wfa_candidates": len(wfa_dicts),
        "equity_series": len(equity_series),
    }

    guided_summary = build_guided_summary(
        verdict=verdict,
        action_fr=action_fr,
        best_summary=best_summary,
        wfa_cfg=report_data.get("wfa_config") or {},
        selection_summary=sel,
        tick_candidates=tick_candidates,
        wfa_dicts=wfa_dicts,
        best_robust_id=(best_robust or {}).get("candidate_id"),
        best_research_id=(best_research or {}).get("candidate_id"),
        reasons=reasons,
    )

    return {
        "guided_summary": guided_summary,
        "meta": {
            "run_id": cfg.get("run_id", folder.name),
            "ea": cfg.get("ea"),
            "symbol": cfg.get("symbol"),
            "timeframe": cfg.get("timeframe"),
            "start_date": cfg.get("start_date"),
            "end_date": cfg.get("end_date"),
            "phase": status.get("phase"),
            "outcome": run_outcome,
            "degraded": run_degraded,
            "warnings": run_warnings,
            "wfa_mode": wfa_preview.get("wfa_mode"),
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "pipeline_counts": {
                "ohlc_passes": len(all_passes),
                "tick_candidates": len(tick_candidates),
                "wfa_candidates": len(wfa_dicts),
                "wfa_cycles": len(wfa_cycles),
            },
            "data_coverage": data_coverage,
            "research_bundle": bundle_manifest,
            "research_summary": bundle_summary,
            "research_diagnostics": bundle_diagnostics,
            "pipeline_mode": sel.get("pipeline_mode") or cfg.get("pipeline_mode"),
            "screening_model": sel.get("screening_model") or cfg.get("screening_model"),
            "tick_validation_skipped": sel.get("tick_validation_skipped"),
            "wfa_source": sel.get("wfa_source"),
        },
        "summary": {
            "verdict": verdict,
            "decision_fr": decision_fr,
            "decision_en": decision_en,
            "action_fr": action_fr,
            "action_en": action_en,
            "outcome": run_outcome,
            "degraded": run_degraded,
            "warnings": run_warnings,
            "error": status.get("error") or report_data.get("error"),
            "best_robust_candidate_id": (best_robust or {}).get("candidate_id"),
            "best_research_candidate_id": (best_research or {}).get("candidate_id"),
            "kpis": {
                "total_oos_profit": best_summary.get("total_oos_profit"),
                "max_oos_drawdown_pct": best_summary.get("max_oos_drawdown_pct"),
                "win_cycle_ratio": best_summary.get("win_cycle_ratio"),
                "final_wfa_score": best_summary.get("final_wfa_score"),
                "composite_score": (rankings[0] or {}).get("composite_score") if rankings else None,
                "passed_wfa": best_summary.get("passed_wfa"),
            },
            "reasons": reasons,
            "acceptance_criteria_fr": crit_fr,
        },
        "pipeline_funnel": _pipeline_funnel(sel, tick_candidates, wfa_dicts, rankings),
        "rankings": rankings,
        "wfa": {
            "timeline": wfa_preview,
            "cycles": wfa_cycles,
            "candidate_summaries": wfa_summaries,
        },
        "tick_validation": tick_candidates,
        "equity": {"series": equity_series},
        "ohlc_scatter": _ohlc_scatter_sample(all_passes, opt_names, max_n=max_ohlc_sample),
        "param_sensitivity": _param_sensitivity(all_passes, opt_names),
        "optimized_param_names": opt_names,
        "copy_params": copy_params,
        "notice": _pipeline_notices(sel, cfg),
    }


def persist_run_analytics(folder: Path) -> Path:
    folder = Path(folder)
    payload = build_run_analytics(folder)
    path = folder / ANALYTICS_FILENAME
    path.write_text(
        json.dumps(payload, indent=2, default=str, ensure_ascii=False),
        encoding="utf-8",
    )
    return path


def load_run_analytics(folder: Path) -> dict[str, Any] | None:
    path = Path(folder) / ANALYTICS_FILENAME
    if not path.is_file():
        return None
    return _read_json(path)


def get_or_build_run_analytics(folder: Path) -> dict[str, Any]:
    cached = load_run_analytics(folder)
    if cached is not None:
        return cached
    return build_run_analytics(folder)


# --- Lazy loaders (full passes, deals, heatmap) --------------------------------


def load_ohlc_passes_page(
    folder: Path,
    *,
    offset: int = 0,
    limit: int = 100,
    min_score: float | None = None,
    passed_only: bool = False,
) -> dict[str, Any]:
    from autobacktests.research_store import load_ohlc_passes_bundle

    bundle_rows = load_ohlc_passes_bundle(folder)
    if bundle_rows:
        passes = bundle_rows
    else:
        passes = _read_json(folder / "ohlc" / "passes.json") or []
        if not isinstance(passes, list):
            passes = []
    if min_score is not None:
        passes = [p for p in passes if (p.get("final_score") or 0) >= min_score]
    if passed_only:
        passes = [p for p in passes if p.get("passed_filters")]
    total = len(passes)
    page = passes[offset : offset + limit]
    return {"total": total, "offset": offset, "limit": limit, "items": page}


def load_deals_page(
    folder: Path,
    source: str,
    *,
    offset: int = 0,
    limit: int = 200,
) -> dict[str, Any]:
    rel = source.replace("\\", "/").lstrip("/")
    report_path = folder / rel
    if not report_path.is_file():
        return {"total": 0, "offset": offset, "limit": limit, "headers": [], "rows": []}
    table = find_deals_table(report_path)
    if not table or len(table) < 2:
        return {"total": 0, "offset": offset, "limit": limit, "headers": [], "rows": []}
    headers = [str(h).strip() for h in table[0]]
    rows = table[1:]
    total = len(rows)
    page = rows[offset : offset + limit]
    return {
        "total": total,
        "offset": offset,
        "limit": limit,
        "headers": headers,
        "rows": page,
        "source": rel,
    }


def build_param_heatmap(
    folder: Path,
    param_x: str,
    param_y: str,
    *,
    metric: str = "final_score",
    max_passes: int = 2000,
) -> dict[str, Any]:
    passes = _read_json(folder / "ohlc" / "passes.json") or []
    if not isinstance(passes, list):
        passes = []
    passes = sorted(
        passes,
        key=lambda p: p.get("final_score") or float("-inf"),
        reverse=True,
    )[:max_passes]

    cells: dict[tuple[str, str], list[float]] = {}
    x_vals: set[str] = set()
    y_vals: set[str] = set()
    for p in passes:
        params = p.get("params") or {}
        if param_x not in params or param_y not in params:
            continue
        xv = str(params[param_x])
        yv = str(params[param_y])
        x_vals.add(xv)
        y_vals.add(yv)
        m = p.get("metrics") or {}
        val = p.get(metric) if metric == "final_score" else m.get(metric)
        if val is None:
            continue
        cells.setdefault((xv, yv), []).append(float(val))

    x_sorted = sorted(x_vals)
    y_sorted = sorted(y_vals)
    matrix: list[list[float | None]] = []
    for yv in y_sorted:
        row: list[float | None] = []
        for xv in x_sorted:
            vals = cells.get((xv, yv))
            row.append(round(sum(vals) / len(vals), 4) if vals else None)
        matrix.append(row)

    return {
        "param_x": param_x,
        "param_y": param_y,
        "metric": metric,
        "x_values": x_sorted,
        "y_values": y_sorted,
        "matrix": matrix,
        "sample_size": len(passes),
    }


def export_section_csv(folder: Path, section: str) -> str:
    """Return CSV text for a named analytics section."""
    data = get_or_build_run_analytics(folder)
    import csv
    import io

    buf = io.StringIO()
    if section == "rankings":
        rows = data.get("rankings") or []
        if not rows:
            return ""
        writer = csv.DictWriter(buf, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    elif section == "wfa_cycles":
        rows = (data.get("wfa") or {}).get("cycles") or []
        if not rows:
            return ""
        writer = csv.DictWriter(buf, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    elif section == "ohlc_scatter":
        rows = data.get("ohlc_scatter") or []
        if not rows:
            return ""
        writer = csv.DictWriter(buf, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    elif section == "tick_validation":
        rows = data.get("tick_validation") or []
        if not rows:
            return ""
        flat = []
        for r in rows:
            flat.append({k: v for k, v in r.items() if k not in ("params", "params_partial", "params_audit")})
        writer = csv.DictWriter(buf, fieldnames=list(flat[0].keys()))
        writer.writeheader()
        writer.writerows(flat)
    else:
        return ""
    return buf.getvalue()


def build_multi_run_comparison(
    *,
    ea: str | None = None,
    symbol: str | None = None,
    limit: int = 50,
) -> dict[str, Any]:
    """Rank finished runs from the global research index."""
    from autobacktests.research_store import list_global_runs_index

    rows = list_global_runs_index(limit=limit * 3)
    filtered: list[dict[str, Any]] = []
    for row in reversed(rows):
        if ea and row.get("ea") != ea:
            continue
        if symbol and row.get("symbol") != symbol:
            continue
        if row.get("verdict") not in ("PASS", "FAIL", None):
            continue
        filtered.append(row)
        if len(filtered) >= limit:
            break
    by_ea: dict[str, list[dict[str, Any]]] = {}
    for row in filtered:
        key = str(row.get("ea") or "unknown")
        by_ea.setdefault(key, []).append(row)
    return {
        "count": len(filtered),
        "runs": filtered,
        "by_ea": by_ea,
    }
