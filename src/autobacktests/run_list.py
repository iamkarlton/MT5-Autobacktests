"""Enriched test run listing for library UI."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping

from autobacktests import folder as ab_folder
from autobacktests.copy_fr import verdict_plain_fr
from autobacktests.user_prefs import load_prefs


def _read_json(path: Path) -> Any:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _light_summary(folder: Path) -> dict[str, Any]:
    verdict = None
    decision_plain_fr = None
    final_wfa_score = None
    analytics = _read_json(folder / "analytics.json")
    report = _read_json(folder / "report.json")
    if analytics:
        summary = analytics.get("summary") or {}
        verdict = summary.get("verdict")
        kpis = summary.get("kpis") or {}
        final_wfa_score = kpis.get("final_wfa_score")
        decision_plain_fr = (analytics.get("guided_summary") or {}).get("verdict_plain_fr")
    if report and verdict is None:
        verdict = report.get("verdict")
    if not decision_plain_fr and verdict:
        decision_plain_fr = verdict_plain_fr(str(verdict))
    status = _read_json(folder / "status.json") or {}
    outcome = status.get("outcome") or "completed"
    degraded = bool(status.get("degraded")) or outcome != "completed"
    return {
        "verdict": verdict,
        "decision_plain_fr": decision_plain_fr,
        "final_wfa_score": final_wfa_score,
        "outcome": outcome,
        "degraded": degraded,
    }


def enrich_test_item(item: Mapping[str, Any], prefs: Mapping[str, Any] | None = None) -> dict[str, Any]:
    folder = Path(item["folder"])
    cfg = item.get("config") or {}
    status = _read_json(folder / "status.json") or {}
    light = _light_summary(folder)
    if prefs is None:
        prefs = load_prefs()
    favorites = set(prefs.get("favorites") or [])
    notes = prefs.get("notes") or {}

    return {
        "run_id": item["run_id"],
        "created_at": item.get("created_at"),
        "phase": status.get("phase"),
        "progress_pct": status.get("progress_pct"),
        "error": status.get("error"),
        "started_at": status.get("started_at"),
        "finished_at": status.get("finished_at"),
        "config": cfg,
        "ea": cfg.get("ea"),
        "symbol": cfg.get("symbol"),
        "timeframe": cfg.get("timeframe"),
        "verdict": light["verdict"],
        "decision_plain_fr": light["decision_plain_fr"],
        "final_wfa_score": light["final_wfa_score"],
        "outcome": light["outcome"],
        "degraded": light["degraded"],
        "warnings": status.get("warnings") or [],
        "favorite": item["run_id"] in favorites,
        "note": notes.get(item["run_id"], ""),
    }


def list_library_tests(
    *,
    favorites_only: bool = False,
    phase: str | None = None,
    ea: str | None = None,
    symbol: str | None = None,
    q: str | None = None,
    verdict: str | None = None,
    sort: str = "date",
) -> list[dict[str, Any]]:
    prefs = load_prefs()
    items = [enrich_test_item(t, prefs) for t in ab_folder.list_tests()]

    if favorites_only:
        items = [i for i in items if i.get("favorite")]
    if phase:
        items = [i for i in items if str(i.get("phase") or "") == phase]
    if ea:
        items = [i for i in items if str(i.get("ea") or "") == ea]
    if symbol:
        items = [i for i in items if str(i.get("symbol") or "").upper() == symbol.upper()]
    if verdict:
        items = [i for i in items if str(i.get("verdict") or "").upper() == verdict.upper()]
    if q:
        ql = q.lower()
        items = [
            i for i in items
            if ql in str(i.get("run_id", "")).lower()
            or ql in str(i.get("ea", "")).lower()
            or ql in str(i.get("symbol", "")).lower()
            or ql in str(i.get("note", "")).lower()
        ]

    if sort == "score":
        items.sort(
            key=lambda i: float(i.get("final_wfa_score") or -1),
            reverse=True,
        )
    return items
