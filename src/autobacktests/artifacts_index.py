"""Index downloadable artefacts for a test run folder."""

from __future__ import annotations

from pathlib import Path
from typing import Any


def _size(path: Path) -> int | None:
    try:
        return path.stat().st_size if path.is_file() else None
    except OSError:
        return None


def list_run_artifacts(folder: Path) -> list[dict[str, Any]]:
    folder = Path(folder)
    items: list[dict[str, Any]] = []

    def add(rel: str, label: str, kind: str) -> None:
        path = folder / rel.replace("\\", "/")
        if path.is_file():
            items.append({
                "id": rel.replace("/", "_"),
                "label": label,
                "path": rel.replace("\\", "/"),
                "kind": kind,
                "size": _size(path),
            })

    add("results.xlsx", "Export Excel complet", "download")
    add("results.pptx", "Présentation PPTX", "download")
    add("provenance.json", "Manifeste de provenance", "download")
    add("baseline/summary.json", "Résumé de la baseline", "download")
    add("baseline/report.html", "Rapport MT5 — baseline ticks réels", "html")
    add("baseline/params.set", "Paramètres fixes — baseline", "download")
    add("ohlc/params.set", "Paramètres OHLC (.set)", "download")
    add("analytics.json", "Données analytics (JSON)", "download")
    add("report.json", "Rapport structuré (JSON)", "download")
    add("ohlc/report.html", "Rapport MT5 — optimisation OHLC", "html")

    tick_dir = folder / "tick"
    if tick_dir.is_dir():
        for cand in sorted(tick_dir.glob("candidate_*")):
            cid = cand.name.replace("candidate_", "")
            add(
                f"tick/{cand.name}/report.html",
                f"Rapport tick — candidat {cid}",
                "html",
            )

    wfa_dir = folder / "wfa"
    if wfa_dir.is_dir():
        for cand in sorted(wfa_dir.glob("candidate_*")):
            cid = cand.name.replace("candidate_", "")
            for cycle in sorted(cand.glob("cycle_*")):
                cn = cycle.name.replace("cycle_", "")
                add(
                    f"wfa/{cand.name}/{cycle.name}/test_report.html",
                    f"Rapport WFA test — candidat {cid}, cycle {cn}",
                    "html",
                )
                add(
                    f"wfa/{cand.name}/{cycle.name}/train_report.html",
                    f"Rapport WFA train — candidat {cid}, cycle {cn}",
                    "html",
                )

    return items
