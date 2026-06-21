"""Test run CRUD and actions."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, Response

from autobacktests import folder as ab_folder
from autobacktests.orchestrator import retry_test
from autobacktests.pipeline.wfa import check_wfa_window_fits, effective_wfa_config, format_wfa_window_error
from autobacktests.queue import dispatch_once, list_queued_runs
from autobacktests.status import read_status, request_cancel
from autobacktests.run_report import build_test_report, load_cached_report
from autobacktests.run_list import list_library_tests
from autobacktests.artifacts_index import list_run_artifacts
from autobacktests_api.schemas import (
    BatchTestResponse,
    CreateBatchTestRequest,
    CreateTestRequest,
    TestLibraryItem,
    TestReportResponse,
    TestSummary,
    WfaPreviewRequest,
    WfaPreviewResponse,
)

router = APIRouter(prefix="/tests", tags=["tests"])


def _resolve_run_folder(run_id: str, *, must_exist: bool = True) -> Path:
    try:
        folder = ab_folder.resolve_test_folder(run_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    if must_exist and not folder.is_dir():
        raise HTTPException(status_code=404, detail="run not found")
    return folder


def _test_summary(item: dict[str, Any]) -> TestSummary:
    st = read_status(item["folder"]) or {}
    return TestSummary(
        run_id=item["run_id"],
        created_at=item.get("created_at"),
        phase=st.get("phase"),
        progress_pct=st.get("progress_pct"),
        error=st.get("error"),
        config=item.get("config") or {},
    )


@router.get("", response_model=list[TestSummary])
def list_tests() -> list[TestSummary]:
    return [_test_summary(t) for t in ab_folder.list_tests()]


@router.get("/library", response_model=list[TestLibraryItem])
def list_tests_library(
    favorites_only: bool = False,
    phase: str | None = None,
    ea: str | None = None,
    symbol: str | None = None,
    q: str | None = None,
    verdict: str | None = None,
    sort: str = "date",
) -> list[TestLibraryItem]:
    return [TestLibraryItem(**item) for item in list_library_tests(
        favorites_only=favorites_only,
        phase=phase,
        ea=ea,
        symbol=symbol,
        q=q,
        verdict=verdict,
        sort=sort,
    )]


@router.post("/wfa-preview", response_model=WfaPreviewResponse)
def wfa_preview(body: WfaPreviewRequest) -> WfaPreviewResponse:
    from autobacktests.wfa_preview import build_wfa_preview

    preview = build_wfa_preview(body.model_dump())
    return WfaPreviewResponse(**preview)


@router.post("", response_model=TestSummary)
def create_test(body: CreateTestRequest) -> TestSummary:
    cfg_preview = body.model_dump()
    wfa_cfg = effective_wfa_config(cfg_preview)
    fits, info = check_wfa_window_fits(body.start_date, body.end_date, wfa_cfg=wfa_cfg)
    if not fits:
        raise HTTPException(status_code=400, detail=format_wfa_window_error(info))
    cfg = body.model_dump()
    dispatch = cfg.pop("dispatch", True)
    folder = ab_folder.new_test_folder(cfg)
    started: list[str] = []
    if dispatch:
        started = dispatch_once()
    item = {
        "run_id": folder.name,
        "folder": folder,
        "created_at": cfg.get("created_at"),
        "config": ab_folder.read_config(folder),
        "dispatched": folder.name in started,
    }
    return _test_summary(item)


@router.post("/batch", response_model=BatchTestResponse)
def create_batch_test(body: CreateBatchTestRequest) -> BatchTestResponse:
    cfg_preview = body.model_dump()
    wfa_cfg = effective_wfa_config(cfg_preview)
    errors: list[str] = []
    for target in body.targets:
        fits, info = check_wfa_window_fits(
            body.start_date, body.end_date, wfa_cfg=wfa_cfg,
        )
        if not fits:
            errors.append(
                f"{target.symbol}/{target.timeframe}: {format_wfa_window_error(info)}"
            )
    if errors:
        raise HTTPException(status_code=400, detail="; ".join(errors))

    data = body.model_dump()
    targets = data.pop("targets")
    batch_label = data.pop("batch_label", None)
    dispatch = data.pop("dispatch", True)

    try:
        batch_id, folders = ab_folder.create_batch_folders(
            data, targets, batch_label=batch_label,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e

    started: list[str] = []
    if dispatch:
        started = dispatch_once()

    runs: list[TestSummary] = []
    for folder in folders:
        item = {
            "run_id": folder.name,
            "folder": folder,
            "created_at": ab_folder.read_config(folder).get("created_at"),
            "config": ab_folder.read_config(folder),
            "dispatched": folder.name in started,
        }
        runs.append(_test_summary(item))

    manifest = ab_folder.load_batch_manifest(batch_id) or {}
    return BatchTestResponse(
        batch_id=batch_id,
        batch_label=manifest.get("batch_label"),
        total=len(runs),
        runs=runs,
    )


@router.get("/{run_id}")
def get_test(run_id: str) -> dict[str, Any]:
    folder = _resolve_run_folder(run_id)
    st = read_status(folder)
    sel = folder / "ohlc" / "selection_summary.json"
    selection_summary = None
    if sel.is_file():
        selection_summary = json.loads(sel.read_text(encoding="utf-8"))
    return {
        "run_id": run_id,
        "config": ab_folder.read_config(folder),
        "status": st,
        "selection_summary": selection_summary,
        "log_tail": __import__("autobacktests.status", fromlist=["tail_log"]).tail_log(folder, 100),
    }


@router.get("/{run_id}/status")
def get_status(run_id: str) -> dict[str, Any]:
    folder = _resolve_run_folder(run_id)
    st = read_status(folder)
    if st is None:
        raise HTTPException(status_code=404, detail="status not found")
    return st


@router.get("/{run_id}/logs")
def get_logs(run_id: str, tail: int = 50) -> dict[str, str]:
    from autobacktests.status import tail_log

    folder = _resolve_run_folder(run_id)
    return {"log": tail_log(folder, lines=tail)}


@router.post("/{run_id}/cancel")
def cancel_test(run_id: str) -> dict[str, str]:
    folder = _resolve_run_folder(run_id)
    request_cancel(folder)
    return {"status": "cancel_requested"}


@router.post("/{run_id}/retry")
def retry_run(run_id: str) -> dict[str, Any]:
    folder = _resolve_run_folder(run_id)
    try:
        pid = retry_test(folder)
    except (RuntimeError, FileNotFoundError) as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    from autobacktests.queue import dispatch_once

    dispatch_once()
    return {"status": "retrying", "pid": pid}


@router.get("/{run_id}/report", response_model=TestReportResponse)
def get_test_report(run_id: str) -> TestReportResponse:
    folder = _resolve_run_folder(run_id)

    st = read_status(folder) or {}
    phase = str(st.get("phase") or "")
    wfa_path = folder / "wfa_results.json"

    if phase != "done" or not wfa_path.is_file():
        return TestReportResponse(
            run_id=run_id,
            status="pending",
            message="Rapport disponible à la fin du test (phase done + WFA). "
            "/ Report available when the test finishes (done + WFA).",
        )

    payload = load_cached_report(folder)
    if payload is None:
        payload = build_test_report(folder)
    return TestReportResponse(**payload)


@router.get("/{run_id}/artifacts")
def list_artifacts(run_id: str) -> dict[str, Any]:
    folder = _resolve_run_folder(run_id)
    items = list_run_artifacts(folder)
    return {"run_id": run_id, "items": items}


@router.get("/{run_id}/artifacts/file/{rel_path:path}")
def download_artifact_file(run_id: str, rel_path: str) -> FileResponse:
    folder = _resolve_run_folder(run_id)
    rel = rel_path.replace("\\", "/").lstrip("/")
    if ".." in rel.split("/"):
        raise HTTPException(status_code=400, detail="invalid path")
    path = (folder / rel).resolve()
    if not str(path).startswith(str(folder.resolve())):
        raise HTTPException(status_code=400, detail="invalid path")
    if not path.is_file():
        raise HTTPException(status_code=404, detail="file not found")
    media = "text/html" if path.suffix.lower() == ".html" else "application/octet-stream"
    return FileResponse(path, filename=path.name, media_type=media)


@router.get("/{run_id}/artifacts/recommended.set")
def download_recommended_set(run_id: str) -> Response:
    folder = _resolve_run_folder(run_id)
    payload = load_cached_report(folder)
    if payload is None:
        payload = build_test_report(folder)
    copy = payload.get("copy_params") or {}
    text = str(copy.get("recommended_set_text") or "")
    if not text.strip():
        raise HTTPException(status_code=404, detail="recommended parameters not available")
    return Response(
        content=text,
        media_type="text/plain; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{run_id}_recommended.set"',
        },
    )


@router.get("/{run_id}/artifacts/results.pptx")
def download_pptx(run_id: str) -> FileResponse:
    path = _resolve_run_folder(run_id) / "results.pptx"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="results.pptx not ready")
    return FileResponse(path, filename="results.pptx")


@router.get("/{run_id}/artifacts/results.xlsx")
def download_excel(run_id: str) -> FileResponse:
    path = _resolve_run_folder(run_id) / "results.xlsx"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="results.xlsx not ready")
    return FileResponse(path, filename="results.xlsx")


@router.get("/{run_id}/artifacts/ohlc/params.set")
def download_ohlc_params_set(run_id: str) -> FileResponse:
    path = _resolve_run_folder(run_id) / "ohlc" / "params.set"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="ohlc/params.set not ready")
    return FileResponse(path, filename=f"{run_id}_ohlc_params.set")


@router.get("/{run_id}/analytics")
def get_run_analytics(run_id: str) -> dict[str, Any]:
    from autobacktests.analytics import get_or_build_run_analytics

    folder = _resolve_run_folder(run_id)
    return get_or_build_run_analytics(folder)


@router.get("/{run_id}/analytics/ohlc-passes")
def get_analytics_ohlc_passes(
    run_id: str,
    offset: int = 0,
    limit: int = 100,
    min_score: float | None = None,
    passed_only: bool = False,
) -> dict[str, Any]:
    from autobacktests.analytics import load_ohlc_passes_page

    folder = _resolve_run_folder(run_id)
    return load_ohlc_passes_page(
        folder, offset=offset, limit=limit, min_score=min_score, passed_only=passed_only,
    )


@router.get("/{run_id}/analytics/deals")
def get_analytics_deals(
    run_id: str,
    source: str,
    offset: int = 0,
    limit: int = 200,
) -> dict[str, Any]:
    from autobacktests.analytics import load_deals_page

    folder = _resolve_run_folder(run_id)
    if not source.strip():
        raise HTTPException(status_code=400, detail="source query param required")
    return load_deals_page(folder, source, offset=offset, limit=limit)


@router.get("/{run_id}/analytics/param-heatmap")
def get_analytics_param_heatmap(
    run_id: str,
    param_x: str,
    param_y: str,
    metric: str = "final_score",
) -> dict[str, Any]:
    from autobacktests.analytics import build_param_heatmap

    folder = _resolve_run_folder(run_id)
    if not param_x or not param_y:
        raise HTTPException(status_code=400, detail="param_x and param_y required")
    return build_param_heatmap(folder, param_x, param_y, metric=metric)


@router.get("/{run_id}/analytics/export/{section}.csv")
def export_analytics_csv(run_id: str, section: str) -> Response:
    from autobacktests.analytics import export_section_csv

    folder = _resolve_run_folder(run_id)
    csv_text = export_section_csv(folder, section)
    if not csv_text:
        raise HTTPException(status_code=404, detail=f"no data for section {section!r}")
    return Response(
        content=csv_text,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{run_id}_{section}.csv"'},
    )
