"""Rebuild results.xlsx from an existing test run folder (no MT5)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

from autobacktests.excel_export import build_workbook, copy_workbook_to_exports
from autobacktests.run_report import persist_test_report
from autobacktests.models import ScoredPass, TickResult
from autobacktests.pipeline.ohlc import _safe_cfg, _score_pass
from autobacktests.pipeline.selection import pick_best_overall, select_top_for_tick
from parsing import html_parser
from utils.config_loader import load_filters_config, load_scoring_config
from utils.exceptions import ConfigError


def rebuild_excel(folder: Path) -> tuple[Path, Path]:
    folder = Path(folder)
    config = json.loads((folder / "config.json").read_text(encoding="utf-8"))
    passes_raw = json.loads((folder / "ohlc" / "passes.json").read_text(encoding="utf-8"))
    scored = [
        ScoredPass(
            params=p["params"],
            metrics=p["metrics"],
            final_score=p.get("final_score"),
            passed_filters=p.get("passed_filters", 0),
            filter_reasons=p.get("filter_reasons") or [],
            rank_ohlc=p.get("rank_ohlc"),
        )
        for p in passes_raw
    ]
    top_ohlc = select_top_for_tick(
        scored,
        percent=float(config.get("top_pct", 1.0)),
        max_n=int(config.get("max_tick_candidates", 10)),
        fallback_if_empty=bool(config.get("fallback_if_empty", False)),
    )

    filters_cfg = _safe_cfg(load_filters_config, "filters")
    scoring_cfg = _safe_cfg(load_scoring_config, "scoring")
    tick_results: list[dict] = []
    for i, cand in enumerate(top_ohlc, start=1):
        cand_dir = folder / "tick" / f"candidate_{i:02d}"
        report = cand_dir / "report.html"
        err_path = cand_dir / "error.json"
        if err_path.is_file():
            err_doc = json.loads(err_path.read_text(encoding="utf-8"))
            tick_results.append(
                TickResult(
                    candidate_id=i,
                    params=cand["params"],
                    metrics={},
                    final_score_ohlc=cand.get("final_score"),
                    final_score_tick=None,
                    passed_filters=0,
                    error=err_doc.get("error", "unknown"),
                    rank_ohlc=cand.get("rank_ohlc", i),
                ).to_dict()
            )
            continue
        if not report.is_file():
            raise FileNotFoundError(report)
        metrics = html_parser.parse_mt5_html_report(report)
        scored_tick = _score_pass(metrics, filters_cfg, scoring_cfg)
        tick_results.append(
            TickResult(
                candidate_id=i,
                params=cand["params"],
                metrics=scored_tick.metrics,
                final_score_ohlc=cand.get("final_score"),
                final_score_tick=scored_tick.final_score,
                passed_filters=scored_tick.passed_filters,
                rank_ohlc=cand.get("rank_ohlc", i),
            ).to_dict()
        )

    wfa_payload = json.loads((folder / "wfa_results.json").read_text(encoding="utf-8"))
    wfa_dicts = wfa_payload.get("candidates") or wfa_payload
    if isinstance(wfa_dicts, dict):
        wfa_dicts = list(wfa_dicts.values())

    try:
        scoring_cfg_best = load_scoring_config()
    except ConfigError:
        scoring_cfg_best = {}
    best = pick_best_overall(wfa_dicts, scoring_cfg_best)
    cycles_per = max((len(c.get("cycles") or []) for c in wfa_dicts), default=0)

    excel_data = {
        "config": config,
        "counts": {
            "ohlc_passes": len(scored),
            "top_ohlc_kept": len(top_ohlc),
            "tick_candidates": len(tick_results),
            "wfa_candidates": len(wfa_dicts),
            "wfa_cycles_per_cand": cycles_per,
        },
        "top_passes": top_ohlc,
        "tick_results": tick_results,
        "wfa_results": wfa_dicts,
        "best_wfa": best,
    }

    excel_path = folder / "results.xlsx"
    build_workbook(excel_data, excel_path)
    export_path = copy_workbook_to_exports(config["run_id"], excel_path)
    persist_test_report(folder)
    return excel_path, export_path


if __name__ == "__main__":
    run_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(
        "test_runs/20260530_222301_proscalper_v5_us500_h1"
    )
    run_path, export_path = rebuild_excel(run_dir)
    print(run_path.resolve())
    print(export_path.resolve())
