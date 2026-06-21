"""Global pairs × timeframes universe (config/pairs_universe.yaml)."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Any, Mapping

import yaml

from utils.config_loader import CONFIG_DIR, load_yaml
from utils.exceptions import ConfigError

PAIRS_UNIVERSE_PATH = CONFIG_DIR / "pairs_universe.yaml"

_DEFAULT: dict[str, Any] = {
    "symbols": ["EURUSD", "GBPUSD", "US500"],
    "timeframes": ["H1", "M5"],
    "date_range": {"start": "2024-01-01", "end": "2025-01-01"},
}


def _atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _dedupe_strings(items: Any) -> list[str]:
    if not isinstance(items, list):
        return []
    seen: set[str] = set()
    out: list[str] = []
    for raw in items:
        s = str(raw).strip()
        if not s:
            continue
        key = s.upper()
        if key in seen:
            continue
        seen.add(key)
        out.append(s)
    return out


def normalize_pairs_universe(data: Mapping[str, Any] | None) -> dict[str, Any]:
    src = dict(data) if isinstance(data, Mapping) else {}
    date_range = src.get("date_range") if isinstance(src.get("date_range"), Mapping) else {}
    start = str(date_range.get("start") or _DEFAULT["date_range"]["start"]).strip()
    end = str(date_range.get("end") or _DEFAULT["date_range"]["end"]).strip()
    symbols = _dedupe_strings(src.get("symbols"))
    timeframes = _dedupe_strings(src.get("timeframes"))
    if not symbols:
        symbols = list(_DEFAULT["symbols"])
    if not timeframes:
        timeframes = list(_DEFAULT["timeframes"])
    return {
        "symbols": symbols,
        "timeframes": timeframes,
        "date_range": {"start": start, "end": end},
    }


def pairs_universe_to_yaml(data: Mapping[str, Any]) -> str:
    norm = normalize_pairs_universe(data)
    header = (
        "# Global symbol × timeframe universe for batch test creation.\n"
        "# Editable from Nouveau test or directly in this file.\n\n"
    )
    body = yaml.safe_dump(norm, sort_keys=False, default_flow_style=False, allow_unicode=True)
    return header + body


def load_pairs_universe() -> dict[str, Any]:
    if not PAIRS_UNIVERSE_PATH.is_file():
        return normalize_pairs_universe(_DEFAULT)
    try:
        raw = load_yaml(PAIRS_UNIVERSE_PATH)
    except ConfigError:
        return normalize_pairs_universe(_DEFAULT)
    return normalize_pairs_universe(raw if isinstance(raw, Mapping) else {})


def read_pairs_universe_yaml() -> str:
    if not PAIRS_UNIVERSE_PATH.is_file():
        return pairs_universe_to_yaml(_DEFAULT)
    return PAIRS_UNIVERSE_PATH.read_text(encoding="utf-8")


def parse_pairs_universe_yaml(text: str) -> dict[str, Any]:
    try:
        data = yaml.safe_load(text) or {}
    except yaml.YAMLError as e:
        raise ConfigError(f"Invalid YAML: {e}") from e
    if not isinstance(data, Mapping):
        raise ConfigError("pairs universe YAML must be a mapping at root")
    norm = normalize_pairs_universe(data)
    if not norm["symbols"]:
        raise ConfigError("symbols must contain at least one entry")
    if not norm["timeframes"]:
        raise ConfigError("timeframes must contain at least one entry")
    return norm


def save_pairs_universe_yaml(text: str) -> dict[str, Any]:
    norm = parse_pairs_universe_yaml(text)
    _atomic_write(PAIRS_UNIVERSE_PATH, pairs_universe_to_yaml(norm))
    return norm


def save_pairs_universe_data(data: Mapping[str, Any]) -> dict[str, Any]:
    norm = normalize_pairs_universe(data)
    if not norm["symbols"]:
        raise ConfigError("symbols must contain at least one entry")
    if not norm["timeframes"]:
        raise ConfigError("timeframes must contain at least one entry")
    _atomic_write(PAIRS_UNIVERSE_PATH, pairs_universe_to_yaml(norm))
    return norm


def pairs_universe_response() -> dict[str, Any]:
    norm = load_pairs_universe()
    return {
        **norm,
        "yaml": read_pairs_universe_yaml(),
        "path": str(PAIRS_UNIVERSE_PATH),
    }
