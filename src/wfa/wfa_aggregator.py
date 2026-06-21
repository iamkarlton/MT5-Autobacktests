"""Aggregate WFA cycle results into a per-group verdict.

Public API:
- compute_wfa_summary(cycles)             pure function over a list of dicts
- compute_wfa_score(summary, config)      composite score in [0, 1]
- pass_wfa_validation(summary, config)    (bool, list[reasons])
- aggregate_wfa_results(group_id, config) end-to-end: read DB -> summary
                                          -> score -> persist -> event

`compute_wfa_summary` returns more fields than the `wfa_summary` SQL table
declares; extras (e.g. `avg_is_oos_ratio`, `total_oos_trades`) are used by
`pass_wfa_validation` and are silently ignored by the repository's insert.
"""

from __future__ import annotations

import logging
from statistics import pvariance
from typing import Any, Mapping, Sequence

from db.repositories import EventRepository, WFARepository
from utils.exceptions import WFAError

log = logging.getLogger(__name__)

# Acceptance thresholds (used when wfa.yaml.acceptance doesn't override).
_DEFAULT_ACCEPTANCE: dict[str, Any] = {
    "min_profitable_cycles_ratio": 0.60,
    "max_oos_drawdown_pct": 30.0,
    "is_oos_ratio_max": 2.5,
    "min_total_oos_trades": None,
}

# Score weights default
_DEFAULT_SCORE_WEIGHTS: dict[str, float] = {
    "oos_profit": 0.30,
    "win_cycle":  0.25,
    "stability":  0.20,
    "drawdown":   0.25,
}


# --- Pure summary -----------------------------------------------------------


def _num(v: Any) -> float | None:
    if v is None:
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def compute_wfa_summary(cycles: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Aggregate per-cycle dicts into a single summary dict.

    Each cycle is expected to carry: oos_net_profit, oos_drawdown_pct,
    oos_trades, is_oos_ratio (any may be missing). Missing values are
    skipped when computing means; counted as 0 only for profit totals.
    """
    cycles = list(cycles or [])
    total = len(cycles)
    if total == 0:
        return {
            "total_cycles": 0,
            "profitable_cycles": 0,
            "win_cycle_ratio": 0.0,
            "total_oos_profit": 0.0,
            "average_oos_profit": 0.0,
            "worst_cycle_profit": 0.0,
            "max_oos_drawdown_pct": 0.0,
            "stability_score": 0.0,
            "overfit_penalty": 0.0,
            "total_oos_trades": 0,
            "avg_is_oos_ratio": None,
        }

    profits = [_num(c.get("oos_net_profit")) or 0.0 for c in cycles]
    profitable = sum(1 for p in profits if p > 0)
    total_oos = sum(profits)
    avg_oos = total_oos / total
    worst = min(profits)
    dds = [abs(_num(c.get("oos_drawdown_pct")) or 0.0) for c in cycles]
    max_dd = max(dds) if dds else 0.0
    total_trades = sum(int(c.get("oos_trades") or 0) for c in cycles)

    # Stability: variance of OOS profits, normalized.
    if total > 1:
        variance = pvariance(profits)
        scale = max(abs(avg_oos), 1.0)
        stability = 1.0 / (1.0 + variance / (scale ** 2))
    else:
        stability = 1.0

    # Overfit penalty: average |IS/OOS|. Higher (>>1) => OOS underperformed
    # IS => suspect overfit. Mapped to [0, 1] via (avg - 1) / 5, clamped.
    ratios = [
        abs(r) for r in (_num(c.get("is_oos_ratio")) for c in cycles) if r is not None
    ]
    avg_ratio = (sum(ratios) / len(ratios)) if ratios else None
    if avg_ratio is None:
        overfit = 0.0
    else:
        overfit = max(0.0, min(1.0, (avg_ratio - 1.0) / 5.0))

    return {
        "total_cycles": total,
        "profitable_cycles": profitable,
        "win_cycle_ratio": profitable / total,
        "total_oos_profit": total_oos,
        "average_oos_profit": avg_oos,
        "worst_cycle_profit": worst,
        "max_oos_drawdown_pct": max_dd,
        "stability_score": float(stability),
        "overfit_penalty": float(overfit),
        "total_oos_trades": total_trades,
        "avg_is_oos_ratio": avg_ratio,
    }


# --- Score ------------------------------------------------------------------


def compute_wfa_score(
    summary: Mapping[str, Any],
    config: Mapping[str, Any] | None = None,
) -> float:
    """Composite WFA score in [0, 1]. Weighted sum minus overfit penalty."""
    cfg = (config or {}).get("score_weights") or _DEFAULT_SCORE_WEIGHTS
    w_profit = float(cfg.get("oos_profit", _DEFAULT_SCORE_WEIGHTS["oos_profit"]))
    w_win    = float(cfg.get("win_cycle",  _DEFAULT_SCORE_WEIGHTS["win_cycle"]))
    w_stab   = float(cfg.get("stability",  _DEFAULT_SCORE_WEIGHTS["stability"]))
    w_dd     = float(cfg.get("drawdown",   _DEFAULT_SCORE_WEIGHTS["drawdown"]))
    total_w = w_profit + w_win + w_stab + w_dd
    if total_w <= 0:
        raise WFAError("WFA score weights must sum to a positive value")

    oos_profit = float(summary.get("total_oos_profit") or 0.0)
    # Asymptotic on positive profit; 0 if non-positive.
    oos_score = oos_profit / (oos_profit + 10_000.0) if oos_profit > 0 else 0.0

    win_score = float(summary.get("win_cycle_ratio") or 0.0)
    stab = float(summary.get("stability_score") or 0.0)

    dd = abs(float(summary.get("max_oos_drawdown_pct") or 0.0))
    dd_score = max(0.0, 1.0 - dd / 50.0)

    overfit = float(summary.get("overfit_penalty") or 0.0)

    base = (
        w_profit * oos_score
        + w_win * win_score
        + w_stab * stab
        + w_dd * dd_score
    ) / total_w
    return max(0.0, min(1.0, base - overfit * 0.30))


# --- Validation -------------------------------------------------------------


def pass_wfa_validation(
    summary: Mapping[str, Any],
    config: Mapping[str, Any] | None = None,
) -> tuple[bool, list[str]]:
    """Apply acceptance thresholds. Returns (passed, reasons)."""
    accept = ((config or {}).get("acceptance") or {})
    reasons: list[str] = []

    min_ratio = float(accept.get("min_profitable_cycles_ratio",
                                 _DEFAULT_ACCEPTANCE["min_profitable_cycles_ratio"]))
    win_ratio = float(summary.get("win_cycle_ratio") or 0.0)
    if win_ratio < min_ratio:
        reasons.append(f"win_cycle_ratio {win_ratio:.2f} < {min_ratio:.2f}")

    if (summary.get("total_oos_profit") or 0.0) <= 0:
        reasons.append("total_oos_profit <= 0")

    max_dd = float(accept.get("max_oos_drawdown_pct",
                              _DEFAULT_ACCEPTANCE["max_oos_drawdown_pct"]))
    if abs(float(summary.get("max_oos_drawdown_pct") or 0.0)) > max_dd:
        reasons.append(
            f"max_oos_drawdown_pct {summary.get('max_oos_drawdown_pct')} > {max_dd}"
        )

    max_ratio = accept.get("is_oos_ratio_max", _DEFAULT_ACCEPTANCE["is_oos_ratio_max"])
    if max_ratio is not None:
        avg_ratio = summary.get("avg_is_oos_ratio")
        if avg_ratio is not None and abs(float(avg_ratio)) > float(max_ratio):
            reasons.append(
                f"avg_is_oos_ratio {avg_ratio:.2f} > {float(max_ratio):.2f}"
            )

    min_trades = accept.get("min_total_oos_trades")
    if min_trades is not None:
        total_trades = int(summary.get("total_oos_trades") or 0)
        if total_trades < int(min_trades):
            reasons.append(f"total_oos_trades {total_trades} < {int(min_trades)}")

    return (len(reasons) == 0), reasons


# --- End-to-end ------------------------------------------------------------


def aggregate_cycles(
    cycles: Sequence[Mapping[str, Any]],
    wfa_config: Mapping[str, Any] | None = None,
) -> tuple[dict[str, Any], list[str]]:
    """Pure aggregation: summarize + score + validate a list of cycle dicts.

    Does NOT touch the DB. Returns (summary, rejection_reasons). The summary
    has `final_wfa_score` and `passed_wfa` keys populated. Used by the
    SQL-backed `aggregate_wfa_results` AND by the file-only simple_runner,
    so both paths produce identical numbers from identical inputs.
    """
    if not cycles:
        raise WFAError("aggregate_cycles: cycles must be non-empty")
    if wfa_config is None:
        from utils.config_loader import load_wfa_config
        try:
            wfa_config = load_wfa_config()
        except Exception:  # noqa: BLE001
            log.warning("could not load wfa.yaml — using defaults")
            wfa_config = {}
    summary = compute_wfa_summary(cycles)
    score = compute_wfa_score(summary, wfa_config)
    passed, reasons = pass_wfa_validation(summary, wfa_config)
    summary["final_wfa_score"] = float(score)
    summary["passed_wfa"] = int(passed)
    return summary, reasons


def aggregate_wfa_results(
    group_id: str,
    wfa_config: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Read WFA cycles for `group_id`, summarize, score, persist, log."""
    if not group_id:
        raise WFAError("aggregate_wfa_results: group_id required")

    cycles = WFARepository.get_results_by_group(group_id)
    if not cycles:
        raise WFAError(f"no WFA results found for group {group_id!r}")

    summary, reasons = aggregate_cycles(cycles, wfa_config)
    passed = bool(summary["passed_wfa"])
    score = summary["final_wfa_score"]

    pivot = cycles[0]
    persistable = {
        **summary,
        "group_id": group_id,
        "strategy": pivot["strategy"],
        "symbol": pivot.get("symbol"),
        "timeframe": pivot.get("timeframe"),
    }
    WFARepository.insert_summary(persistable)

    EventRepository.log_event(
        "INFO" if passed else "WARNING",
        "wfa_aggregator",
        "WFA summary computed",
        {
            "group_id": group_id,
            "passed_wfa": int(passed),
            "final_wfa_score": float(score),
            "rejection_reasons": reasons,
        },
    )
    log.info(
        "WFA summary group=%s passed=%s score=%.3f total_cycles=%d",
        group_id, passed, score, summary["total_cycles"],
    )
    return summary
