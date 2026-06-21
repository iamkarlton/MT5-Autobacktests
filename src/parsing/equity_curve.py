"""Reconstruct an equity curve from an MT5 HTML report.

MT5 doesn't embed the equity series as data — only as a rendered image.
We rebuild it from the deals table at the bottom of the report by walking
the per-deal `balance` column. If no usable deals table is present we
return None and log a warning; the rest of the pipeline must not crash.

Notes on metric formulas (the user didn't specify, so the choices below
are explicit and unit-tested):

  equity_smoothness     = 1 / (1 + 100 * returns_std)        in (0, 1]
  equity_regression_r2  = R² of equity vs. time (linear)     in [0, 1]
  stability_score       = mean(equity_smoothness, equity_regression_r2)

These are heuristics, not domain-anchored constants. Replace with better
ones once the strategies require it.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .html_parser import find_deals_table
from .metric_mapper import clean_numeric_value

log = logging.getLogger(__name__)


# --- Public API -------------------------------------------------------------


def extract_equity_curve_from_report(report_path: str | Path) -> pd.DataFrame | None:
    """Return an equity curve DataFrame, or None if the report has no deals.

    The DataFrame has at minimum a `balance` column and, when available, an
    `equity` column and a `time` index/column.
    """
    deals_table = find_deals_table(report_path)
    if deals_table is None:
        log.warning("no deals table in report %s — equity curve unavailable", report_path)
        return None
    df = reconstruct_equity_from_deals(deals_table)
    if df is None or df.empty:
        log.warning("deals table in %s yielded no equity samples", report_path)
        return None
    return df


def reconstruct_equity_from_deals(
    deals_table: list[list[str]] | pd.DataFrame,
) -> pd.DataFrame | None:
    """Build an equity DataFrame from a deals table.

    Accepts either a raw HTML-extracted table (list of rows, first row is
    the header) or an already-shaped DataFrame.

    Returns a DataFrame with columns:
        time     (datetime, optional — present iff the table had a time-like column)
        balance  (float)
        equity   (float, equal to balance when MT5 didn't expose it)
    """
    if deals_table is None:
        return None
    if isinstance(deals_table, pd.DataFrame):
        df = deals_table.copy()
        df.columns = [str(c).strip().lower() for c in df.columns]
    else:
        if len(deals_table) < 2:
            return None
        header = [str(c).strip().lower() for c in deals_table[0]]
        rows = deals_table[1:]
        # Trim or pad each row to header width.
        normalized = [
            (row + [""] * (len(header) - len(row)))[: len(header)]
            for row in rows
        ]
        df = pd.DataFrame(normalized, columns=header)

    if df.empty:
        return None

    # Locate the balance column. Names vary slightly across MT5 versions.
    bal_col = _find_column(df, ("balance",))
    if bal_col is None:
        return None
    balance = df[bal_col].map(clean_numeric_value)
    balance = pd.to_numeric(balance, errors="coerce").dropna()
    if balance.empty:
        return None

    eq_col = _find_column(df, ("equity",))
    equity = (
        pd.to_numeric(df[eq_col].map(clean_numeric_value), errors="coerce")
        if eq_col else balance.copy()
    )

    time_col = _find_column(df, ("time", "date", "time / date", "open time", "close time"))
    if time_col:
        time = pd.to_datetime(df[time_col], errors="coerce")
        out = pd.DataFrame({"time": time, "balance": balance, "equity": equity})
        # Keep rows where balance is numeric; drop trailing NaT times tolerantly.
        out = out[out["balance"].notna()].reset_index(drop=True)
    else:
        out = pd.DataFrame({"balance": balance, "equity": equity}).reset_index(drop=True)
        out = out[out["balance"].notna()].reset_index(drop=True)
    return out


def compute_equity_metrics(equity_df: pd.DataFrame | None) -> dict[str, Any]:
    """Compute summary metrics from an equity DataFrame.

    Returns an empty dict when the input is missing/empty (callers can merge
    safely with other metric dicts).
    """
    if equity_df is None or equity_df.empty:
        return {}

    if "equity" in equity_df.columns:
        series = pd.to_numeric(equity_df["equity"], errors="coerce").dropna()
    elif "balance" in equity_df.columns:
        series = pd.to_numeric(equity_df["balance"], errors="coerce").dropna()
    else:
        return {}

    if series.empty:
        return {}

    eq_start = float(series.iloc[0])
    eq_end = float(series.iloc[-1])
    eq_peak = float(series.max())

    # Max drawdown from running peak (percent of peak).
    running_peak = series.cummax()
    drawdown = (series - running_peak) / running_peak.replace(0, np.nan) * 100.0
    max_dd_pct = float(abs(drawdown.min())) if drawdown.notna().any() else 0.0

    # Per-step returns
    returns = series.pct_change().dropna()
    returns_std = float(returns.std()) if len(returns) > 1 else 0.0

    # R² of equity vs. time (linear regression)
    if len(series) >= 2:
        x = np.arange(len(series), dtype=float)
        y = series.values.astype(float)
        slope, intercept = np.polyfit(x, y, 1)
        y_pred = slope * x + intercept
        ss_res = float(np.sum((y - y_pred) ** 2))
        ss_tot = float(np.sum((y - y.mean()) ** 2))
        r2 = 1.0 - (ss_res / ss_tot) if ss_tot > 0 else 0.0
    else:
        r2 = 0.0

    smoothness = 1.0 / (1.0 + 100.0 * returns_std) if returns_std > 0 else 1.0
    stability = (max(0.0, r2) + smoothness) / 2.0

    return {
        "equity_start": eq_start,
        "equity_end": eq_end,
        "equity_peak": eq_peak,
        "max_equity_drawdown_pct": max_dd_pct,
        "returns_std": returns_std,
        "equity_smoothness": float(smoothness),
        "equity_regression_r2": float(r2),
        "stability_score": float(stability),
    }


# --- Helpers ---------------------------------------------------------------


def _find_column(df: pd.DataFrame, candidates: tuple[str, ...]) -> str | None:
    """Return the first column whose lowercase name matches one of `candidates`."""
    lookup = {str(c).strip().lower(): c for c in df.columns}
    for cand in candidates:
        if cand in lookup:
            return lookup[cand]
    # Loose contains-based fallback for slight variations ("Balance, USD" etc.).
    for col_lower, col_original in lookup.items():
        if any(cand in col_lower for cand in candidates):
            return col_original
    return None
