"""Candidate selection between pipeline phases."""

from __future__ import annotations

import logging
from typing import Any, Mapping

from scoring import filters as filters_mod
from scoring import ranking
from utils.config_loader import load_filters_config, load_scoring_config
from utils.exceptions import ConfigError

from autobacktests.models import ScoredPass, TickResult

log = logging.getLogger(__name__)


def _resolve_drawdown(metrics: Mapping[str, Any]) -> float | None:
    for k in ("drawdown_pct", "equity_drawdown_pct", "balance_drawdown_pct"):
        v = metrics.get(k)
        if v is not None:
            return v
    return None


def _tick_tie_key(item: Mapping[str, Any]) -> tuple:
    m = item.get("tick_metrics") or item.get("metrics") or {}
    dd = _resolve_drawdown(m)
    trades = m.get("trades") or 0
    score = item.get("final_score_tick")
    return (
        score if score is not None else float("-inf"),
        -(dd or 0.0),
        trades,
    )


def _composite_weights(scoring_cfg: Mapping[str, Any] | None) -> tuple[float, float, float]:
    pick_cfg = (scoring_cfg or {}).get("composite_pick") or {}
    w_wfa = float(pick_cfg.get("wfa_score", 0.5))
    w_tick = float(pick_cfg.get("tick_score", 0.3))
    w_ohlc = float(pick_cfg.get("ohlc_score", 0.2))
    total = w_wfa + w_tick + w_ohlc
    if total <= 0:
        return 0.5, 0.3, 0.2
    return w_wfa / total, w_tick / total, w_ohlc / total


def composite_score(
    candidate: Mapping[str, Any],
    scoring_cfg: Mapping[str, Any] | None = None,
) -> float:
    """Weighted OHLC + tick + WFA composite in [0, 1] with penalties."""
    w_wfa, w_tick, w_ohlc = _composite_weights(scoring_cfg)
    summary = candidate.get("summary") or {}
    wfa_s = float(summary.get("final_wfa_score") or 0.0)
    tick_s = float(candidate.get("final_score_tick") or 0.0)
    ohlc_s = float(candidate.get("final_score_ohlc") or 0.0)
    base = w_wfa * wfa_s + w_tick * tick_s + w_ohlc * ohlc_s

    penalty = 0.0
    if summary.get("passed_wfa") != 1:
        penalty += 0.15
    if candidate.get("selected_via_fallback"):
        penalty += 0.10
    overfit = float(summary.get("overfit_penalty") or 0.0)
    penalty += overfit * 0.10
    return max(0.0, min(1.0, base - penalty))


def candidate_status(candidate: Mapping[str, Any]) -> str:
    """Human-readable status for research ranking."""
    summary = candidate.get("summary") or {}
    if summary.get("passed_wfa") == 1:
        return "robust"
    if candidate.get("selected_via_fallback"):
        return "exploratory"
    if float(summary.get("final_wfa_score") or 0.0) >= 0.4:
        return "fragile"
    return "rejected"


def rank_wfa_candidates(
    wfa_results: list[Mapping[str, Any]],
    scoring_cfg: Mapping[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Return all WFA candidates ranked by composite score (research mode)."""
    if scoring_cfg is None:
        try:
            scoring_cfg = load_scoring_config()
        except ConfigError:
            scoring_cfg = {}

    enriched: list[dict[str, Any]] = []
    for c in wfa_results:
        d = dict(c)
        d["composite_score"] = composite_score(d, scoring_cfg)
        d["status"] = candidate_status(d)
        enriched.append(d)

    enriched.sort(
        key=lambda x: (
            x.get("composite_score") or 0.0,
            (x.get("summary") or {}).get("final_wfa_score") or 0.0,
            x.get("final_score_tick") or 0.0,
        ),
        reverse=True,
    )
    for i, d in enumerate(enriched, start=1):
        d["research_rank"] = i
    return enriched


def select_top_for_tick(
    scored_passes: list[ScoredPass | Mapping[str, Any]],
    *,
    percent: float,
    max_n: int,
    fallback_if_empty: bool = False,
) -> list[dict[str, Any]]:
    """Top X% by final_score (filtered), capped to max_n."""
    as_dicts = [
        p.to_dict() if isinstance(p, ScoredPass) else dict(p)
        for p in scored_passes
    ]
    used_fallback = False
    top_pct = ranking.select_top_percent(as_dicts, percent=percent)
    if not top_pct and fallback_if_empty and as_dicts:
        used_fallback = True
        ranked = sorted(
            as_dicts,
            key=lambda d: (d.get("final_score") or float("-inf")),
            reverse=True,
        )
        top_pct = ranked[:max_n]
        log.info(
            "select_top_for_tick: no filter survivors — fallback kept %d of %d passes",
            len(top_pct), len(as_dicts),
        )
    capped = top_pct[:max_n]
    if used_fallback and capped:
        for d in capped:
            d["selected_via_fallback"] = True
    out: list[dict[str, Any]] = []
    for i, p in enumerate(capped, start=1):
        d = dict(p)
        d["rank_ohlc"] = i
        out.append(d)
    return out


def select_top_for_wfa(
    tick_results: list[TickResult | Mapping[str, Any]],
    *,
    n: int | None = None,
    percent: float | None = None,
    max_n: int | None = None,
    apply_tick_filters: bool = True,
) -> list[dict[str, Any]]:
    """Re-rank tick survivors; keep top N or top percent (capped by max_n)."""
    filters_cfg = None
    if apply_tick_filters:
        try:
            filters_cfg = load_filters_config()
        except ConfigError:
            filters_cfg = None

    eligible: list[dict[str, Any]] = []
    for item in tick_results:
        d = item.to_dict() if isinstance(item, TickResult) else dict(item)
        if d.get("final_score_tick") is None:
            continue
        if apply_tick_filters and filters_cfg:
            metrics = d.get("tick_metrics") or {}
            if metrics:
                passed, _ = filters_mod.apply_hard_filters(metrics, filters_cfg)
                if not passed:
                    continue
        eligible.append(d)

    eligible.sort(key=_tick_tie_key, reverse=True)
    if not eligible:
        return []

    if percent is not None:
        if percent <= 0 or percent > 100:
            raise ValueError(f"percent must be in (0, 100], got {percent!r}")
        count = max(1, int(round(len(eligible) * float(percent) / 100.0)))
        if max_n is not None:
            count = min(count, max(1, int(max_n)))
        return eligible[:count]

    if n is None:
        raise ValueError("select_top_for_wfa: provide n or percent")
    cap = max(1, int(n))
    if max_n is not None:
        cap = min(cap, max(1, int(max_n)))
    return eligible[:cap]


def screening_passes_to_wfa_candidates(
    screening_passes: list[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Map optimization passes to tick-shaped dicts for WFA (tick-real direct mode)."""
    out: list[dict[str, Any]] = []
    for i, p in enumerate(screening_passes, start=1):
        d = dict(p)
        score = d.get("final_score")
        metrics = d.get("metrics") or {}
        out.append({
            "candidate_id": i,
            "rank_ohlc": d.get("rank_ohlc", i),
            "params": d.get("params") or {},
            "final_score_ohlc": score,
            "final_score_tick": score,
            "tick_metrics": metrics,
            "passed_filters": d.get("passed_filters", 1),
            "error": "",
            "from_screening_optimization": True,
        })
    return out


def select_top_for_wfa_from_screening(
    screening_passes: list[ScoredPass | Mapping[str, Any]],
    *,
    percent: float,
    max_n: int,
    fallback_if_empty: bool = False,
) -> list[dict[str, Any]]:
    """Top screening passes -> WFA candidates without tick validation leg."""
    top = select_top_for_tick(
        screening_passes,
        percent=percent,
        max_n=max_n,
        fallback_if_empty=fallback_if_empty,
    )
    return screening_passes_to_wfa_candidates(top)


def pick_best_overall(
    wfa_results: list[Mapping[str, Any]],
    scoring_cfg: Mapping[str, Any] | None = None,
) -> dict | None:
    """Research pick: highest composite score among all WFA candidates."""
    ranked = rank_wfa_candidates(wfa_results, scoring_cfg)
    return ranked[0] if ranked else None


def pick_best_robust(
    wfa_results: list[Mapping[str, Any]],
    scoring_cfg: Mapping[str, Any] | None = None,
) -> dict | None:
    """Strict pick: best composite among candidates that passed WFA validation."""
    ranked = rank_wfa_candidates(wfa_results, scoring_cfg)
    robust = [c for c in ranked if (c.get("summary") or {}).get("passed_wfa") == 1]
    return robust[0] if robust else None
