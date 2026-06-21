"""Robustness diagnostics over a parameter neighborhood.

These functions take a small set of `{params, score}` records and produce
summary statistics. They are intentionally lightweight — full sensitivity
analysis lives downstream once Module 9 (stress) lands. The interfaces
defined here are the contracts callers can rely on now.
"""

from __future__ import annotations

from statistics import pvariance
from typing import Any, Mapping, Sequence


def _scores(records: Sequence[Mapping[str, Any]]) -> list[float]:
    """Extract non-None scores from a sequence of records."""
    out: list[float] = []
    for r in records or []:
        s = r.get("score") if isinstance(r, Mapping) else None
        if s is None:
            continue
        try:
            out.append(float(s))
        except (TypeError, ValueError):
            continue
    return out


def compute_parameter_stability(
    neighborhood_results: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Score variance across a parameter neighborhood.

    Args:
        neighborhood_results: list of `{params, score}` dicts representing
            the candidate and its parameter-space neighbors.

    Returns:
        {
            "stability_score": float in [0, 1],   # higher == more stable
            "variance":        float,
            "mean_score":      float,
            "n_neighbors":     int,
        }
        Empty input yields zeros across the board.
    """
    scores = _scores(neighborhood_results)
    n = len(scores)
    if n == 0:
        return {
            "stability_score": 0.0,
            "variance":        0.0,
            "mean_score":      0.0,
            "n_neighbors":     0,
        }
    mean = sum(scores) / n
    variance = pvariance(scores) if n > 1 else 0.0
    # 1 / (1 + 10 * variance): variance 0 -> 1.0, variance 0.1 -> 0.5.
    stability = 1.0 / (1.0 + 10.0 * variance)
    return {
        "stability_score": float(stability),
        "variance":        float(variance),
        "mean_score":      float(mean),
        "n_neighbors":     n,
    }


def detect_peak_overfit(
    parameter_surface: Sequence[Mapping[str, Any]],
    isolation_threshold: float = 0.30,
) -> dict[str, Any]:
    """Detect if the best score sits on an isolated peak in the surface.

    Heuristic: compute `(top - second) / top`. If the gap exceeds
    `isolation_threshold` (default 30 %) the peak is flagged as suspect.

    Returns:
        {
            "is_peak_overfit": bool,
            "peak_isolation": float,   # in [0, 1]
            "n_samples":     int,
        }
    """
    scores = sorted(_scores(parameter_surface), reverse=True)
    n = len(scores)
    if n < 2:
        return {"is_peak_overfit": False, "peak_isolation": 0.0, "n_samples": n}
    top, second = scores[0], scores[1]
    if top <= 0:
        return {"is_peak_overfit": False, "peak_isolation": 0.0, "n_samples": n}
    isolation = (top - second) / top
    return {
        "is_peak_overfit": bool(isolation > isolation_threshold),
        "peak_isolation":  float(isolation),
        "n_samples":       n,
    }


def compute_local_score_variance(
    results: Sequence[Mapping[str, Any]],
) -> float:
    """Population variance of scores across `results`. Returns 0.0 if <2 samples."""
    scores = _scores(results)
    if len(scores) < 2:
        return 0.0
    return float(pvariance(scores))
