"""Bridge a finished test_run folder to the AI analyzer (optional)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from autobacktests.folder import read_config


def _read_json_safe(p: Path) -> Any:
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def build_data_for_test_run(folder: Path) -> dict[str, Any]:
    folder = Path(folder)
    cfg = read_config(folder)
    ohlc_passes = _read_json_safe(folder / "ohlc" / "passes.json") or []

    wfa_results = _read_json_safe(folder / "wfa_results.json") or {}
    wfa_candidates = wfa_results.get("candidates") or []
    wfa_cycles_flat: list[dict] = []
    for cand in wfa_candidates:
        for cyc in cand.get("cycles") or []:
            wfa_cycles_flat.append(cyc)

    if not wfa_candidates:
        wfa_dir = folder / "wfa"
        if wfa_dir.is_dir():
            for cand_dir in sorted(wfa_dir.iterdir()):
                if not cand_dir.is_dir():
                    continue
                params = _read_json_safe(cand_dir / "params.json") or {}
                wfa_candidates.append({
                    "id": cand_dir.name,
                    "params": params,
                    "candidate_id": cand_dir.name,
                })

    best_wfa_summary: dict | None = None
    if wfa_candidates:
        best = max(
            wfa_candidates,
            key=lambda c: (c.get("summary") or {}).get("final_wfa_score") or 0,
        )
        best_wfa_summary = best.get("summary") or {}

    results: list[dict] = []
    for p in ohlc_passes[:500]:
        m = p.get("metrics") or {}
        results.append({
            "strategy": cfg.get("ea"),
            "symbol": cfg.get("symbol"),
            "timeframe": cfg.get("timeframe"),
            "phase": "optimization",
            "net_profit": m.get("net_profit"),
            "profit_factor": m.get("profit_factor"),
            "drawdown_pct": m.get("drawdown_pct"),
            "trades": m.get("trades"),
            "final_score": p.get("final_score"),
            "passed_filters": p.get("passed_filters"),
            "raw_metrics": {"params": p.get("params")},
        })

    return {
        "group_id": cfg.get("run_id") or folder.name,
        "strategy": cfg.get("ea"),
        "symbol": cfg.get("symbol"),
        "timeframe": cfg.get("timeframe"),
        "wfa_summary": best_wfa_summary or {},
        "wfa_cycles": wfa_cycles_flat,
        "candidates": wfa_candidates,
        "results": results,
    }


def analyze_test_run(
    folder: Path,
    *,
    provider: str | None = None,
    model: str | None = None,
    force: bool = False,
) -> dict[str, Any]:
    from ai_analysis import analyzer as _analyzer
    data = build_data_for_test_run(folder)
    return _analyzer.analyze_group(
        group_id=data["group_id"],
        provider=provider,
        model=model,
        force=force,
        data=data,
    )


def get_cached_for_test_run(folder: Path) -> dict | None:
    from ai_analysis import analyzer as _analyzer
    folder = Path(folder)
    cfg = _read_json_safe(folder / "config.json") or {}
    run_id = cfg.get("run_id") or folder.name
    return _analyzer.get_cached_analysis(run_id)
