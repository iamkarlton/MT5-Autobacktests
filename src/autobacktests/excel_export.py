"""Build the 5-sheet results.xlsx for a finished test.

Sheets:
    Summary           : 2-column key/value (meta + verdict + best candidate)
    Top_OHLC_Passes   : top 10% of OHLC passes (audit), 1 row per pass + params cols
    Tick_Validation   : tick re-tests, 1 row per candidate + params cols
    WFA_Cycles        : 1 row per (candidate, cycle)
    WFA_Verdict       : 1 row per WFA candidate (aggregated)

Uses pandas + openpyxl. Each sheet has its header bolded + first row frozen.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any, Mapping

import pandas as pd
from openpyxl import Workbook
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table, TableStyleInfo

from utils.config_loader import REPO_ROOT


# Hard cap on the audit sheet — top 10% can be thousands of rows on big optis,
# Excel chokes past ~50k. 500 is plenty for visual inspection.
_TOP_PASSES_EXCEL_CAP = 500
EXCEL_EXPORTS_DIR = REPO_ROOT / "exports_excel"

_NAVY = "0F172A"
_BLUE = "2563EB"
_BLUE_DARK = "1E40AF"
_BLUE_SOFT = "DBEAFE"
_SLATE = "475569"
_BORDER = "CBD5E1"
_BG = "F8FAFC"
_GREEN = "059669"
_GREEN_SOFT = "D1FAE5"
_RED = "DC2626"
_RED_SOFT = "FEE2E2"
_AMBER = "D97706"
_AMBER_SOFT = "FEF3C7"


# --- Row builders ----------------------------------------------------------


def _summary_rows(data: Mapping[str, Any]) -> list[tuple[str, Any]]:
    """Build the (label, value) list for the Summary sheet."""
    cfg = data["config"]
    counts = data.get("counts", {})
    best = data.get("best_wfa") or {}
    best_summary = (best.get("summary") or {})

    verdict = "INCONCLUSIVE"
    if best_summary.get("passed_wfa") == 1:
        verdict = "PASS"
    elif best.get("candidate_id") is not None:
        verdict = "FAIL"

    rows: list[tuple[str, Any]] = [
        ("Run ID",                  cfg.get("run_id", "")),
        ("EA",                      cfg.get("ea", "")),
        ("Symbol / Timeframe",      f"{cfg.get('symbol', '')} / {cfg.get('timeframe', '')}"),
        ("Period",                  f"{cfg.get('start_date', '')} → {cfg.get('end_date', '')}"),
        ("OHLC passes",             counts.get("ohlc_passes", 0)),
        ("Top 10% kept (audit)",    counts.get("top_ohlc_kept", 0)),
        ("Tick candidates run",     counts.get("tick_candidates", 0)),
        ("WFA candidates run",      counts.get("wfa_candidates", 0)),
        ("WFA cycles per cand",     counts.get("wfa_cycles_per_cand", 0)),
        ("Overall verdict",         verdict),
    ]
    if best:
        rows.append((
            "Best WFA candidate",
            f"#{best.get('candidate_id')} "
            f"(OHLC score={_fmt_num(best.get('final_score_ohlc'))}, "
            f"tick score={_fmt_num(best.get('final_score_tick'))}, "
            f"WFA score={_fmt_num(best_summary.get('final_wfa_score'))})",
        ))
        rows += [
            ("Total OOS profit",       _fmt_num(best_summary.get("total_oos_profit"))),
            ("Avg OOS profit / cycle", _fmt_num(best_summary.get("average_oos_profit"))),
            ("Worst cycle",            _fmt_num(best_summary.get("worst_cycle_profit"))),
            ("Max OOS DD %",           _fmt_num(best_summary.get("max_oos_drawdown_pct"))),
            ("Win-cycle ratio",        _fmt_pct(best_summary.get("win_cycle_ratio"))),
            ("Stability score",        _fmt_num(best_summary.get("stability_score"))),
        ]
    return rows


def _fmt_num(v: Any) -> Any:
    if v is None:
        return ""
    try:
        return round(float(v), 4)
    except (TypeError, ValueError):
        return v


def _fmt_pct(v: Any) -> Any:
    if v is None:
        return ""
    try:
        return f"{float(v) * 100:.1f} %"
    except (TypeError, ValueError):
        return v


def exported_workbook_path(run_id: str) -> Path:
    """Return the project-level export path for a run workbook."""
    safe = "".join(ch if ch.isalnum() or ch in ("_", "-") else "_" for ch in run_id)
    return EXCEL_EXPORTS_DIR / f"{safe}_results.xlsx"


def copy_workbook_to_exports(run_id: str, source_path: Path) -> Path:
    """Copy the generated workbook to the project-level exports directory."""
    source = Path(source_path)
    if not source.is_file():
        raise FileNotFoundError(f"workbook not found: {source}")
    target = exported_workbook_path(run_id)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)
    return target


def _passes_df(scored_passes: list[Mapping[str, Any]]) -> pd.DataFrame:
    """Top_OHLC_Passes sheet: 1 row per pass, params splayed as columns."""
    if not scored_passes:
        return pd.DataFrame()
    rows = []
    for i, p in enumerate(scored_passes[:_TOP_PASSES_EXCEL_CAP], start=1):
        m = p.get("metrics") or {}
        params = p.get("params") or {}
        row = {
            "rank_ohlc":        i,
            "final_score_ohlc": p.get("final_score"),
            "net_profit":       m.get("net_profit"),
            "profit_factor":    m.get("profit_factor"),
            "drawdown_pct":     m.get("drawdown_pct"),
            "trades":           m.get("trades"),
            "sharpe":           m.get("sharpe"),
            "recovery_factor":  m.get("recovery_factor"),
            "passed_filters":   p.get("passed_filters"),
        }
        row.update({f"p_{k}": v for k, v in params.items()})
        rows.append(row)
    return pd.DataFrame(rows)


def _tick_df(tick_results: list[Mapping[str, Any]]) -> pd.DataFrame:
    """Tick_Validation sheet: 1 row per tick-validated candidate."""
    if not tick_results:
        return pd.DataFrame()
    rows = []
    for c in tick_results:
        m = c.get("tick_metrics") or {}
        params = c.get("params") or {}
        row = {
            "candidate_id":         c.get("candidate_id"),
            "rank_ohlc":            c.get("rank_ohlc"),
            "final_score_ohlc":     c.get("final_score_ohlc"),
            "final_score_tick":     c.get("final_score_tick"),
            "tick_net_profit":      m.get("net_profit"),
            "tick_profit_factor":   m.get("profit_factor"),
            "tick_drawdown_pct":    m.get("drawdown_pct"),
            "tick_trades":          m.get("trades"),
            "tick_sharpe":          m.get("sharpe"),
            "passed_filters":       c.get("passed_filters"),
            "error":                c.get("error", ""),
        }
        row.update({f"p_{k}": v for k, v in params.items()})
        rows.append(row)
    return pd.DataFrame(rows)


def _wfa_cycles_df(wfa_results: list[Mapping[str, Any]]) -> pd.DataFrame:
    """WFA_Cycles sheet: 1 row per (candidate, cycle)."""
    if not wfa_results:
        return pd.DataFrame()
    rows = []
    for c in wfa_results:
        cid = c.get("candidate_id")
        for cyc in (c.get("cycles") or []):
            rows.append({
                "candidate_id":      cid,
                "cycle":             cyc.get("cycle"),
                "train_start":       cyc.get("train_start"),
                "train_end":         cyc.get("train_end"),
                "test_start":        cyc.get("test_start"),
                "test_end":          cyc.get("test_end"),
                "oos_net_profit":    cyc.get("oos_net_profit"),
                "oos_profit_factor": cyc.get("oos_profit_factor"),
                "oos_drawdown_pct":  cyc.get("oos_drawdown_pct"),
                "oos_trades":        cyc.get("oos_trades"),
                "is_net_profit":     cyc.get("is_net_profit"),
                "is_oos_ratio":      cyc.get("is_oos_ratio"),
                "passed_cycle":      cyc.get("passed_cycle"),
                "error":             cyc.get("error", ""),
            })
    return pd.DataFrame(rows)


def _wfa_verdict_df(wfa_results: list[Mapping[str, Any]]) -> pd.DataFrame:
    """WFA_Verdict sheet: 1 row per candidate with aggregated stats + params."""
    if not wfa_results:
        return pd.DataFrame()
    rows = []
    for c in wfa_results:
        s = c.get("summary") or {}
        params = c.get("params") or {}
        row = {
            "candidate_id":         c.get("candidate_id"),
            "final_score_tick":     c.get("final_score_tick"),
            "total_cycles":         s.get("total_cycles"),
            "profitable_cycles":    s.get("profitable_cycles"),
            "win_cycle_ratio":      s.get("win_cycle_ratio"),
            "total_oos_profit":     s.get("total_oos_profit"),
            "average_oos_profit":   s.get("average_oos_profit"),
            "worst_cycle_profit":   s.get("worst_cycle_profit"),
            "max_oos_drawdown_pct": s.get("max_oos_drawdown_pct"),
            "stability_score":      s.get("stability_score"),
            "overfit_penalty":      s.get("overfit_penalty"),
            "final_wfa_score":      s.get("final_wfa_score"),
            "passed_wfa":           s.get("passed_wfa"),
        }
        row.update({f"p_{k}": v for k, v in params.items()})
        rows.append(row)
    return pd.DataFrame(rows)


# --- Workbook writer -------------------------------------------------------


def _verdict(best: Mapping[str, Any] | None) -> str:
    if not best:
        return "INCONCLUSIVE"
    summary = best.get("summary") or {}
    if summary.get("passed_wfa") == 1:
        return "PASS"
    return "FAIL"


def _fill(rgb: str) -> PatternFill:
    return PatternFill("solid", fgColor=rgb)


def _border(rgb: str = _BORDER) -> Border:
    side = Side(style="thin", color=rgb)
    return Border(left=side, right=side, top=side, bottom=side)


def _metric_value(best_summary: Mapping[str, Any], key: str) -> Any:
    value = best_summary.get(key)
    if value is None:
        return "—"
    if key.endswith("ratio"):
        return _fmt_pct(value)
    return _fmt_num(value)


def _write_summary_sheet(wb: Workbook, data: Mapping[str, Any]) -> None:
    ws = wb.create_sheet("Summary", 0)
    ws.sheet_view.showGridLines = False
    ws.freeze_panes = "A12"
    ws.sheet_properties.tabColor = _BLUE

    cfg = data["config"]
    counts = data.get("counts", {})
    best = data.get("best_wfa") or {}
    best_summary = best.get("summary") or {}
    reasons = best.get("summary_reasons") or best.get("reasons") or []
    verdict = _verdict(best)
    verdict_fill = {"PASS": _GREEN, "FAIL": _RED}.get(verdict, _AMBER)
    verdict_soft = {"PASS": _GREEN_SOFT, "FAIL": _RED_SOFT}.get(verdict, _AMBER_SOFT)

    ws.merge_cells("A1:H1")
    ws["A1"] = "MT5 Autobacktests Report"
    ws["A1"].font = Font(color="FFFFFF", bold=True, size=18)
    ws["A1"].fill = _fill(_NAVY)
    ws["A1"].alignment = Alignment(horizontal="center")

    ws.merge_cells("A2:H2")
    ws["A2"] = (
        f"{cfg.get('ea', '')} · {cfg.get('symbol', '')} / {cfg.get('timeframe', '')} · "
        f"{cfg.get('start_date', '')} → {cfg.get('end_date', '')}"
    )
    ws["A2"].font = Font(color="FFFFFF", size=11)
    ws["A2"].fill = _fill(_NAVY)
    ws["A2"].alignment = Alignment(horizontal="center")

    ws.merge_cells("A4:B6")
    ws["A4"] = verdict
    ws["A4"].font = Font(color="FFFFFF", bold=True, size=20)
    ws["A4"].fill = _fill(verdict_fill)
    ws["A4"].alignment = Alignment(horizontal="center", vertical="center")
    ws["A4"].border = _border(verdict_fill)

    metrics = [
        ("OHLC passes", counts.get("ohlc_passes", 0)),
        ("Top kept", counts.get("top_ohlc_kept", 0)),
        ("Tick candidates", counts.get("tick_candidates", 0)),
        ("WFA candidates", counts.get("wfa_candidates", 0)),
        ("WFA cycles", counts.get("wfa_cycles_per_cand", 0)),
        ("WFA score", _fmt_num(best_summary.get("final_wfa_score"))),
    ]
    metric_cells = [("C4", "D4"), ("E4", "F4"), ("G4", "H4"), ("C6", "D6"), ("E6", "F6"), ("G6", "H6")]
    for (label, value), (left, right) in zip(metrics, metric_cells):
        ws.merge_cells(f"{left}:{right}")
        cell = ws[left]
        cell.value = f"{label}\n{value}"
        cell.fill = _fill(_BG)
        cell.font = Font(color=_NAVY, bold=True, size=11)
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = _border()

    details = [
        ("Run ID", cfg.get("run_id", "")),
        ("Best candidate", f"#{best.get('candidate_id')}" if best else "—"),
        ("Total OOS profit", _metric_value(best_summary, "total_oos_profit")),
        ("Avg OOS profit / cycle", _metric_value(best_summary, "average_oos_profit")),
        ("Worst cycle", _metric_value(best_summary, "worst_cycle_profit")),
        ("Max OOS DD %", _metric_value(best_summary, "max_oos_drawdown_pct")),
        ("Win-cycle ratio", _metric_value(best_summary, "win_cycle_ratio")),
        ("Stability score", _metric_value(best_summary, "stability_score")),
    ]
    start_row = 9
    ws.merge_cells(start_row=start_row, start_column=1, end_row=start_row, end_column=8)
    ws.cell(start_row, 1).value = "Executive Summary"
    ws.cell(start_row, 1).font = Font(color="FFFFFF", bold=True)
    ws.cell(start_row, 1).fill = _fill(_BLUE_DARK)

    for i, (label, value) in enumerate(details, start=start_row + 1):
        ws.cell(i, 1).value = label
        ws.cell(i, 1).font = Font(bold=True, color=_SLATE)
        ws.cell(i, 2).value = value
        ws.merge_cells(start_row=i, start_column=2, end_row=i, end_column=8)
        for col in range(1, 9):
            c = ws.cell(i, col)
            c.fill = _fill("FFFFFF" if i % 2 == 0 else _BG)
            c.border = _border()
            c.alignment = Alignment(vertical="center", wrap_text=True)

    reason_row = start_row + len(details) + 3
    ws.merge_cells(start_row=reason_row, start_column=1, end_row=reason_row, end_column=8)
    ws.cell(reason_row, 1).value = "WFA Verdict Reasons"
    ws.cell(reason_row, 1).font = Font(color="FFFFFF", bold=True)
    ws.cell(reason_row, 1).fill = _fill(verdict_fill)
    reason_values = reasons or ["No rejection reason recorded."]
    for i, reason in enumerate(reason_values, start=reason_row + 1):
        ws.merge_cells(start_row=i, start_column=1, end_row=i, end_column=8)
        cell = ws.cell(i, 1)
        cell.value = f"• {reason}"
        cell.fill = _fill(verdict_soft)
        cell.border = _border()
        cell.alignment = Alignment(wrap_text=True)

    ws.column_dimensions["A"].width = 24
    for col in range(2, 9):
        ws.column_dimensions[get_column_letter(col)].width = 16
    for row in range(1, ws.max_row + 1):
        ws.row_dimensions[row].height = 24
    ws.row_dimensions[1].height = 30
    ws.row_dimensions[4].height = 42
    ws.row_dimensions[6].height = 42


def _number_format_for_header(header: str) -> str | None:
    h = header.lower()
    if "profit" in h:
        return '#,##0.00;[Red]-#,##0.00'
    if "score" in h or "factor" in h or "ratio" in h:
        return "0.000"
    if "pct" in h or "drawdown" in h:
        return "0.00"
    if "trades" in h or "cycle" in h or "rank" in h or "candidate" in h:
        return "0"
    return None


def _style_table_sheet(ws, *, tab_color: str) -> None:
    """Apply professional table styling to a DataFrame sheet."""
    if ws.max_row < 1:
        return
    ws.sheet_view.showGridLines = False
    ws.sheet_properties.tabColor = tab_color
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions

    header_fill = _fill(_NAVY)
    alt_fill = _fill(_BG)
    headers = [str(c.value or "") for c in ws[1]]
    for cell in ws[1]:
        cell.font = Font(color="FFFFFF", bold=True)
        cell.fill = header_fill
        cell.border = _border(_NAVY)
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

    for row_idx in range(2, ws.max_row + 1):
        is_alt = row_idx % 2 == 0
        for col_idx in range(1, ws.max_column + 1):
            cell = ws.cell(row_idx, col_idx)
            cell.fill = alt_fill if is_alt else _fill("FFFFFF")
            cell.border = _border()
            cell.alignment = Alignment(vertical="center", wrap_text=True)
            fmt = _number_format_for_header(headers[col_idx - 1])
            if fmt:
                cell.number_format = fmt

    if ws.max_row >= 2 and ws.max_column >= 1:
        table_ref = f"A1:{get_column_letter(ws.max_column)}{ws.max_row}"
        table = Table(displayName=f"T_{ws.title.replace('_', '')[:20]}", ref=table_ref)
        table.tableStyleInfo = TableStyleInfo(
            name="TableStyleMedium2",
            showFirstColumn=False,
            showLastColumn=False,
            showRowStripes=True,
            showColumnStripes=False,
        )
        ws.add_table(table)

    for col_idx in range(1, ws.max_column + 1):
        letter = get_column_letter(col_idx)
        max_len = 12
        for row in range(1, min(ws.max_row, 100) + 1):
            value = ws.cell(row=row, column=col_idx).value
            if value is not None:
                max_len = max(max_len, len(str(value)))
        ws.column_dimensions[letter].width = min(max_len + 2, 42)

    profit_cols = [
        idx for idx, header in enumerate(headers, start=1)
        if "profit" in header.lower()
    ]
    passed_cols = [
        idx for idx, header in enumerate(headers, start=1)
        if header.lower().startswith("passed_")
    ]
    for idx in profit_cols:
        col = get_column_letter(idx)
        ws.conditional_formatting.add(
            f"{col}2:{col}{ws.max_row}",
            CellIsRule(operator="lessThan", formula=["0"], fill=_fill(_RED_SOFT), font=Font(color=_RED)),
        )
        ws.conditional_formatting.add(
            f"{col}2:{col}{ws.max_row}",
            CellIsRule(operator="greaterThan", formula=["0"], fill=_fill(_GREEN_SOFT), font=Font(color=_GREEN)),
        )
    for idx in passed_cols:
        col = get_column_letter(idx)
        ws.conditional_formatting.add(
            f"{col}2:{col}{ws.max_row}",
            CellIsRule(operator="equal", formula=["1"], fill=_fill(_GREEN_SOFT), font=Font(color=_GREEN)),
        )
        ws.conditional_formatting.add(
            f"{col}2:{col}{ws.max_row}",
            CellIsRule(operator="equal", formula=["0"], fill=_fill(_RED_SOFT), font=Font(color=_RED)),
        )


def _ranking_df(rankings: list[Mapping[str, Any]]) -> pd.DataFrame:
    if not rankings:
        return pd.DataFrame()
    rows = []
    for c in rankings:
        s = c.get("summary") or {}
        rows.append({
            "research_rank": c.get("research_rank"),
            "candidate_id": c.get("candidate_id"),
            "status": c.get("status"),
            "composite_score": c.get("composite_score"),
            "final_score_ohlc": c.get("final_score_ohlc"),
            "final_score_tick": c.get("final_score_tick"),
            "final_wfa_score": s.get("final_wfa_score"),
            "passed_wfa": s.get("passed_wfa"),
            "win_cycle_ratio": s.get("win_cycle_ratio"),
            "total_oos_profit": s.get("total_oos_profit"),
            "overfit_penalty": s.get("overfit_penalty"),
            "wfa_mode": c.get("wfa_mode"),
        })
    return pd.DataFrame(rows)


def _wfa_timeline_df(wfa_results: list[Mapping[str, Any]]) -> pd.DataFrame:
    if not wfa_results:
        return pd.DataFrame()
    rows = []
    for c in wfa_results:
        cid = c.get("candidate_id")
        for cyc in (c.get("cycles") or []):
            rows.append({
                "candidate_id": cid,
                "cycle": cyc.get("cycle"),
                "train_start": cyc.get("train_start"),
                "train_end": cyc.get("train_end"),
                "test_start": cyc.get("test_start"),
                "test_end": cyc.get("test_end"),
                "oos_net_profit": cyc.get("oos_net_profit"),
                "oos_profit_factor": cyc.get("oos_profit_factor"),
                "oos_drawdown_pct": cyc.get("oos_drawdown_pct"),
                "passed_cycle": cyc.get("passed_cycle"),
            })
    return pd.DataFrame(rows)


def _notice_rows() -> list[tuple[str, str]]:
    return [
        ("OHLC", "Screening rapide — sélection initiale des passes."),
        ("Tick réel", "Validation plus réaliste des candidats retenus."),
        ("WFA strict", "Paramètres tick testés tels quels sur chaque fenêtre OOS."),
        ("OOS", "Zone test = critère principal de robustesse."),
        ("Ranking", "Composite score avec pénalités si WFA non validé ou fallback OHLC."),
    ]


def _write_notice_sheet(wb: Workbook) -> None:
    ws = wb.create_sheet("Notice")
    ws["A1"] = "Section"
    ws["B1"] = "Description"
    for i, (a, b) in enumerate(_notice_rows(), start=2):
        ws.cell(i, 1, a)
        ws.cell(i, 2, b)
    ws.column_dimensions["A"].width = 18
    ws.column_dimensions["B"].width = 72


def build_workbook(data: Mapping[str, Any], output_path: Path) -> Path:
    """Write the 5-sheet workbook. `data` shape:

        {
          "config":        {run_id, ea, symbol, timeframe, start_date, end_date, ...},
          "counts":        {ohlc_passes, top_ohlc_kept, tick_candidates,
                            wfa_candidates, wfa_cycles_per_cand},
          "top_passes":    list[scored_pass]   # top 10% (audit)
          "tick_results":  list[tick_validated_candidate]
          "wfa_results":   list[wfa_candidate]
          "best_wfa":      one of wfa_results (the highest final_wfa_score)
        }
    """
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    passes  = _passes_df(data.get("top_passes") or [])
    tick    = _tick_df(data.get("tick_results") or [])
    cycles  = _wfa_cycles_df(data.get("wfa_results") or [])
    verdict = _wfa_verdict_df(data.get("wfa_results") or [])
    ranking = _ranking_df(data.get("candidate_rankings") or [])
    timeline = _wfa_timeline_df(data.get("wfa_results") or [])

    with pd.ExcelWriter(output_path, engine="openpyxl") as writer:
        if not ranking.empty:
            ranking.to_excel(writer, sheet_name="Candidate_Ranking", index=False)
        if not timeline.empty:
            timeline.to_excel(writer, sheet_name="WFA_Timeline", index=False)
        if not passes.empty:
            passes.to_excel(writer, sheet_name="Top_OHLC_Passes", index=False)
        if not tick.empty:
            tick.to_excel(writer, sheet_name="Tick_Validation", index=False)
        if not cycles.empty:
            cycles.to_excel(writer, sheet_name="WFA_Cycles", index=False)
        if not verdict.empty:
            verdict.to_excel(writer, sheet_name="WFA_Verdict", index=False)
        wb = writer.book
        default = wb["Sheet"] if "Sheet" in wb.sheetnames else None
        if default and default.max_row == 1 and default.max_column == 1 and default["A1"].value is None:
            wb.remove(default)
        _write_summary_sheet(wb, data)
        _write_notice_sheet(wb)
        colors = {
            "Candidate_Ranking": _GREEN,
            "WFA_Timeline": _AMBER,
            "Top_OHLC_Passes": _BLUE,
            "Tick_Validation": "7C3AED",
            "WFA_Cycles": _AMBER,
            "WFA_Verdict": _GREEN,
        }
        for name, color in colors.items():
            if name in wb.sheetnames:
                _style_table_sheet(wb[name], tab_color=color)

    return output_path


def pick_best_wfa(wfa_results: list[Mapping[str, Any]]) -> dict | None:
    """Return the best candidate using composite OHLC + tick + WFA score."""
    from autobacktests.pipeline.selection import pick_best_overall
    from utils.config_loader import load_scoring_config
    from utils.exceptions import ConfigError
    try:
        scoring_cfg = load_scoring_config()
    except ConfigError:
        scoring_cfg = {}
    return pick_best_overall(wfa_results, scoring_cfg)
