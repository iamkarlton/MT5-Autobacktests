"""Composite multi-pillar scoring.

`compute_score(result, scoring_config)` produces a `final_score` in [0, 1]
by combining four pillars:
    profitability  (default weight 0.30)
    risk           (default weight 0.30)
    stability      (default weight 0.25)
    quality        (default weight 0.15)

Each pillar is the unweighted mean of its sub-scores. Sub-scores are mapped
to [0, 1] using bounded normalizers (documented inline). Missing metrics
contribute 0 to their pillar AND accumulate a flat penalty subtracted from
the final score.

This scoring is intentionally *absolute* — it doesn't depend on the rest
of the population. Population-relative normalization belongs to a separate
step (TODO when needed).
"""

from __future__ import annotations

from typing import Any, Mapping

from utils.exceptions import ScoringError


_DEFAULT_WEIGHTS: dict[str, float] = {
    "profitability": 0.30,
    "risk":          0.30,
    "stability":     0.25,
    "quality":       0.15,
}

# Metrics whose absence accrues a penalty.
_PENALIZED_MISSING: tuple[str, ...] = (
    "net_profit", "profit_factor", "expected_payoff",
    "drawdown_pct", "recovery_factor", "trades", "winrate",
)
_MISSING_PENALTY_PER_METRIC = 0.05
_MISSING_PENALTY_CAP = 0.50


# --- Normalizers ------------------------------------------------------------


def _clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


def _scale_net_profit(value: float | None, reference: float = 10_000.0) -> float:
    """0 when value <= 0; asymptotic to 1 with half-point at `reference`."""
    if value is None or value <= 0:
        return 0.0
    return value / (value + reference)


def _scale_profit_factor(pf: float | None) -> float:
    """PF<=1 -> 0; PF=2 -> 0.5; PF=5 -> 0.8; PF -> ∞ -> 1."""
    if pf is None or pf <= 1.0:
        return 0.0
    return 1.0 - 1.0 / pf


def _scale_expectancy(value: float | None, reference: float = 10.0) -> float:
    """Asymptotic with half-point at `reference` (in account currency)."""
    if value is None or value <= 0:
        return 0.0
    return value / (value + reference)


def _scale_drawdown(dd_pct: float | None, hard_cap: float = 50.0) -> float:
    """Linear inverse: 0%% -> 1.0; hard_cap%% -> 0.0; clamped."""
    if dd_pct is None:
        return 0.0
    dd = abs(float(dd_pct))
    if dd >= hard_cap:
        return 0.0
    return 1.0 - (dd / hard_cap)


def _scale_recovery(rf: float | None, reference: float = 2.0) -> float:
    if rf is None or rf <= 0:
        return 0.0
    return rf / (rf + reference)


def _scale_returns_std_inverse(std: float | None) -> float:
    """Higher std -> lower score. 1/(1 + 100*std)."""
    if std is None or std < 0:
        return 0.0
    return 1.0 / (1.0 + 100.0 * std)


def _scale_trades_count(n: int | float | None, reference: int = 200) -> float:
    if n is None or n <= 0:
        return 0.0
    return float(n) / (float(n) + reference)


def _scale_winrate(wr_pct: float | None) -> float:
    """Winrate already in %; mapped straight to [0, 1]."""
    if wr_pct is None:
        return 0.0
    return _clamp(float(wr_pct) / 100.0)


def _scale_zero_to_one(value: float | None) -> float:
    """Pass-through for metrics already in [0, 1] (smoothness, R²)."""
    if value is None:
        return 0.0
    return _clamp(float(value))


# --- Pillars ----------------------------------------------------------------


def _profitability_components(result: Mapping[str, Any]) -> dict[str, float]:
    return {
        "net_profit":      _scale_net_profit(result.get("net_profit")),
        "profit_factor":   _scale_profit_factor(result.get("profit_factor")),
        "expected_payoff": _scale_expectancy(result.get("expected_payoff")),
    }


def _risk_components(result: Mapping[str, Any]) -> dict[str, float]:
    # `or` would short-circuit on 0 (drawdown_pct=0 is legal); explicit None-check.
    dd = None
    for key in ("drawdown_pct", "equity_drawdown_pct", "balance_drawdown_pct"):
        v = result.get(key)
        if v is not None:
            dd = v
            break
    return {
        "drawdown_inverse": _scale_drawdown(dd),
        "recovery_factor":  _scale_recovery(result.get("recovery_factor")),
    }


def _stability_components(result: Mapping[str, Any]) -> dict[str, float]:
    return {
        "equity_smoothness":    _scale_zero_to_one(result.get("equity_smoothness")),
        "equity_regression_r2": _scale_zero_to_one(result.get("equity_regression_r2")),
        "returns_std_inverse":  _scale_returns_std_inverse(result.get("returns_std")),
    }


def _quality_components(result: Mapping[str, Any]) -> dict[str, float]:
    return {
        "trades":  _scale_trades_count(result.get("trades")),
        "winrate": _scale_winrate(result.get("winrate")),
    }


def _mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


# --- Public API -------------------------------------------------------------


def compute_score(
    result: Mapping[str, Any],
    scoring_config: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Compute the composite score for one result.

    Returns:
        {
            "final_score": float in [0, 1],
            "component_scores": {
                "profitability_score": float,
                "risk_score":          float,
                "stability_score":     float,
                "quality_score":       float,
            },
            "penalties": {"missing_metric_penalty": float},
            "missing_metrics": [str, ...],
        }
    """
    if not isinstance(result, Mapping):
        raise ScoringError("result must be a mapping")

    cfg = scoring_config or {}
    weights_cfg = cfg.get("weights", {}) if isinstance(cfg, Mapping) else {}
    w_prof = float(weights_cfg.get("profitability", _DEFAULT_WEIGHTS["profitability"]))
    w_risk = float(weights_cfg.get("risk",          _DEFAULT_WEIGHTS["risk"]))
    w_stab = float(weights_cfg.get("stability",     _DEFAULT_WEIGHTS["stability"]))
    w_qual = float(weights_cfg.get("quality",       _DEFAULT_WEIGHTS["quality"]))
    total_w = w_prof + w_risk + w_stab + w_qual
    if total_w <= 0:
        raise ScoringError(f"scoring weights must sum to a positive value, got {total_w}")

    prof_c = _profitability_components(result)
    risk_c = _risk_components(result)
    stab_c = _stability_components(result)
    qual_c = _quality_components(result)

    profitability_score = _mean(list(prof_c.values()))
    risk_score          = _mean(list(risk_c.values()))
    stability_score     = _mean(list(stab_c.values()))
    quality_score       = _mean(list(qual_c.values()))

    base = (
        w_prof * profitability_score
        + w_risk * risk_score
        + w_stab * stability_score
        + w_qual * quality_score
    ) / total_w

    missing: list[str] = [k for k in _PENALIZED_MISSING if result.get(k) is None]
    if "drawdown_pct" in missing and (
        result.get("equity_drawdown_pct") is not None
        or result.get("balance_drawdown_pct") is not None
    ):
        missing.remove("drawdown_pct")

    penalty = min(_MISSING_PENALTY_CAP, _MISSING_PENALTY_PER_METRIC * len(missing))
    final = max(0.0, min(1.0, base - penalty))

    return {
        "final_score": float(final),
        "component_scores": {
            "profitability_score": float(profitability_score),
            "risk_score":          float(risk_score),
            "stability_score":     float(stability_score),
            "quality_score":       float(quality_score),
        },
        "penalties": {"missing_metric_penalty": float(penalty)},
        "missing_metrics": missing,
    }
