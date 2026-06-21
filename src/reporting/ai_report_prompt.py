"""Build LLM prompts asking for a strategy review.

The prompt is engineered so that the model uses ONLY the metrics we feed
it and never invents data. The output structure (six labeled sections) is
also fixed, which makes downstream parsing predictable.

This module is intentionally DB-free — the caller assembles the data dict
(typically via `report_builder.gather_group_data`) and passes it in.
"""

from __future__ import annotations

import json
from typing import Any, Mapping


_SYSTEM = (
    "You are a senior quantitative analyst reviewing a backtested trading "
    "strategy. You analyze data only; you do not predict future returns.\n\n"
    "Hard rules:\n"
    "- Use ONLY the numbers and facts I provide below. Do NOT invent symbols, "
    "metrics, dates, parameters or context that aren't in the data.\n"
    "- If a metric is missing or null, say so plainly rather than guessing.\n"
    "- Hedge every claim about future behavior; backtests prove nothing "
    "about forward performance.\n"
    "- Flag any sign of overfitting, data snooping, regime dependency or "
    "insufficient sample size.\n"
    "- Output professional, concise English. No marketing language."
)


_INSTRUCTIONS = (
    "Produce a review with the following sections, in order:\n\n"
    "1. **Strengths** — what the data actually supports.\n"
    "2. **Weaknesses** — concrete weak signals, missing evidence, brittle metrics.\n"
    "3. **Robustness** — what we know about OOS vs IS, cycle stability, "
    "parameter sensitivity (when data is available).\n"
    "4. **Risks** — drawdown, tail loss, market-regime exposure, execution "
    "model limitations.\n"
    "5. **Conclusion** — pick exactly one of:\n"
    "     - Rejected\n"
    "     - Needs more testing\n"
    "     - Candidate for demo forward test\n"
    "     - Candidate for live micro allocation\n"
    "   …with an explicit justification grounded in the metrics.\n"
    "6. **Next steps** — concrete actions: more cycles, broader symbols, "
    "stress on specific parameters, etc.\n\n"
    "Length budget: 250–500 words. No bullet may make a claim that isn't "
    "supported by the data below."
)


_CYCLE_KEYS: tuple[str, ...] = (
    "cycle", "train_start", "train_end", "test_start", "test_end",
    "oos_net_profit", "oos_drawdown_pct", "oos_profit_factor", "oos_trades",
    "is_net_profit", "is_drawdown_pct", "is_oos_ratio", "passed_cycle",
)

_CANDIDATE_KEYS: tuple[str, ...] = (
    "rank", "score", "params", "selected_for_wfa",
)


def _trim_for_prompt(data: Mapping[str, Any]) -> dict[str, Any]:
    """Reduce `data` to what the LLM needs, dropping large per-row tables."""
    out: dict[str, Any] = {
        "group_id": data.get("group_id"),
        "strategy": data.get("strategy"),
        "symbol": data.get("symbol"),
        "timeframe": data.get("timeframe"),
    }

    summary = data.get("wfa_summary")
    if isinstance(summary, Mapping):
        out["wfa_summary"] = dict(summary)

    cycles = data.get("wfa_cycles") or []
    out["wfa_cycles"] = [
        {k: c.get(k) for k in _CYCLE_KEYS}
        for c in cycles[:50]
    ]

    candidates = data.get("candidates") or []
    out["candidates_top_10"] = [
        {k: c.get(k) for k in _CANDIDATE_KEYS}
        for c in candidates[:10]
    ]

    results = data.get("results") or []
    if results:
        scores = [r["final_score"] for r in results if r.get("final_score") is not None]
        out["optimization_summary"] = {
            "total_runs":      len(results),
            "passed_filters":  sum(1 for r in results if (r.get("passed_filters") or 0) == 1),
            "max_score":       max(scores) if scores else None,
            "median_score":    sorted(scores)[len(scores) // 2] if scores else None,
            "min_score":       min(scores) if scores else None,
        }
    return out


def build_ai_prompt(group_data: Mapping[str, Any]) -> str:
    """Return a complete prompt string ready to feed into an LLM (legacy, single-string).

    Kept for backward compat with anything that wants one blob. New code should
    use `build_ai_messages` which returns (system, user) separately so it maps
    cleanly to chat APIs.
    """
    if not isinstance(group_data, Mapping):
        raise TypeError("group_data must be a mapping")
    safe = _trim_for_prompt(group_data)
    payload = json.dumps(safe, indent=2, default=str, ensure_ascii=False)
    return (
        f"{_SYSTEM}\n\n"
        "# Data\n\n"
        f"```json\n{payload}\n```\n\n"
        f"{_INSTRUCTIONS}\n"
    )


def build_ai_messages(group_data: Mapping[str, Any]) -> tuple[str, str]:
    """Return (system, user) suitable for an Anthropic/OpenAI chat call.

    The system message carries the role + hard rules (never changes per call);
    the user message carries the data payload and the output instructions.
    Splitting them this way lets prompt caching kick in on the system side.
    """
    if not isinstance(group_data, Mapping):
        raise TypeError("group_data must be a mapping")
    safe = _trim_for_prompt(group_data)
    payload = json.dumps(safe, indent=2, default=str, ensure_ascii=False)
    user = (
        "# Data\n\n"
        f"```json\n{payload}\n```\n\n"
        f"{_INSTRUCTIONS}\n"
    )
    return _SYSTEM, user
