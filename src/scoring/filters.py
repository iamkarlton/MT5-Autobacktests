"""Hard filters: pass/fail gating BEFORE scoring.

`apply_hard_filters(result, filters_config)` returns a `(passed, reasons)`
tuple. A candidate that fails any filter is dropped from the pipeline.

Two config shapes are accepted:
  - flat (matches the spec):  {min_trades: 100, max_drawdown_pct: 30, ...}
  - nested (matches config/filters.yaml): {trades: {min_total: ...}, ...}

A filter set to `None` is disabled. A missing filter falls back to the
project default below.
"""

from __future__ import annotations

from typing import Any, Mapping


_DEFAULTS: dict[str, Any] = {
    "min_trades": 100,
    "max_drawdown_pct": 30.0,
    "min_profit_factor": 1.2,
    "min_net_profit": 0.0,
    "min_winrate": None,
    "max_consecutive_losses": None,
    "min_expected_payoff": None,
    "reject_if_missing_core_metrics": True,
}

# (flat_key, *nested_paths) lookup for each filter.
_LOOKUPS: dict[str, tuple[str, ...]] = {
    "min_trades":               ("min_trades", "trades.min_total"),
    "max_drawdown_pct":         ("max_drawdown_pct", "risk.max_drawdown_pct"),
    "min_profit_factor":        ("min_profit_factor", "returns.min_profit_factor"),
    "min_net_profit":           ("min_net_profit", "returns.min_net_profit"),
    "min_winrate":              ("min_winrate", "returns.min_winrate"),
    "max_consecutive_losses":   ("max_consecutive_losses", "risk.max_consecutive_losses"),
    "min_expected_payoff":      ("min_expected_payoff", "returns.min_expectancy", "returns.min_expected_payoff"),
    "reject_if_missing_core_metrics": ("reject_if_missing_core_metrics",),
}

_CORE_METRICS: tuple[str, ...] = (
    "net_profit", "profit_factor", "drawdown_pct", "trades",
)


def _lookup(config: Mapping[str, Any] | None, key: str) -> Any:
    """Return the configured value for `key`, or the project default.

    A key explicitly set to None is returned as None (disables the filter).
    A key absent from the config falls back to the project default.
    """
    if not config:
        return _DEFAULTS[key]
    paths = _LOOKUPS.get(key, (key,))
    for path in paths:
        cursor: Any = config
        found = True
        for seg in path.split("."):
            if not isinstance(cursor, Mapping) or seg not in cursor:
                found = False
                break
            cursor = cursor[seg]
        if found:
            return cursor
    return _DEFAULTS[key]


def _resolve_drawdown(result: Mapping[str, Any]) -> float | None:
    """Pick the first drawdown column that exists."""
    for k in ("drawdown_pct", "equity_drawdown_pct", "balance_drawdown_pct"):
        v = result.get(k)
        if v is not None:
            try:
                return float(v)
            except (TypeError, ValueError):
                continue
    return None


def apply_hard_filters(
    result: Mapping[str, Any],
    filters_config: Mapping[str, Any] | None = None,
) -> tuple[bool, list[str]]:
    """Evaluate every configured filter against `result`.

    Returns:
        (True, []) if every active filter passes;
        (False, [reasons...]) otherwise. The list is empty iff passed is True.

    A result with a missing metric is treated as "cannot evaluate" — the
    behavior depends on `reject_if_missing_core_metrics`:
      - True (default): missing core metrics produce a rejection reason.
      - False: filters that compare to a missing metric are skipped.
    """
    reasons: list[str] = []

    if not isinstance(result, Mapping):
        return False, ["result is not a mapping"]

    reject_missing = bool(_lookup(filters_config, "reject_if_missing_core_metrics"))
    if reject_missing:
        for k in _CORE_METRICS:
            if k == "drawdown_pct":
                if _resolve_drawdown(result) is None:
                    reasons.append("missing core metric: drawdown_pct")
            elif result.get(k) is None:
                reasons.append(f"missing core metric: {k}")

    # min_trades
    threshold = _lookup(filters_config, "min_trades")
    if threshold is not None:
        trades = result.get("trades")
        if trades is None:
            if reject_missing:
                pass  # already reported above
        elif int(trades) < int(threshold):
            reasons.append(f"min_trades: {trades} < {threshold}")

    # max_drawdown_pct
    threshold = _lookup(filters_config, "max_drawdown_pct")
    if threshold is not None:
        dd = _resolve_drawdown(result)
        if dd is None:
            if reject_missing:
                pass
        elif abs(dd) > float(threshold):
            reasons.append(f"max_drawdown_pct: {abs(dd):.2f} > {threshold}")

    # min_profit_factor
    threshold = _lookup(filters_config, "min_profit_factor")
    if threshold is not None:
        pf = result.get("profit_factor")
        if pf is None:
            if reject_missing:
                pass
        elif float(pf) < float(threshold):
            reasons.append(f"min_profit_factor: {pf} < {threshold}")

    # min_net_profit
    threshold = _lookup(filters_config, "min_net_profit")
    if threshold is not None:
        np = result.get("net_profit")
        if np is None:
            if reject_missing:
                pass
        elif float(np) < float(threshold):
            reasons.append(f"min_net_profit: {np} < {threshold}")

    # min_winrate — non-core metric; missing => skip the filter silently.
    threshold = _lookup(filters_config, "min_winrate")
    if threshold is not None:
        wr = result.get("winrate")
        if wr is not None and float(wr) < float(threshold):
            reasons.append(f"min_winrate: {wr} < {threshold}")

    # max_consecutive_losses — non-core; missing => skip filter silently.
    threshold = _lookup(filters_config, "max_consecutive_losses")
    if threshold is not None:
        n = result.get("maximal_consecutive_losses")
        if n is not None and int(n) > int(threshold):
            reasons.append(f"max_consecutive_losses: {n} > {threshold}")

    # min_expected_payoff — non-core; missing => skip filter silently.
    threshold = _lookup(filters_config, "min_expected_payoff")
    if threshold is not None:
        ep = result.get("expected_payoff")
        if ep is not None and float(ep) < float(threshold):
            reasons.append(f"min_expected_payoff: {ep} < {threshold}")

    return (len(reasons) == 0), reasons
