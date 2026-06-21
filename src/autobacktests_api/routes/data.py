"""Research data bundle API (/api/tests/{run_id}/data/*)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response

from autobacktests import folder as ab_folder
from autobacktests.research_store import (
    build_export_zip,
    ensure_research_bundle,
    load_candidates,
    load_diagnostics,
    load_manifest,
    load_params,
    load_run_summary,
    load_wfa_cycles,
    list_global_runs_index,
)

router = APIRouter(prefix="/tests", tags=["research-data"])


def _resolve_run_folder(run_id: str) -> Path:
    try:
        folder = ab_folder.resolve_test_folder(run_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    if not folder.is_dir():
        raise HTTPException(status_code=404, detail="run not found")
    return folder


@router.get("/data/index")
def get_runs_data_index(limit: int = 200) -> dict[str, Any]:
    rows = list_global_runs_index(limit=limit)
    return {"count": len(rows), "runs": rows}


@router.get("/research/compare")
def compare_research_runs(
    ea: str | None = None,
    symbol: str | None = None,
    limit: int = 50,
) -> dict[str, Any]:
    from autobacktests.analytics import build_multi_run_comparison

    return build_multi_run_comparison(ea=ea, symbol=symbol, limit=limit)


@router.get("/{run_id}/data/manifest")
def get_data_manifest(run_id: str) -> dict[str, Any]:
    folder = _resolve_run_folder(run_id)
    ensure_research_bundle(folder)
    manifest = load_manifest(folder)
    if manifest is None:
        raise HTTPException(status_code=404, detail="research data manifest not found")
    return manifest


@router.get("/{run_id}/data/summary")
def get_data_summary(run_id: str) -> dict[str, Any]:
    folder = _resolve_run_folder(run_id)
    ensure_research_bundle(folder)
    summary = load_run_summary(folder)
    if summary is None:
        raise HTTPException(status_code=404, detail="run summary not found")
    return summary


@router.get("/{run_id}/data/candidates")
def get_data_candidates(run_id: str) -> dict[str, Any]:
    folder = _resolve_run_folder(run_id)
    ensure_research_bundle(folder)
    rows = load_candidates(folder)
    return {"run_id": run_id, "count": len(rows), "candidates": rows}


@router.get("/{run_id}/data/params")
def get_data_params(
    run_id: str,
    candidate_id: int | None = None,
) -> dict[str, Any]:
    folder = _resolve_run_folder(run_id)
    ensure_research_bundle(folder)
    rows = load_params(folder, candidate_id=candidate_id)
    return {"run_id": run_id, "count": len(rows), "params": rows}


@router.get("/{run_id}/data/wfa-cycles")
def get_data_wfa_cycles(run_id: str) -> dict[str, Any]:
    folder = _resolve_run_folder(run_id)
    ensure_research_bundle(folder)
    rows = load_wfa_cycles(folder)
    return {"run_id": run_id, "count": len(rows), "cycles": rows}


@router.get("/{run_id}/data/diagnostics")
def get_data_diagnostics(run_id: str) -> dict[str, Any]:
    folder = _resolve_run_folder(run_id)
    ensure_research_bundle(folder)
    diag = load_diagnostics(folder)
    if diag is None:
        raise HTTPException(status_code=404, detail="diagnostics not found")
    return diag


@router.get("/{run_id}/data/export.zip")
def export_data_zip(run_id: str) -> Response:
    folder = _resolve_run_folder(run_id)
    payload = build_export_zip(folder)
    return Response(
        content=payload,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{run_id}_research_data.zip"',
        },
    )
