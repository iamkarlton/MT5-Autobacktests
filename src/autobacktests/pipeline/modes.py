"""Pipeline mode resolution for OHLC vs tick-real optimization paths."""

from __future__ import annotations

from typing import Any, Mapping

PIPELINE_FAST_OHLC = "fast_ohlc"
PIPELINE_TICK_REAL_DIRECT = "tick_real_direct"

_VALID_MODES = {PIPELINE_FAST_OHLC, PIPELINE_TICK_REAL_DIRECT}


def resolve_pipeline_mode(config: Mapping[str, Any]) -> str:
    """Return normalized pipeline mode from run config."""
    if config.get("skip_tick_validation") is False:
        return PIPELINE_FAST_OHLC
    if config.get("skip_tick_validation") is True:
        return PIPELINE_TICK_REAL_DIRECT
    explicit_raw = config.get("pipeline_mode")
    if explicit_raw:
        explicit = str(explicit_raw).strip().lower()
        if explicit in _VALID_MODES:
            return explicit
    screening = str(config.get("screening_model") or "").strip().lower()
    if screening == "every_tick_real":
        return PIPELINE_TICK_REAL_DIRECT
    return PIPELINE_FAST_OHLC


def should_skip_tick_validation(config: Mapping[str, Any]) -> bool:
    return resolve_pipeline_mode(config) == PIPELINE_TICK_REAL_DIRECT


def effective_screening_model(config: Mapping[str, Any]) -> str | None:
    """Per-run screening model override, or None to use pipeline defaults."""
    if config.get("screening_model"):
        return str(config["screening_model"])
    if resolve_pipeline_mode(config) == PIPELINE_TICK_REAL_DIRECT:
        return "every_tick_real"
    return None


def pipeline_metadata(config: Mapping[str, Any]) -> dict[str, Any]:
    mode = resolve_pipeline_mode(config)
    screening = effective_screening_model(config) or "1_min_ohlc"
    skip_tick = should_skip_tick_validation(config)
    return {
        "pipeline_mode": mode,
        "screening_model": screening,
        "validation_model": config.get("validation_model"),
        "tick_validation_skipped": skip_tick,
        "wfa_source": "screening_optimization" if skip_tick else "tick_validation",
    }
