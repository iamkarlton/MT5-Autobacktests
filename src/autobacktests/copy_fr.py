"""French pedagogical copy: glossary, humanized reasons, WFA criteria explanations."""

from __future__ import annotations

import re
from typing import Any, Mapping

from wfa.wfa_aggregator import _DEFAULT_ACCEPTANCE, pass_wfa_validation

GLOSSARY: dict[str, str] = {
    "ohlc": "Tri rapide sur barres 1 minute — permet de tester beaucoup de combinaisons de paramètres.",
    "tick": "Simulation fine (chaque transaction) pour vérifier qu’un candidat tient en conditions réalistes.",
    "wfa": "Validation temporelle : la stratégie est testée sur des périodes « futures » qu’elle n’a pas vues à l’optimisation.",
    "oos": "Hors échantillon : période simulée comme si elle était dans le futur, non utilisée pour choisir les paramètres.",
    "pf": "Profit factor : total des gains divisé par total des pertes. Au-dessus de 1, la stratégie est globalement gagnante.",
    "drawdown": "Baisse maximale du capital depuis un pic — mesure le « creux » vécu pendant le test.",
    "robust": "Candidat retenu pour le verdict : doit valider tous les critères WFA (recommandé pour la décision).",
    "research": "Candidat au meilleur score de recherche — utile pour explorer, mais peut être moins stable.",
}

_PIPELINE_STAGES: dict[str, tuple[str, str]] = {
    "ohlc_total": ("Combinaisons testées (tri rapide)", GLOSSARY["ohlc"]),
    "ohlc_filtered": ("Passent les seuils qualité", "Profit factor, drawdown et nombre de trades minimum."),
    "ohlc_selected": ("Retenues pour validation tick", "Meilleurs scores après le tri rapide."),
    "tick_eligible": ("Validées en conditions réelles", GLOSSARY["tick"]),
    "wfa_passed": ("Robustes hors échantillon", GLOSSARY["wfa"]),
}

_WFA_CRITERIA_META: dict[str, tuple[str, str]] = {
    "win_cycle_ratio": (
        "Majorité de fenêtres test profitables",
        "Sur chaque période « future » simulée, la stratégie doit être rentable "
        "souvent — pas seulement sur une fenêtre chanceuse.",
    ),
    "total_oos_profit": (
        "Profit total hors échantillon positif",
        "En cumulant toutes les périodes test, la stratégie doit gagner de l’argent, pas en perdre.",
    ),
    "max_oos_drawdown_pct": (
        "Drawdown maximum acceptable",
        "La perte maximale depuis un pic ne doit pas dépasser le seuil — sinon le risque est trop élevé.",
    ),
    "avg_is_oos_ratio": (
        "Pas d’overfitting excessif",
        "Si les gains « in-sample » sont beaucoup plus élevés qu’hors échantillon, "
        "la stratégie risque de ne pas tenir en réel.",
    ),
    "total_oos_trades": (
        "Assez de trades pour conclure",
        "Un nombre minimum de transactions sur les périodes test évite de juger sur trop peu d’événements.",
    ),
}

_FILTER_REASON_PATTERNS: list[tuple[str, str]] = [
    (r"min_profit_factor:\s*([\d.]+)\s*<\s*([\d.]+)", "Le profit factor minimum ({1}) n’est pas atteint (valeur : {0}). La stratégie gagne trop peu par rapport aux pertes."),
    (r"max_drawdown_pct:\s*([\d.]+)\s*>\s*([\d.]+)", "Le drawdown ({0} %) dépasse le maximum autorisé ({1} %)."),
    (r"min_trades:\s*(\d+)\s*<\s*(\d+)", "Pas assez de trades ({0}) — minimum requis : {1}."),
    (r"min_net_profit:\s*([-\d.]+)\s*<\s*([\d.]+)", "Le profit net ({0}) est inférieur au seuil ({1})."),
    (r"min_winrate:", "Le taux de trades gagnants est trop faible."),
    (r"max_consecutive_losses:", "Trop de pertes consécutives."),
    (r"min_expected_payoff:", "Le gain moyen par trade est insuffisant."),
    (r"missing core metric:", "Données incomplètes dans le rapport — métrique manquante."),
    (r"win_cycle_ratio", "Moins de la moitié des fenêtres test sont profitables."),
    (r"total_oos_profit", "Le profit hors échantillon total est négatif ou nul."),
    (r"max_oos_drawdown_pct", "Le drawdown hors échantillon dépasse le seuil autorisé."),
    (r"avg_is_oos_ratio", "Risque d’overfitting : performance in-sample trop supérieure au test."),
    (r"total_oos_trades", "Nombre de trades hors échantillon insuffisant."),
]

_VERDICT_PLAIN: dict[str, str] = {
    "PASS": "Validé pour démo",
    "FAIL": "Non retenu",
    "INCONCLUSIVE": "Résultat incomplet",
}

_VERDICT_HEADLINE: dict[str, str] = {
    "PASS": "Cette stratégie passe la validation hors échantillon — candidat démo.",
    "FAIL": "Cette stratégie ne passe pas les critères de robustesse configurés.",
    "INCONCLUSIVE": "Le test n’est pas terminé ou les données WFA sont insuffisantes pour conclure.",
}


def verdict_plain_fr(verdict: str | None) -> str:
    return _VERDICT_PLAIN.get(str(verdict or "").upper(), "À évaluer")


def verdict_headline_fr(verdict: str | None) -> str:
    return _VERDICT_HEADLINE.get(str(verdict or "").upper(), _VERDICT_HEADLINE["INCONCLUSIVE"])


def pipeline_stage_help(stage_id: str) -> str:
    pair = _PIPELINE_STAGES.get(stage_id)
    return pair[1] if pair else ""


def pipeline_stage_label(stage_id: str) -> str:
    pair = _PIPELINE_STAGES.get(stage_id)
    return pair[0] if pair else stage_id


def humanize_filter_reason(reason: str) -> str:
    text = str(reason).strip()
    for pattern, template in _FILTER_REASON_PATTERNS:
        m = re.search(pattern, text)
        if m:
            groups = m.groups()
            try:
                return template.format(*groups)
            except (IndexError, ValueError):
                return template
    return text


def humanize_filter_reasons(reasons: list[str]) -> list[str]:
    return [humanize_filter_reason(r) for r in reasons]


def _fmt_pct_ratio(v: Any) -> str:
    if v is None:
        return "—"
    try:
        return f"{float(v) * 100:.1f} %"
    except (TypeError, ValueError):
        return str(v)


def _fmt_num(v: Any, *, suffix: str = "") -> str:
    if v is None:
        return "—"
    try:
        return f"{float(v):,.4g}{suffix}"
    except (TypeError, ValueError):
        return str(v)


def build_wfa_criteria_checklist(
    summary: Mapping[str, Any] | None,
    wfa_cfg: Mapping[str, Any] | None,
) -> list[dict[str, Any]]:
    """Evaluate WFA acceptance criteria with plain-French labels."""
    summary = summary or {}
    accept = dict((wfa_cfg or {}).get("acceptance") or {})
    min_ratio = float(
        accept.get("min_profitable_cycles_ratio", _DEFAULT_ACCEPTANCE["min_profitable_cycles_ratio"])
    )
    max_dd = float(accept.get("max_oos_drawdown_pct", _DEFAULT_ACCEPTANCE["max_oos_drawdown_pct"]))
    max_ratio = accept.get("is_oos_ratio_max", _DEFAULT_ACCEPTANCE["is_oos_ratio_max"])
    min_trades = accept.get("min_total_oos_trades")

    win_ratio = float(summary.get("win_cycle_ratio") or 0.0)
    total_profit = float(summary.get("total_oos_profit") or 0.0)
    max_oos_dd = abs(float(summary.get("max_oos_drawdown_pct") or 0.0))
    avg_ratio = summary.get("avg_is_oos_ratio")
    total_trades = int(summary.get("total_oos_trades") or 0)

    items: list[dict[str, Any]] = []

    label, expl = _WFA_CRITERIA_META["win_cycle_ratio"]
    items.append({
        "id": "win_cycle_ratio",
        "label_fr": label,
        "explanation_fr": expl,
        "ok": win_ratio >= min_ratio if summary else None,
        "value": _fmt_pct_ratio(win_ratio),
        "threshold": f"≥ {min_ratio:.0%}",
    })

    label, expl = _WFA_CRITERIA_META["total_oos_profit"]
    items.append({
        "id": "total_oos_profit",
        "label_fr": label,
        "explanation_fr": expl,
        "ok": total_profit > 0 if summary else None,
        "value": _fmt_num(total_profit),
        "threshold": "> 0",
    })

    label, expl = _WFA_CRITERIA_META["max_oos_drawdown_pct"]
    items.append({
        "id": "max_oos_drawdown_pct",
        "label_fr": label,
        "explanation_fr": expl,
        "ok": max_oos_dd <= max_dd if summary else None,
        "value": _fmt_num(max_oos_dd, suffix=" %"),
        "threshold": f"≤ {max_dd:.1f} %",
    })

    if max_ratio is not None:
        label, expl = _WFA_CRITERIA_META["avg_is_oos_ratio"]
        ok_ratio: bool | None = None
        if avg_ratio is not None and summary:
            ok_ratio = abs(float(avg_ratio)) <= float(max_ratio)
        items.append({
            "id": "avg_is_oos_ratio",
            "label_fr": label,
            "explanation_fr": expl,
            "ok": ok_ratio,
            "value": _fmt_num(avg_ratio) if avg_ratio is not None else "—",
            "threshold": f"≤ {float(max_ratio):.2f}",
        })

    if min_trades is not None:
        label, expl = _WFA_CRITERIA_META["total_oos_trades"]
        items.append({
            "id": "total_oos_trades",
            "label_fr": label,
            "explanation_fr": expl,
            "ok": total_trades >= int(min_trades) if summary else None,
            "value": str(total_trades),
            "threshold": f"≥ {int(min_trades)}",
        })

    return items


def build_pipeline_stages(
    selection_summary: Mapping[str, Any],
    tick_candidates: list[Mapping[str, Any]],
    wfa_dicts: list[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    ohlc_total = int(selection_summary.get("total_passes") or 0)
    ohlc_filtered = int(selection_summary.get("passed_filters") or 0)
    ohlc_selected = int(selection_summary.get("selected_count") or 0)
    tick_eligible = sum(1 for t in tick_candidates if t.get("eligible_for_wfa"))
    wfa_passed = sum(1 for w in wfa_dicts if (w.get("summary") or {}).get("passed_wfa") == 1)

    stages = [
        ("ohlc_total", ohlc_total, ohlc_total),
        ("ohlc_filtered", ohlc_total, ohlc_filtered),
        ("ohlc_selected", ohlc_filtered, ohlc_selected),
        ("tick_eligible", ohlc_selected, tick_eligible),
        ("wfa_passed", tick_eligible, wfa_passed),
    ]
    out: list[dict[str, Any]] = []
    for stage_id, count_in, count_out in stages:
        out.append({
            "id": stage_id,
            "label_fr": pipeline_stage_label(stage_id),
            "help_fr": pipeline_stage_help(stage_id),
            "count_in": count_in,
            "count_out": count_out,
        })
    return out


def build_guided_summary(
    *,
    verdict: str,
    action_fr: str,
    best_summary: Mapping[str, Any] | None,
    wfa_cfg: Mapping[str, Any] | None,
    selection_summary: Mapping[str, Any],
    tick_candidates: list[Mapping[str, Any]],
    wfa_dicts: list[Mapping[str, Any]],
    best_robust_id: Any,
    best_research_id: Any,
    reasons: list[str],
) -> dict[str, Any]:
    criteria = build_wfa_criteria_checklist(best_summary, wfa_cfg)
    passed_count = sum(1 for c in criteria if c.get("ok") is True)
    failed_count = sum(1 for c in criteria if c.get("ok") is False)
    evaluable = passed_count + failed_count

    pipeline_stages = build_pipeline_stages(selection_summary, tick_candidates, wfa_dicts)
    first_count = pipeline_stages[0]["count_out"] if pipeline_stages else 0
    last_count = pipeline_stages[-1]["count_out"] if pipeline_stages else 0

    funnel_sentence = (
        f"Sur {first_count} combinaison(s) testée(s), {last_count} candidat(s) final(aux) "
        f"valide(s) en validation temporelle."
        if first_count
        else "Pipeline en cours ou sans passes OHLC."
    )

    return {
        "headline_fr": verdict_headline_fr(verdict),
        "verdict_plain_fr": verdict_plain_fr(verdict),
        "next_step_fr": action_fr,
        "criteria_checklist": criteria,
        "criteria_passed": passed_count,
        "criteria_failed": failed_count,
        "criteria_total": evaluable,
        "pipeline_stages": pipeline_stages,
        "funnel_sentence_fr": funnel_sentence,
        "reasons_human_fr": humanize_filter_reasons(reasons),
        "best_robust_candidate_id": best_robust_id,
        "best_research_candidate_id": best_research_id,
        "robust_vs_research_help_fr": (
            "Robuste = candidat utilisé pour le verdict (tous critères WFA). "
            "Recherche = meilleur score exploratoire, parfois moins stable."
        ),
        "glossary": GLOSSARY,
    }


def evaluate_wfa_for_checklist(
    summary: Mapping[str, Any],
    wfa_cfg: Mapping[str, Any] | None,
) -> tuple[bool, list[str]]:
    return pass_wfa_validation(summary, wfa_cfg)
