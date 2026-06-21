"""Rank scored results and select the top candidates for WFA.

Selection helpers (`select_top_percent`, `select_top_n`) drop results that
failed hard filters BEFORE ranking. `rank_results` ranks whatever it is
given — callers can pre-filter if they want a different policy.

Tie-break order matches the spec:
    final_score desc, drawdown_pct asc, trades desc, stability_score desc.
"""

from __future__ import annotations

from typing import Any, Mapping, Sequence

from utils.exceptions import ScoringError


_SENTINEL_DRAWDOWN = 1e9  # so missing dd loses every tie-break
_SENTINEL_STAB = -1.0


def _sort_key(result: Mapping[str, Any]) -> tuple:
    score = float(result.get("final_score") or 0.0)
    # `or` would short-circuit on a 0 drawdown; check None explicitly.
    dd_raw = None
    for k in ("drawdown_pct", "equity_drawdown_pct", "balance_drawdown_pct"):
        v = result.get(k)
        if v is not None:
            dd_raw = v
            break
    try:
        dd = abs(float(dd_raw)) if dd_raw is not None else _SENTINEL_DRAWDOWN
    except (TypeError, ValueError):
        dd = _SENTINEL_DRAWDOWN
    try:
        trades = int(result.get("trades") or 0)
    except (TypeError, ValueError):
        trades = 0
    try:
        stab = float(result.get("stability_score") or _SENTINEL_STAB)
    except (TypeError, ValueError):
        stab = _SENTINEL_STAB
    return (-score, dd, -trades, -stab)


def _passed_filter(result: Mapping[str, Any]) -> bool:
    """Treat passed_filters as truthy unless explicitly 0/False."""
    v = result.get("passed_filters")
    if v is None:
        return True
    return bool(v)


def rank_results(results: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Sort `results` by composite score with deterministic tie-breakers.

    Returns a new list of dicts, each annotated with a 1-indexed `rank`.
    The input is not mutated.
    """
    sorted_results = sorted(results or [], key=_sort_key)
    ranked: list[dict[str, Any]] = []
    for i, r in enumerate(sorted_results, start=1):
        if not isinstance(r, Mapping):
            raise ScoringError(f"rank_results: entry is not a mapping: {r!r}")
        out = dict(r)
        out["rank"] = i
        ranked.append(out)
    return ranked


def select_top_percent(
    results: Sequence[Mapping[str, Any]],
    percent: float = 10.0,
) -> list[dict[str, Any]]:
    """Return the top `percent` of results that passed hard filters.

    At least one result is kept whenever the input has any survivors.
    """
    if percent <= 0 or percent > 100:
        raise ScoringError(f"percent must be in (0, 100], got {percent!r}")
    eligible = [r for r in (results or []) if _passed_filter(r)]
    if not eligible:
        return []
    ranked = rank_results(eligible)
    n = max(1, int(round(len(ranked) * percent / 100.0)))
    return ranked[:n]


def select_top_n(
    results: Sequence[Mapping[str, Any]],
    n: int,
) -> list[dict[str, Any]]:
    """Return the top `n` results that passed hard filters."""
    if n <= 0:
        return []
    eligible = [r for r in (results or []) if _passed_filter(r)]
    if not eligible:
        return []
    return rank_results(eligible)[:n]


def persist_candidates(
    group_id: str,
    candidates: Sequence[Mapping[str, Any]],
    source_job_id: int,
    *,
    mark_selected: bool = True,
) -> list[int]:
    """Insert ranked candidates into the optimization_candidates table.

    Each candidate must carry `params`. `final_score` becomes the row's
    `score`. When `mark_selected=True` (default) every inserted candidate
    has `selected_for_wfa=1`.

    Returns the list of inserted row ids.
    """
    if not group_id:
        raise ScoringError("persist_candidates: group_id is required")
    if source_job_id is None:
        raise ScoringError("persist_candidates: source_job_id is required")

    # Import lazily: keeps scoring/ unit-testable without touching the DB.
    from db.repositories import CandidateRepository

    inserted: list[int] = []
    for cand in candidates:
        if not isinstance(cand, Mapping):
            raise ScoringError(f"persist_candidates: entry is not a mapping: {cand!r}")
        if "params" not in cand:
            raise ScoringError(
                f"persist_candidates: candidate is missing 'params': {cand!r}"
            )
        record = {
            "source_job_id":    int(source_job_id),
            "group_id":         group_id,
            "strategy":         cand.get("strategy", ""),
            "symbol":           cand.get("symbol"),
            "timeframe":        cand.get("timeframe"),
            "params":           cand["params"],
            "score":            cand.get("final_score"),
            "rank":             cand.get("rank"),
            "selected_for_wfa": 1 if mark_selected else 0,
        }
        inserted.append(CandidateRepository.insert_candidate(record))
    return inserted
