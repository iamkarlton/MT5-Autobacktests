"""Global pairs × timeframes universe API."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from autobacktests.pairs_universe import (
    pairs_universe_response,
    save_pairs_universe_data,
    save_pairs_universe_yaml,
)
from utils.exceptions import ConfigError

router = APIRouter(prefix="/pairs-universe", tags=["pairs-universe"])


class PairsUniverseYamlBody(BaseModel):
    yaml: str


class PairsUniverseDataBody(BaseModel):
    symbols: list[str] = Field(min_length=1)
    timeframes: list[str] = Field(min_length=1)
    date_range: dict[str, str] | None = None


@router.get("")
def get_pairs_universe() -> dict[str, Any]:
    return pairs_universe_response()


@router.put("")
def put_pairs_universe_data(body: PairsUniverseDataBody) -> dict[str, Any]:
    try:
        save_pairs_universe_data(body.model_dump())
    except ConfigError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return pairs_universe_response()


@router.put("/yaml")
def put_pairs_universe_yaml(body: PairsUniverseYamlBody) -> dict[str, Any]:
    try:
        save_pairs_universe_yaml(body.yaml)
    except ConfigError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return pairs_universe_response()
