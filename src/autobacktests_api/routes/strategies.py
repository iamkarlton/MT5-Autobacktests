"""Strategy / EA endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, HTTPException, Query

from autobacktests import ea_import
from autobacktests.params import (
    load_params_for_ea,
    save_params_to_yaml,
    validate_params,
    yaml_path_for_ea,
)
from autobacktests_api.schemas import (
    ImportFolderRequest,
    ImportStrategyRequest,
    Mq5RefreshRequest,
    PathRequest,
    StrategySummary,
)
from utils.config_loader import load_yaml
from utils.exceptions import ConfigError

router = APIRouter(prefix="/strategies", tags=["strategies"])


@router.get("", response_model=list[StrategySummary])
def list_strategies(
    include_archived: bool = Query(default=False),
) -> list[StrategySummary]:
    return [
        StrategySummary(**row)
        for row in ea_import.list_strategy_summaries(include_archived=include_archived)
    ]


@router.post("/archive-all-active")
def archive_all_active_strategies() -> dict[str, Any]:
    return ea_import.archive_all_active_strategies()


@router.post("/{ea_id}/archive")
def archive_strategy(ea_id: str) -> dict[str, Any]:
    try:
        return ea_import.archive_strategy(ea_id)
    except ConfigError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.post("/{ea_id}/restore")
def restore_strategy(ea_id: str) -> dict[str, Any]:
    try:
        return ea_import.restore_strategy(ea_id)
    except ConfigError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.post("/preview-folder")
def preview_strategy_folder(body: ImportFolderRequest) -> dict[str, Any]:
    try:
        return ea_import.preview_ea_folder(
            body.folder_path,
            recursive=body.recursive,
        )
    except ConfigError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/import-folder")
def import_strategy_folder(body: ImportFolderRequest) -> dict[str, Any]:
    try:
        return ea_import.import_strategy_folder(
            body.folder_path,
            recursive=body.recursive,
            strategy_ids=body.strategy_ids,
            ea_paths=body.ea_paths,
        )
    except ConfigError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/import")
def import_strategy(body: ImportStrategyRequest) -> dict[str, Any]:
    try:
        return ea_import.create_strategy_from_paths(
            ea_path=body.ea_path,
            set_path=body.set_path,
            mq5_path=body.mq5_path,
            strategy_id=body.strategy_id,
            parameters=body.parameters,
        )
    except ConfigError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/parse-set")
def parse_set(body: PathRequest) -> dict[str, Any]:
    try:
        params = ea_import.parse_set_file(body.path)
        return {"parameters": params, "count": len(params)}
    except ConfigError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/parse-mq5")
def parse_mq5(body: PathRequest) -> dict[str, Any]:
    try:
        params = ea_import.parse_mq5_inputs(body.path)
        return {"parameters": params, "count": len(params)}
    except ConfigError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/{ea_id}/param-catalog")
def get_param_catalog(ea_id: str) -> dict[str, Any]:
    from autobacktests.ea_analyzer import load_param_catalog

    catalog = load_param_catalog(ea_id)
    if catalog is None:
        raise HTTPException(status_code=404, detail="param catalog not found")
    return catalog


@router.get("/{ea_id}")
def get_strategy(ea_id: str) -> dict[str, Any]:
    try:
        path = yaml_path_for_ea(ea_id)
        return load_yaml(path)
    except ConfigError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.get("/{ea_id}/params")
def get_params(ea_id: str) -> list[dict[str, Any]]:
    try:
        return load_params_for_ea(ea_id)
    except ConfigError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.put("/{ea_id}/params")
def put_params(
    ea_id: str,
    params: list[dict[str, Any]] = Body(...),
) -> dict[str, Any]:
    errors = validate_params(params)
    if errors:
        raise HTTPException(status_code=400, detail=errors)
    path = save_params_to_yaml(ea_id, params)
    disk = load_yaml(path)
    disk_params = disk.get("parameters") or []
    if not isinstance(disk_params, list):
        disk_params = []
    if len(disk_params) != len(params):
        raise HTTPException(
            status_code=500,
            detail=(
                f"Save verification failed for {ea_id}: "
                f"expected {len(params)} params on disk, found {len(disk_params)}. "
                f"Restart the API from MT5 autobacktests (port 8804)."
            ),
        )
    return {"status": "saved", "config_path": str(path), "param_count": len(disk_params)}


@router.post("/{ea_id}/params/validate")
def post_validate_params(
    ea_id: str,
    params: list[dict[str, Any]] = Body(...),
) -> dict[str, Any]:
    errors = validate_params(params)
    return {"valid": not errors, "errors": errors}


@router.post("/params/refresh-all-mq5")
def refresh_all_params_mq5() -> dict[str, Any]:
    try:
        return ea_import.refresh_all_params_from_mq5()
    except ConfigError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/{ea_id}/params/refresh-mq5")
def refresh_params_mq5(ea_id: str, body: Mq5RefreshRequest | None = None) -> dict[str, Any]:
    try:
        mq5_path = body.mq5_path if body else None
        return ea_import.refresh_params_from_mq5(ea_id, mq5_path)
    except ConfigError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
