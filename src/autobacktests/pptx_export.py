"""Build a decision-summary PowerPoint deck for a finished test."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any, Mapping

from pptx import Presentation
from pptx.util import Inches, Pt

from utils.config_loader import REPO_ROOT

PPTX_EXPORTS_DIR = REPO_ROOT / "exports_pptx"


def exported_pptx_path(run_id: str) -> Path:
    safe = "".join(ch if ch.isalnum() or ch in ("_", "-") else "_" for ch in run_id)
    return PPTX_EXPORTS_DIR / f"{safe}_results.pptx"


def copy_pptx_to_exports(run_id: str, source_path: Path) -> Path:
    source = Path(source_path)
    if not source.is_file():
        raise FileNotFoundError(f"pptx not found: {source}")
    target = exported_pptx_path(run_id)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)
    return target


def _add_title_slide(prs: Presentation, title: str, subtitle: str) -> None:
    slide = prs.slides.add_slide(prs.slide_layouts[0])
    slide.shapes.title.text = title
    slide.placeholders[1].text = subtitle


def _add_bullet_slide(prs: Presentation, title: str, bullets: list[str]) -> None:
    slide = prs.slides.add_slide(prs.slide_layouts[1])
    slide.shapes.title.text = title
    body = slide.placeholders[1].text_frame
    body.clear()
    for i, line in enumerate(bullets):
        p = body.paragraphs[0] if i == 0 else body.add_paragraph()
        p.text = line
        p.level = 0
        p.font.size = Pt(18)


def build_pptx(data: Mapping[str, Any], output_path: Path) -> Path:
    """Write a concise results deck from the same payload as Excel export."""
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    cfg = data.get("config") or {}
    best = data.get("best_wfa") or {}
    best_robust = data.get("best_robust_wfa") or {}
    best_summary = (best.get("summary") or {})
    robust_summary = (best_robust.get("summary") or {})
    ranked = list(data.get("candidate_rankings") or [])

    verdict = "INCONCLUSIVE"
    if robust_summary.get("passed_wfa") == 1:
        verdict = "PASS"
    elif best.get("candidate_id") is not None:
        verdict = "FAIL"

    prs = Presentation()
    _add_title_slide(
        prs,
        f"MT5 Autobacktests — {cfg.get('ea', '')}",
        f"{cfg.get('symbol', '')} / {cfg.get('timeframe', '')}\n"
        f"{cfg.get('start_date', '')} → {cfg.get('end_date', '')}",
    )

    _add_bullet_slide(
        prs,
        "Verdict",
        [
            f"Decision: {verdict}",
            f"Best research candidate: #{best.get('candidate_id', '—')}",
            f"Best robust candidate: #{best_robust.get('candidate_id', '—')}",
            f"WFA score: {best_summary.get('final_wfa_score', '—')}",
            f"Win-cycle ratio: {best_summary.get('win_cycle_ratio', '—')}",
        ],
    )

    _add_bullet_slide(
        prs,
        "Protocol",
        [
            "1. OHLC genetic optimization on full period",
            f"2. Top {cfg.get('top_pct', 1)}% → tick validation (every tick real)",
            f"3. Top {cfg.get('wfa_pct', 30)}% tick survivors → WFA strict fixed_params",
            "4. OOS windows judge robustness without re-optimization",
        ],
    )

    timeline_lines = []
    for c in ranked[:5]:
        timeline_lines.append(
            f"#{c.get('candidate_id')} rank={c.get('research_rank')} "
            f"status={c.get('status')} score={c.get('composite_score')}"
        )
    if not timeline_lines:
        timeline_lines = ["No WFA candidates recorded."]
    _add_bullet_slide(prs, "Candidate ranking", timeline_lines)

    reasons = list(best.get("summary_reasons") or [])
    _add_bullet_slide(
        prs,
        "Key results",
        [
            f"Total OOS profit: {best_summary.get('total_oos_profit', '—')}",
            f"Max OOS DD %: {best_summary.get('max_oos_drawdown_pct', '—')}",
            f"Total OOS trades: {best_summary.get('total_oos_trades', '—')}",
            *(reasons[:4] or ["No rejection reasons."]),
        ],
    )

    params = best_robust.get("params") or best.get("params") or {}
    param_lines = [f"{k} = {v}" for k, v in sorted(params.items())[:12]]
    if not param_lines:
        param_lines = ["No parameters exported."]
    label = "Recommended params (robust)" if robust_summary.get("passed_wfa") == 1 else "Params (audit only)"
    _add_bullet_slide(prs, label, param_lines)

    _add_bullet_slide(
        prs,
        "Notice",
        [
            "WFA strict fixed_params tests the same tick-validated set on each OOS window.",
            "Train zones provide context; OOS zones determine robustness.",
            "A high OHLC score alone does not guarantee live viability.",
            "Use Excel for full audit tables and cycle-level detail.",
        ],
    )

    prs.save(str(output_path))
    return output_path
