"""Build a bilingual structured test report from a finished run folder."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from autobacktests.pipeline.selection import pick_best_overall, pick_best_robust
from utils.config_loader import load_scoring_config, load_wfa_config
from utils.exceptions import ConfigError
from wfa.wfa_aggregator import _DEFAULT_ACCEPTANCE

REPORT_FILENAME = "report.json"

_REASON_TRANSLATIONS_FR: list[tuple[str, str]] = [
    ("win_cycle_ratio", "Moins de la moitié des fenêtres WFA sont profitables"),
    ("total_oos_profit <= 0", "Le profit hors-échantillon total est négatif ou nul"),
    ("max_oos_drawdown_pct", "Le drawdown OOS maximum dépasse le seuil autorisé"),
    ("avg_is_oos_ratio", "Risque d’overfitting : le ratio IS/OOS moyen est trop élevé"),
    ("total_oos_trades", "Nombre de trades OOS insuffisant"),
]


def _verdict(best: Mapping[str, Any] | None) -> str:
    if not best:
        return "INCONCLUSIVE"
    summary = best.get("summary") or {}
    if summary.get("passed_wfa") == 1:
        return "PASS"
    return "FAIL"


def _fmt_num(v: Any) -> str:
    if v is None:
        return "—"
    try:
        return f"{float(v):,.4g}"
    except (TypeError, ValueError):
        return str(v)


def _translate_reason(reason: str) -> str:
    for key, msg in _REASON_TRANSLATIONS_FR:
        if key in reason:
            return f"{msg} ({reason})"
    return reason


def _decision(verdict: str) -> tuple[str, str]:
    mapping = {
        "PASS": ("Candidat démo", "Demo candidate"),
        "FAIL": ("À rejeter", "Reject for now"),
        "INCONCLUSIVE": ("À retester", "Retest required"),
    }
    return mapping.get(verdict, ("À retester", "Retest required"))


def _recommended_action(verdict: str) -> tuple[str, str]:
    if verdict == "PASS":
        return (
            "Passer en forward test sur compte démo avec risque limité, puis réévaluer après une fenêtre OOS complète.",
            "Move to demo forward testing with limited risk, then re-evaluate after a full OOS window.",
        )
    if verdict == "FAIL":
        return (
            "Ne pas déployer en live. Revoir les paramètres, l’instrument ou la période, puis relancer un test.",
            "Do not deploy live. Revise parameters, instrument, or date range, then rerun the test.",
        )
    return (
        "Compléter ou relancer le pipeline jusqu’à obtenir des résultats WFA exploitables.",
        "Complete or rerun the pipeline until WFA results are available.",
    )


def _last_cycle_params(best: Mapping[str, Any] | None) -> dict[str, Any]:
    if not best:
        return {}
    cycles = list(best.get("cycles") or [])
    if not cycles:
        return dict(best.get("params") or {})
    last = max(cycles, key=lambda c: int(c.get("cycle") or 0))
    params = last.get("params")
    if isinstance(params, Mapping) and params:
        return dict(params)
    return dict(best.get("params") or {})


def _build_copy_params(best: Mapping[str, Any] | None, verdict: str) -> dict[str, Any]:
    recommended = _last_cycle_params(best)
    base = dict((best or {}).get("params") or {})
    return {
        "audit_only": verdict == "FAIL",
        "recommended_label_fr": "Dernier cycle WFA (recommandé pour forward test)",
        "recommended_label_en": "Last WFA cycle (recommended for forward test)",
        "base_label_fr": "Paramètres candidat de base (audit)",
        "base_label_en": "Base candidate parameters (audit)",
        "recommended": recommended,
        "candidate_base": base,
        "recommended_set_text": "\n".join(f"{k}={v}" for k, v in sorted(recommended.items())),
        "base_set_text": "\n".join(f"{k}={v}" for k, v in sorted(base.items())),
    }


def _fmt_pct_ratio(v: Any) -> str:
    if v is None:
        return "—"
    try:
        return f"{float(v) * 100:.1f} %"
    except (TypeError, ValueError):
        return str(v)


def gather_run_report_data(folder: Path) -> dict[str, Any]:
    """Load lightweight artefacts needed for the test report."""
    folder = Path(folder)
    config = json.loads((folder / "config.json").read_text(encoding="utf-8"))

    selection_summary: dict[str, Any] = {}
    sel_path = folder / "ohlc" / "selection_summary.json"
    if sel_path.is_file():
        selection_summary = json.loads(sel_path.read_text(encoding="utf-8"))

    status: dict[str, Any] = {}
    st_path = folder / "status.json"
    if st_path.is_file():
        status = json.loads(st_path.read_text(encoding="utf-8"))

    wfa_dicts: list[dict[str, Any]] = []
    wfa_path = folder / "wfa_results.json"
    if wfa_path.is_file():
        payload = json.loads(wfa_path.read_text(encoding="utf-8"))
        if isinstance(payload, dict) and "candidates" in payload:
            raw = payload.get("candidates")
            wfa_dicts = list(raw) if isinstance(raw, list) else []
        elif isinstance(payload, list):
            wfa_dicts = payload
        elif isinstance(payload, dict):
            wfa_dicts = list(payload.values())

    try:
        scoring_cfg = load_scoring_config()
    except ConfigError:
        scoring_cfg = {}

    best = pick_best_overall(wfa_dicts, scoring_cfg) if wfa_dicts else None
    best_robust = pick_best_robust(wfa_dicts, scoring_cfg) if wfa_dicts else None
    verdict_source = best_robust or best

    try:
        wfa_cfg = load_wfa_config()
    except Exception:  # noqa: BLE001
        wfa_cfg = {}

    tick_count = sum(
        1 for p in (folder / "tick").glob("candidate_*") if p.is_dir()
    ) if (folder / "tick").is_dir() else 0

    warnings = list(status.get("warnings") or [])
    outcome = status.get("outcome") or "completed"
    degraded = bool(status.get("degraded")) or outcome != "completed"

    return {
        "config": config,
        "selection_summary": selection_summary,
        "status": status,
        "wfa_results": wfa_dicts,
        "best_wfa": best,
        "best_robust_wfa": best_robust,
        "wfa_config": wfa_cfg,
        "tick_candidates": tick_count or selection_summary.get("selected_count", 0),
        "warnings": warnings,
        "outcome": outcome,
        "degraded": degraded,
        "error": status.get("error"),
    }


def _acceptance_criteria_lines(wfa_cfg: Mapping[str, Any]) -> tuple[list[str], list[str]]:
    accept = dict((wfa_cfg or {}).get("acceptance") or {})
    min_ratio = float(
        accept.get("min_profitable_cycles_ratio",
                    _DEFAULT_ACCEPTANCE["min_profitable_cycles_ratio"])
    )
    max_dd = float(
        accept.get("max_oos_drawdown_pct", _DEFAULT_ACCEPTANCE["max_oos_drawdown_pct"])
    )
    max_ratio = accept.get("is_oos_ratio_max", _DEFAULT_ACCEPTANCE["is_oos_ratio_max"])
    min_trades = accept.get("min_total_oos_trades")

    fr_lines = [
        f"• Ratio de cycles OOS profitables ≥ {min_ratio:.0%}",
        "• Profit OOS total > 0",
        f"• Drawdown OOS max ≤ {max_dd:.1f} %",
    ]
    en_lines = [
        f"• Profitable OOS cycle ratio ≥ {min_ratio:.0%}",
        "• Total OOS profit > 0",
        f"• Max OOS drawdown ≤ {max_dd:.1f} %",
    ]
    if max_ratio is not None:
        fr_lines.append(f"• Ratio IS/OOS moyen ≤ {float(max_ratio):.2f}")
        en_lines.append(f"• Average IS/OOS ratio ≤ {float(max_ratio):.2f}")
    if min_trades is not None:
        fr_lines.append(f"• Trades OOS totaux ≥ {int(min_trades)}")
        en_lines.append(f"• Total OOS trades ≥ {int(min_trades)}")
    return fr_lines, en_lines


def _conclusions(verdict: str, best: Mapping[str, Any] | None, reasons: list[str]) -> tuple[str, str]:
    reasons_hint = ""
    if reasons:
        reasons_hint = " Principales causes : " + "; ".join(reasons[:3]) + "."

    if verdict == "PASS":
        return (
            "Le test valide la robustesse out-of-sample du meilleur candidat selon les "
            "critères WFA configurés. Prochaine étape recommandée : compte démo ou micro-lot "
            "live avec plafonds de risque stricts, puis réévaluation après une fenêtre OOS complète.",
            "The test validates out-of-sample robustness for the best candidate against the "
            "configured WFA acceptance rules. Recommended next step: demo account or micro live "
            "allocation with strict risk caps, then re-evaluate after a full OOS window.",
        )
    if verdict == "FAIL":
        return (
            "Le test ne valide pas la stratégie sur la période et les critères WFA actuels."
            + reasons_hint
            + " Recommandation : revoir les paramètres, l’instrument ou la fenêtre temporelle "
            "avant tout déploiement.",
            "The test does not validate the strategy for the current period and WFA rules."
            + reasons_hint
            + " Recommendation: revisit parameters, instrument, or date range before deployment.",
        )
    return (
        "Données WFA insuffisantes ou run incomplet — aucune conclusion définitive. "
        "Relancer le pipeline jusqu’à la phase WFA ou vérifier les artefacts du dossier.",
        "Insufficient WFA data or incomplete run — no definitive conclusion. "
        "Re-run the pipeline through the WFA phase or check run artefacts.",
    )


def build_test_report(folder: Path, *, data: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Return a JSON-serialisable bilingual test report."""
    if data is None:
        data = gather_run_report_data(folder)

    cfg = data["config"]
    sel = data.get("selection_summary") or {}
    best = data.get("best_wfa")
    best_robust = data.get("best_robust_wfa")
    verdict_source = best_robust or best
    wfa_cfg = data.get("wfa_config") or {}
    wfa_dicts = data.get("wfa_results") or []
    best_summary = (verdict_source or {}).get("summary") or {}
    reasons = list((verdict_source or {}).get("summary_reasons") or [])
    verdict = _verdict(verdict_source)
    decision_fr, decision_en = _decision(verdict)
    action_fr, action_en = _recommended_action(verdict)
    reasons_translated_fr = [_translate_reason(r) for r in reasons]
    copy_params = _build_copy_params(verdict_source, verdict)

    train_days = cfg.get("wfa_train_days") or (wfa_cfg.get("window") or {}).get("in_sample_days", 30)
    test_days = cfg.get("wfa_test_days") or (wfa_cfg.get("window") or {}).get("out_of_sample_days", 30)
    top_pct = cfg.get("top_pct", 1.0)
    wfa_pct = cfg.get("wfa_pct", 30.0)

    crit_fr, crit_en = _acceptance_criteria_lines(wfa_cfg)
    conclusion_fr, conclusion_en = _conclusions(verdict, best, reasons)

    warnings = list(data.get("warnings") or [])
    outcome = str(data.get("outcome") or "completed")
    degraded = bool(data.get("degraded")) or outcome != "completed"
    if degraded and warnings:
        warn_block_fr = "Run terminé en mode dégradé — avertissements :\n" + "\n".join(
            f"• {w}" for w in warnings
        )
        warn_block_en = "Run finished in degraded mode — warnings:\n" + "\n".join(
            f"• {w}" for w in warnings
        )
        conclusion_fr = warn_block_fr + "\n\n" + conclusion_fr
        conclusion_en = warn_block_en + "\n\n" + conclusion_en

    objective_fr = (
        f"Évaluer la robustesse out-of-sample de l’EA **{cfg.get('ea', '')}** sur "
        f"**{cfg.get('symbol', '')} / {cfg.get('timeframe', '')}** "
        f"({cfg.get('start_date', '')} → {cfg.get('end_date', '')}), "
        "via optimisation OHLC, validation tick et walk-forward analysis (WFA)."
    )
    objective_en = (
        f"Assess out-of-sample robustness of EA **{cfg.get('ea', '')}** on "
        f"**{cfg.get('symbol', '')} / {cfg.get('timeframe', '')}** "
        f"({cfg.get('start_date', '')} → {cfg.get('end_date', '')}), "
        "using OHLC optimization, tick validation, and walk-forward analysis (WFA)."
    )

    protocol_fr = (
        f"1. Optimisation OHLC sur la période complète.\n"
        f"2. Sélection du top {top_pct:g} % (max {cfg.get('max_tick_candidates', 10)} candidats).\n"
        f"3. Re-test tick de chaque candidat retenu.\n"
        f"4. WFA strict fixed_params sur le top {wfa_pct:g} % tick "
        f"(fenêtres {train_days}j train / {test_days}j test OOS)."
    )
    protocol_en = (
        f"1. Full-period OHLC optimization.\n"
        f"2. Select top {top_pct:g} % (max {cfg.get('max_tick_candidates', 10)} candidates).\n"
        f"3. Tick re-test for each kept candidate.\n"
        f"4. WFA strict fixed_params on top {wfa_pct:g} % tick "
        f"(windows {train_days}d train / {test_days}d OOS test)."
    )

    results_fr = (
        f"• Passes OHLC analysés : {sel.get('total_passes', sel.get('passed_filters', '—'))}\n"
        f"• Passes après filtres : {sel.get('passed_filters', '—')}\n"
        f"• Candidats tick exécutés : {data.get('tick_candidates', 0)}\n"
        f"• Candidats WFA : {len(wfa_dicts)}\n"
        f"• Meilleur candidat : #{verdict_source.get('candidate_id') if verdict_source else '—'}\n"
        f"• Score WFA : {_fmt_num(best_summary.get('final_wfa_score'))}\n"
        f"• Profit OOS total : {_fmt_num(best_summary.get('total_oos_profit'))}\n"
        f"• Ratio cycles gagnants : {_fmt_pct_ratio(best_summary.get('win_cycle_ratio'))}\n"
        f"• DD OOS max : {_fmt_num(best_summary.get('max_oos_drawdown_pct'))} %"
    )
    results_en = (
        f"• OHLC passes scanned: {sel.get('total_passes', sel.get('passed_filters', '—'))}\n"
        f"• Passes after filters: {sel.get('passed_filters', '—')}\n"
        f"• Tick candidates run: {data.get('tick_candidates', 0)}\n"
        f"• WFA candidates: {len(wfa_dicts)}\n"
        f"• Best candidate: #{verdict_source.get('candidate_id') if verdict_source else '—'}\n"
        f"• WFA score: {_fmt_num(best_summary.get('final_wfa_score'))}\n"
        f"• Total OOS profit: {_fmt_num(best_summary.get('total_oos_profit'))}\n"
        f"• Win-cycle ratio: {_fmt_pct_ratio(best_summary.get('win_cycle_ratio'))}\n"
        f"• Max OOS DD: {_fmt_num(best_summary.get('max_oos_drawdown_pct'))} %"
    )
    if reasons_translated_fr:
        results_fr += "\n\n**Pourquoi (FR) :**\n" + "\n".join(f"• {r}" for r in reasons_translated_fr)
        results_en += "\n\n**WFA reasons (technical):**\n" + "\n".join(f"• {r}" for r in reasons)

    params_fr = copy_params["recommended_set_text"] or "—"
    params_en = copy_params["base_set_text"] or "—"
    params_body_fr = (
        ("⚠ Paramètres fournis pour audit uniquement — verdict FAIL.\n\n" if copy_params["audit_only"] else "")
        + f"**{copy_params['recommended_label_fr']}**\n{params_fr}\n\n"
        + f"**{copy_params['base_label_fr']}**\n{params_en}"
    )
    params_body_en = (
        ("⚠ Parameters for audit only — FAIL verdict.\n\n" if copy_params["audit_only"] else "")
        + f"**{copy_params['recommended_label_en']}**\n{params_fr}\n\n"
        + f"**{copy_params['base_label_en']}**\n{params_en}"
    )

    sections = [
        {
            "id": "objective",
            "title_fr": "Objectif du test",
            "title_en": "Test objective",
            "body_fr": objective_fr,
            "body_en": objective_en,
        },
        {
            "id": "protocol",
            "title_fr": "Protocole",
            "title_en": "Test protocol",
            "body_fr": protocol_fr,
            "body_en": protocol_en,
        },
        {
            "id": "criteria",
            "title_fr": "Critères d’acceptation",
            "title_en": "Acceptance criteria",
            "body_fr": "\n".join(crit_fr),
            "body_en": "\n".join(crit_en),
        },
        {
            "id": "results",
            "title_fr": "Résultats",
            "title_en": "Results",
            "body_fr": results_fr,
            "body_en": results_en,
        },
        {
            "id": "copy_params",
            "title_fr": "Paramètres EA à recopier",
            "title_en": "EA parameters to copy",
            "body_fr": params_body_fr,
            "body_en": params_body_en,
        },
    ]

    return {
        "run_id": cfg.get("run_id", folder.name),
        "status": "ready",
        "verdict": verdict,
        "decision_fr": decision_fr,
        "decision_en": decision_en,
        "action_recommended_fr": action_fr,
        "action_recommended_en": action_en,
        "best_candidate_id": (verdict_source or {}).get("candidate_id"),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "sections": sections,
        "conclusion_fr": conclusion_fr,
        "conclusion_en": conclusion_en,
        "reasons": reasons,
        "reasons_translated_fr": reasons_translated_fr,
        "copy_params": copy_params,
        "warnings": warnings,
        "outcome": outcome,
        "degraded": degraded,
        "error": data.get("error"),
    }


def persist_test_report(folder: Path, report: Mapping[str, Any] | None = None) -> Path:
    """Write report.json into the run folder."""
    folder = Path(folder)
    if report is None:
        report = build_test_report(folder)
    path = folder / REPORT_FILENAME
    path.write_text(
        json.dumps(report, indent=2, default=str, ensure_ascii=False),
        encoding="utf-8",
    )
    return path


def load_cached_report(folder: Path) -> dict[str, Any] | None:
    path = Path(folder) / REPORT_FILENAME
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))
