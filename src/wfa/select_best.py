"""Public API: pick winning parameters from a WFA train optimization report."""

from __future__ import annotations

from typing import Any, Mapping

from scoring import scorer as scorer_mod
from utils.config_loader import load_scoring_config
from utils.exceptions import ConfigError, WFAError


def select_best_from_train(
    train_metrics: Mapping[str, Any],
    wfa_snapshot: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """Pick the winning parameter dict from the train report passes."""
    snapshot = wfa_snapshot or {}
    selection_metric = (snapshot.get("selection_metric") or "score").lower()
    passes = train_metrics.get("_passes") or []
    if not passes:
        raw = train_metrics.get("raw_metrics") or {}
        params = raw.get("params") or raw.get("best_params") or {}
        if not params:
            raise WFAError("WFA selection: train report has no per-pass data")
        return dict(params)

    if selection_metric == "score":
        try:
            scoring_cfg = load_scoring_config()
        except ConfigError:
            scoring_cfg = None
        best_pass = None
        best_score = float("-inf")
        for p in passes:
            s = scorer_mod.compute_score(p["metrics"], scoring_cfg).get("final_score")
            if s is not None and s > best_score:
                best_score = s
                best_pass = p
        if best_pass is None:
            best_pass = passes[0]
        return dict(best_pass["params"])

    inverted = "drawdown" in selection_metric or selection_metric.endswith("dd")

    def _key(p: Mapping[str, Any]) -> float:
        v = (p.get("metrics") or {}).get(selection_metric)
        if v is None:
            return float("inf") if inverted else float("-inf")
        try:
            return float(v)
        except (TypeError, ValueError):
            return float("inf") if inverted else float("-inf")

    ranked = sorted(passes, key=_key, reverse=not inverted)
    return dict(ranked[0]["params"])
