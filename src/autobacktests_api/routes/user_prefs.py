"""User preferences API (favorites, notes, target presets)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from autobacktests import user_prefs as up

router = APIRouter(prefix="/user-prefs", tags=["user-prefs"])


class FavoritesBody(BaseModel):
    run_ids: list[str] = Field(default_factory=list)


class NoteBody(BaseModel):
    note: str = ""


class TargetItem(BaseModel):
    symbol: str
    timeframe: str


class TargetPresetBody(BaseModel):
    name: str
    targets: list[TargetItem] = Field(min_length=1)
    ea: str | None = None


class LastTargetSelectionBody(BaseModel):
    selected_symbols: list[str] = Field(default_factory=list)
    selected_timeframes: list[str] = Field(default_factory=list)
    excluded_keys: list[str] = Field(default_factory=list)
    custom_targets: list[TargetItem] = Field(default_factory=list)


@router.get("")
def get_user_prefs() -> dict[str, Any]:
    return up.load_prefs()


@router.put("/favorites")
def put_favorites(body: FavoritesBody) -> dict[str, Any]:
    return up.set_favorites(body.run_ids)


@router.post("/favorites/{run_id}")
def post_toggle_favorite(run_id: str) -> dict[str, Any]:
    return up.toggle_favorite(run_id)


@router.patch("/notes/{run_id}")
def patch_note(run_id: str, body: NoteBody) -> dict[str, Any]:
    return up.set_note(run_id, body.note)


@router.post("/target-presets")
def post_target_preset(body: TargetPresetBody) -> dict[str, Any]:
    try:
        return up.add_target_preset(
            body.name,
            [t.model_dump() for t in body.targets],
            ea=body.ea,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.delete("/target-presets/{preset_id}")
def delete_target_preset(preset_id: str) -> dict[str, Any]:
    try:
        return up.delete_target_preset(preset_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.put("/last-target-selection/{ea_id}")
def put_last_target_selection(ea_id: str, body: LastTargetSelectionBody) -> dict[str, Any]:
    try:
        return up.set_last_target_selection(
            ea_id,
            {
                "selected_symbols": body.selected_symbols,
                "selected_timeframes": body.selected_timeframes,
                "excluded_keys": body.excluded_keys,
                "custom_targets": [t.model_dump() for t in body.custom_targets],
            },
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
