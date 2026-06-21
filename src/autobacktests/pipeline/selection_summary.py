"""OHLC pass statistics for selection diagnostics."""

from __future__ import annotations

from collections import Counter
from typing import Any, Mapping

from autobacktests.models import ScoredPass


def summarize_ohlc_passes(
    passes: list[ScoredPass | Mapping[str, Any]],
) -> dict[str, Any]:
    """Aggregate pass counts and top filter rejection reasons."""
    as_dicts = [
        p.to_dict() if isinstance(p, ScoredPass) else dict(p)
        for p in passes
    ]
    total = len(as_dicts)
    passed = sum(1 for p in as_dicts if p.get("passed_filters"))
    failed = total - passed

    reason_counts: Counter[str] = Counter()
    for p in as_dicts:
        if p.get("passed_filters"):
            continue
        for reason in p.get("filter_reasons") or []:
            # Use first token before ':' as bucket key when possible.
            key = str(reason).split(":", 1)[0].strip() or str(reason)
            reason_counts[key] += 1

    top_rejection_reasons = dict(reason_counts.most_common(5))
    return {
        "total_passes": total,
        "passed_filters": passed,
        "failed_filters": failed,
        "top_rejection_reasons": top_rejection_reasons,
    }


def format_selection_failure_message(
    summary: Mapping[str, Any],
    *,
    fallback_if_empty: bool,
    selected_count: int,
) -> str:
    """Build a user-facing error when no OHLC candidates are selected."""
    total = int(summary.get("total_passes") or 0)
    passed = int(summary.get("passed_filters") or 0)
    top = summary.get("top_rejection_reasons") or {}

    if total == 0:
        return (
            "0 OHLC passes in report — optimization produced no usable passes. "
            "Check ohlc/report.html, date range, symbol/timeframe, and EA inputs."
        )

    parts = [
        f"0 OHLC candidates for tick: {total} passes scored, {passed} passed filters.",
    ]
    if top:
        reasons = ", ".join(f"{k} ({v})" for k, v in list(top.items())[:3])
        parts.append(f"Top rejections: {reasons}.")
    if not fallback_if_empty:
        parts.append("fallback_if_empty is false in config.json.")
    else:
        parts.append(
            "Loosen config/filters.yaml or inspect ohlc/passes.json and selection_summary.json."
        )
    return " ".join(parts)
