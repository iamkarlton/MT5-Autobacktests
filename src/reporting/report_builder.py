"""Build the final per-strategy and per-campaign markdown reports.

Public API:
- gather_group_data(group_id)          -> dict   (assembled from repos)
- build_strategy_report(group_id, data=None) -> str (markdown)
- build_campaign_report(campaign_id)   -> str   (markdown)
- export_report_markdown(text, path)   -> Path

The report is intentionally factual: every line either restates a number
from the DB or applies one of the documented verdict heuristics. No
forward-looking claims are made; the disclaimer at the bottom is the
single source of truth on what these numbers do and do not prove.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping

from db import database
from db.repositories import (
    CandidateRepository,
    JobRepository,
    ResultRepository,
    WFARepository,
)


_DISCLAIMER = (
    "> **Disclaimer.** Backtested or out-of-sample results are **not** a "
    "guarantee of future performance. The metrics in this report reflect a "
    "finite historical sample and are subject to overfitting, regime shifts, "
    "data quality issues and execution costs that this workflow cannot fully "
    "model. Treat every verdict below as a hypothesis to challenge, not as a "
    "forecast. Live trading carries the risk of partial or total capital loss."
)


# --- Data gathering --------------------------------------------------------


def gather_group_data(group_id: str) -> dict[str, Any]:
    """Pull everything needed by the report into a single dict."""
    jobs = JobRepository.fetch_jobs_by_group(group_id)
    results = ResultRepository.get_by_group(group_id)
    candidates = CandidateRepository.get_by_group(group_id)
    wfa_cycles = WFARepository.get_results_by_group(group_id)
    wfa_summary = WFARepository.get_summary_by_group(group_id)

    pivot = jobs[0] if jobs else {}
    return {
        "group_id": group_id,
        "strategy": pivot.get("strategy"),
        "symbol": pivot.get("symbol"),
        "timeframe": pivot.get("timeframe"),
        "jobs": jobs,
        "results": results,
        "candidates": candidates,
        "wfa_cycles": wfa_cycles,
        "wfa_summary": wfa_summary,
    }


# --- Verdict heuristic -----------------------------------------------------


def compute_verdict(data: Mapping[str, Any]) -> str:
    """Pick one of the four allowed verdicts from the available metrics.

    Order of checks (first match wins):
      1. No WFA data at all   -> "Needs more testing"
      2. passed_wfa == 0      -> "Rejected"
      3. score<0.5 / overfit>0.5 / cycles<3 -> "Needs more testing"
      4. score>=0.7 / overfit<0.3 / cycles>=4 -> "Candidate for live micro allocation"
      5. otherwise             -> "Candidate for demo forward test"
    """
    summary = data.get("wfa_summary") or {}
    if not summary:
        return "Needs more testing"
    if not int(summary.get("passed_wfa") or 0):
        return "Rejected"
    score = float(summary.get("final_wfa_score") or 0)
    overfit = float(summary.get("overfit_penalty") or 0)
    total = int(summary.get("total_cycles") or 0)
    if score < 0.5 or overfit > 0.5 or total < 3:
        return "Needs more testing"
    if score >= 0.7 and overfit < 0.3 and total >= 4:
        return "Candidate for live micro allocation"
    return "Candidate for demo forward test"


# --- Section builders ------------------------------------------------------


def _fmt(v: Any) -> str:
    if v is None:
        return "n/a"
    if isinstance(v, float):
        return f"{v:.2f}"
    return str(v)


def _section_exec_summary(data: Mapping[str, Any], verdict: str) -> str:
    summary = data.get("wfa_summary") or {}
    bits = [
        f"# Strategy report — `{data.get('group_id', 'unknown')}`",
        "",
        f"_Generated: {datetime.now().isoformat(timespec='seconds')}_",
        "",
        "## Executive summary",
        "",
        f"- **Group**: `{data.get('group_id')}`",
        f"- **Strategy / Symbol / Timeframe**: "
        f"`{data.get('strategy')}` / `{data.get('symbol')}` / `{data.get('timeframe')}`",
        f"- **Verdict**: **{verdict}**",
    ]
    if summary:
        bits += [
            f"- **WFA cycles**: {summary.get('total_cycles')} "
            f"(profitable: {summary.get('profitable_cycles')}, "
            f"ratio: {float(summary.get('win_cycle_ratio') or 0):.2%})",
            f"- **Total OOS profit**: {float(summary.get('total_oos_profit') or 0):,.2f}",
            f"- **Final WFA score**: {float(summary.get('final_wfa_score') or 0):.3f}",
        ]
    return "\n".join(bits)


def _section_identity(data: Mapping[str, Any]) -> str:
    jobs = data.get("jobs") or []
    pivot = jobs[0] if jobs else {}
    payload = pivot.get("payload") if isinstance(pivot.get("payload"), dict) else {}
    return "\n".join([
        "## Strategy info",
        "",
        f"- **Strategy**: {data.get('strategy') or 'unknown'}",
        f"- **Symbol**: {data.get('symbol') or 'unknown'}",
        f"- **Timeframe**: {data.get('timeframe') or 'unknown'}",
        f"- **Date range**: {payload.get('start_date', '?')} → {payload.get('end_date', '?')}",
        f"- **Strategy config**: `{payload.get('strategy_config_path', '?')}`",
    ])


def _section_optimization(data: Mapping[str, Any]) -> str:
    results = data.get("results") or []
    if not results:
        return "## Optimization results\n\n_No optimization results recorded._"
    n = len(results)
    passed = sum(1 for r in results if (r.get("passed_filters") or 0) == 1)
    scores = [r["final_score"] for r in results if r.get("final_score") is not None]
    profits = [r["net_profit"] for r in results if r.get("net_profit") is not None]
    lines = [
        "## Optimization results",
        "",
        f"- Total runs: **{n}**",
        f"- Passed hard filters: **{passed}** ({(passed / n * 100 if n else 0):.1f}%)",
    ]
    if scores:
        lines.append(f"- Max composite score: **{max(scores):.3f}**")
        lines.append(f"- Mean composite score: **{sum(scores) / len(scores):.3f}**")
    if profits:
        lines.append(f"- Net profit range: **{min(profits):,.2f} … {max(profits):,.2f}**")
    return "\n".join(lines)


def _section_filters(data: Mapping[str, Any]) -> str:
    results = data.get("results") or []
    if not results:
        return ""
    rejected = [r for r in results if (r.get("passed_filters") or 0) == 0]
    if not rejected:
        return "## Filter results\n\n_All runs passed hard filters._"
    reason_counts: dict[str, int] = {}
    for r in rejected:
        raw = r.get("raw_metrics") or {}
        reasons = raw.get("_filter_reasons") if isinstance(raw, dict) else None
        if isinstance(reasons, list):
            for reason in reasons:
                key = reason.split(":")[0].strip() if isinstance(reason, str) else str(reason)
                reason_counts[key] = reason_counts.get(key, 0) + 1
    lines = [
        "## Filter results",
        "",
        f"- Rejected runs: **{len(rejected)}**",
    ]
    if reason_counts:
        lines.append("")
        lines.append("Top rejection reasons:")
        for k, c in sorted(reason_counts.items(), key=lambda x: -x[1])[:5]:
            lines.append(f"- `{k}`: {c}")
    return "\n".join(lines)


def _section_candidates(data: Mapping[str, Any]) -> str:
    cands = data.get("candidates") or []
    if not cands:
        return "## Top candidates\n\n_No candidates selected._"
    lines = [
        "## Top candidates",
        "",
        "| Rank | Score | Selected for WFA | Params |",
        "|------|-------|------------------|--------|",
    ]
    for c in cands[:10]:
        rank = c.get("rank") or "-"
        score = c.get("score")
        score_s = f"{score:.3f}" if isinstance(score, (int, float)) else "n/a"
        params = c.get("params") or {}
        if isinstance(params, dict):
            params_s = ", ".join(f"{k}={v}" for k, v in list(params.items())[:6])
        else:
            params_s = str(params)
        selected = "yes" if int(c.get("selected_for_wfa") or 0) else "no"
        lines.append(f"| {rank} | {score_s} | {selected} | {params_s or '_empty_'} |")
    return "\n".join(lines)


def _section_wfa(data: Mapping[str, Any]) -> str:
    summary = data.get("wfa_summary") or {}
    cycles = data.get("wfa_cycles") or []
    if not summary and not cycles:
        return "## WFA results\n\n_No WFA results yet._"

    lines = ["## WFA results", ""]
    if summary:
        lines.append("**Summary**")
        lines.append("")
        for k in (
            "total_cycles", "profitable_cycles", "win_cycle_ratio",
            "total_oos_profit", "average_oos_profit", "worst_cycle_profit",
            "max_oos_drawdown_pct", "stability_score", "overfit_penalty",
            "final_wfa_score", "passed_wfa",
        ):
            if k in summary:
                lines.append(f"- **{k}**: {_fmt(summary[k])}")
        lines.append("")
    if cycles:
        lines.append("**Cycles**")
        lines.append("")
        lines.append("| Cycle | Train | Test | OOS PNL | OOS DD% | OOS PF | IS/OOS | Passed |")
        lines.append("|-------|-------|------|---------|---------|--------|--------|--------|")
        for c in cycles[:20]:
            lines.append(
                f"| {c.get('cycle')} | "
                f"{c.get('train_start')}→{c.get('train_end')} | "
                f"{c.get('test_start')}→{c.get('test_end')} | "
                f"{_fmt(c.get('oos_net_profit'))} | "
                f"{_fmt(c.get('oos_drawdown_pct'))} | "
                f"{_fmt(c.get('oos_profit_factor'))} | "
                f"{_fmt(c.get('is_oos_ratio'))} | "
                f"{c.get('passed_cycle')} |"
            )
    return "\n".join(lines)


def _section_risk(data: Mapping[str, Any]) -> str:
    results = data.get("results") or []
    summary = data.get("wfa_summary") or {}
    lines = ["## Risk analysis", ""]
    dds = [r.get("drawdown_pct") for r in results if r.get("drawdown_pct") is not None]
    recovery = [r.get("recovery_factor") for r in results if r.get("recovery_factor") is not None]
    if dds:
        srt = sorted(dds)
        lines.append(
            f"- Optimization drawdown range: min={srt[0]:.2f}%, "
            f"max={srt[-1]:.2f}%, median={srt[len(srt) // 2]:.2f}%"
        )
    if recovery:
        lines.append(f"- Recovery factor range: min={min(recovery):.2f}, max={max(recovery):.2f}")
    if summary.get("max_oos_drawdown_pct") is not None:
        lines.append(f"- WFA max OOS drawdown: **{float(summary['max_oos_drawdown_pct']):.2f}%**")
    if summary.get("worst_cycle_profit") is not None:
        lines.append(f"- Worst OOS cycle profit: {_fmt(summary['worst_cycle_profit'])}")
    if len(lines) == 2:
        lines.append("_Insufficient data._")
    return "\n".join(lines)


def _section_stability(data: Mapping[str, Any]) -> str:
    results = data.get("results") or []
    summary = data.get("wfa_summary") or {}
    lines = ["## Stability analysis", ""]
    stab_values = [r.get("stability_score") for r in results if r.get("stability_score") is not None]
    if stab_values:
        srt = sorted(stab_values)
        lines.append(f"- Optimization stability (median): {srt[len(srt) // 2]:.3f}")
    if summary.get("stability_score") is not None:
        lines.append(f"- WFA stability_score: **{float(summary['stability_score']):.3f}**")
    if summary.get("win_cycle_ratio") is not None:
        lines.append(f"- Profitable-cycle ratio: {float(summary['win_cycle_ratio']):.2%}")
    if len(lines) == 2:
        lines.append("_Insufficient data._")
    return "\n".join(lines)


def _section_overfit(data: Mapping[str, Any]) -> str:
    summary = data.get("wfa_summary") or {}
    cycles = data.get("wfa_cycles") or []
    lines = ["## Overfitting risk", ""]
    if not summary and not cycles:
        lines.append("_No WFA data — overfitting risk cannot be assessed._")
        return "\n".join(lines)
    if summary.get("overfit_penalty") is not None:
        lines.append(
            f"- Overfit penalty: **{float(summary['overfit_penalty']):.3f}** "
            "(0 = no signal, 1 = severe overfit)"
        )
    bad = [c for c in cycles
           if c.get("is_oos_ratio") is not None and abs(float(c["is_oos_ratio"])) > 3]
    if bad:
        lines.append(
            f"- {len(bad)} cycle(s) show |IS / OOS| > 3, which suggests in-sample "
            "tuning didn't translate to out-of-sample performance for those windows."
        )
    if len(lines) == 2:
        lines.append("_No clear overfit signal in the available data._")
    return "\n".join(lines)


def _section_stress(data: Mapping[str, Any]) -> str:
    jobs = data.get("jobs") or []
    stress = [j for j in jobs if j.get("type") == "stress"]
    if not stress:
        return "## Stress test\n\n_Stress testing has not been run for this group._"
    return (
        "## Stress test\n\n"
        f"_Found {len(stress)} stress job(s); detailed analysis is pending the "
        "stress engine module._"
    )


def _section_conclusion(verdict: str) -> str:
    suggestions = {
        "Rejected":
            "Discard, revisit the trading idea, or rerun on a different "
            "instrument / timeframe before allocating any further compute.",
        "Needs more testing":
            "Extend the date range, add cycles, run stress scenarios and "
            "inspect parameter sensitivity before any forward exposure.",
        "Candidate for demo forward test":
            "Run on a demo account for at least one full OOS period before "
            "risking capital. Re-evaluate after the first month.",
        "Candidate for live micro allocation":
            "Eligible for a small live position with strict risk caps "
            "(e.g. ≤1% of portfolio). Monitor closely for regime shift.",
    }
    return "\n".join([
        "## Conclusion",
        "",
        f"**Verdict:** {verdict}",
        "",
        suggestions.get(verdict, ""),
    ])


# --- Public builders -------------------------------------------------------


def build_strategy_report(
    group_id: str,
    *,
    data: Mapping[str, Any] | None = None,
) -> str:
    """Return a complete markdown report for one (strategy, symbol, TF) group."""
    if data is None:
        data = gather_group_data(group_id)
    verdict = compute_verdict(data)
    sections = [
        _section_exec_summary(data, verdict),
        _section_identity(data),
        _section_optimization(data),
        _section_filters(data),
        _section_candidates(data),
        _section_wfa(data),
        _section_risk(data),
        _section_stability(data),
        _section_overfit(data),
        _section_stress(data),
        _section_conclusion(verdict),
        "## Disclaimer\n\n" + _DISCLAIMER,
    ]
    return "\n\n".join(s for s in sections if s and s.strip())


def build_campaign_report(campaign_id: int) -> str:
    """Cross-group summary for a campaign."""
    row = database.fetch_one(
        "SELECT id, name, status, config, created_at, started_at, finished_at "
        "FROM campaigns WHERE id=?",
        (campaign_id,),
    )
    if row is None:
        return f"# Campaign report\n\n_Campaign {campaign_id} not found._"
    row = dict(row)
    cfg: dict = {}
    if row.get("config"):
        try:
            cfg = json.loads(row["config"])
        except (json.JSONDecodeError, TypeError):
            cfg = {}

    # Find groups produced by this campaign via the payload annotation.
    # The exact key "campaign_id" with a non-quoted int is what
    # scheduler._annotate_job_with_campaign writes.
    rows = database.fetch_all(
        "SELECT DISTINCT group_id FROM jobs WHERE payload LIKE ?",
        (f'%"campaign_id": {int(campaign_id)}%',),
    )
    groups = [r["group_id"] for r in rows if r["group_id"]]

    lines = [
        f"# Campaign report — `{row['name']}` (id={campaign_id})",
        "",
        f"_Generated: {datetime.now().isoformat(timespec='seconds')}_",
        "",
        f"- **Status**: {row['status']}",
        f"- **Created**: {row['created_at']}",
        f"- **Started**: {row.get('started_at') or 'n/a'}",
        f"- **Finished**: {row.get('finished_at') or 'n/a'}",
        f"- **Strategies**: {cfg.get('strategies') or 'n/a'}",
        f"- **Symbols**: {cfg.get('symbols') or '_from strategy universe_'}",
        f"- **Timeframes**: {cfg.get('timeframes') or '_from strategy universe_'}",
        f"- **Groups touched**: {len(groups)}",
        "",
        "## Per-group verdicts",
        "",
    ]
    if not groups:
        lines.append("_No groups recorded for this campaign yet._")
    else:
        lines.append("| Group | Verdict | Final WFA score | Total OOS profit |")
        lines.append("|---|---|---|---|")
        for g in groups:
            d = gather_group_data(g)
            v = compute_verdict(d)
            s = d.get("wfa_summary") or {}
            score = float(s.get("final_wfa_score") or 0)
            oos = float(s.get("total_oos_profit") or 0)
            lines.append(f"| `{g}` | {v} | {score:.3f} | {oos:,.2f} |")

    lines += ["", "## Disclaimer", "", _DISCLAIMER]
    return "\n".join(lines)


def export_report_markdown(report_text: str, output_path: str | Path) -> Path:
    """Write the markdown text to disk, creating parent dirs if needed."""
    p = Path(output_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(report_text, encoding="utf-8")
    return p
