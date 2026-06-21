"""Server-side user preferences (favorites, notes, target presets)."""

from __future__ import annotations

import json
import re
import secrets
from typing import Any, Mapping

from utils.config_loader import REPO_ROOT

PREFS_FILENAME = "user_prefs.json"
PREFS_PATH = REPO_ROOT / PREFS_FILENAME
_PRESET_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,80}$")


def _default_prefs() -> dict[str, Any]:
    return {
        "favorites": [],
        "notes": {},
        "target_presets": [],
        "last_target_selection": {},
    }


def _normalize_targets(targets: Any) -> list[dict[str, str]]:
    if not isinstance(targets, list):
        return []
    out: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for item in targets:
        if not isinstance(item, Mapping):
            continue
        symbol = str(item.get("symbol") or "").strip()
        timeframe = str(item.get("timeframe") or "").strip()
        if not symbol or not timeframe:
            continue
        key = (symbol.upper(), timeframe.upper())
        if key in seen:
            continue
        seen.add(key)
        out.append({"symbol": symbol, "timeframe": timeframe})
    return out


def _normalize_selection(selection: Mapping[str, Any]) -> dict[str, Any]:
    symbols = selection.get("selected_symbols")
    timeframes = selection.get("selected_timeframes")
    excluded = selection.get("excluded_keys")
    custom = selection.get("custom_targets")
    return {
        "selected_symbols": [
            str(s).strip()
            for s in (symbols if isinstance(symbols, list) else [])
            if str(s).strip()
        ],
        "selected_timeframes": [
            str(t).strip()
            for t in (timeframes if isinstance(timeframes, list) else [])
            if str(t).strip()
        ],
        "excluded_keys": [
            str(k).strip()
            for k in (excluded if isinstance(excluded, list) else [])
            if str(k).strip()
        ],
        "custom_targets": _normalize_targets(custom),
    }


def load_prefs() -> dict[str, Any]:
    if not PREFS_PATH.is_file():
        return _default_prefs()
    try:
        data = json.loads(PREFS_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return _default_prefs()
    if not isinstance(data, dict):
        return _default_prefs()
    favorites = data.get("favorites")
    notes = data.get("notes")
    presets = data.get("target_presets")
    last_sel = data.get("last_target_selection")
    norm_presets: list[dict[str, Any]] = []
    if isinstance(presets, list):
        for p in presets:
            if not isinstance(p, Mapping):
                continue
            pid = str(p.get("id") or "").strip()
            name = str(p.get("name") or "").strip()
            if not pid or not name:
                continue
            ea = p.get("ea")
            norm_presets.append({
                "id": pid,
                "name": name[:80],
                "ea": str(ea).strip() if ea else None,
                "targets": _normalize_targets(p.get("targets")),
            })
    norm_last: dict[str, Any] = {}
    if isinstance(last_sel, dict):
        for ea_id, sel in last_sel.items():
            if isinstance(sel, Mapping):
                norm_last[str(ea_id)] = _normalize_selection(sel)
    return {
        "favorites": list(favorites) if isinstance(favorites, list) else [],
        "notes": dict(notes) if isinstance(notes, dict) else {},
        "target_presets": norm_presets,
        "last_target_selection": norm_last,
    }


def save_prefs(prefs: dict[str, Any]) -> None:
    out = {
        "favorites": list(prefs.get("favorites") or []),
        "notes": dict(prefs.get("notes") or {}),
        "target_presets": list(prefs.get("target_presets") or []),
        "last_target_selection": dict(prefs.get("last_target_selection") or {}),
    }
    PREFS_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = PREFS_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(PREFS_PATH)


def is_favorite(run_id: str) -> bool:
    return run_id in load_prefs().get("favorites", [])


def toggle_favorite(run_id: str) -> dict[str, Any]:
    prefs = load_prefs()
    favs: list[str] = list(prefs.get("favorites") or [])
    if run_id in favs:
        favs.remove(run_id)
        favorited = False
    else:
        favs.insert(0, run_id)
        favorited = True
    prefs["favorites"] = favs
    save_prefs(prefs)
    return {"run_id": run_id, "favorite": favorited, "favorites": favs}


def set_favorites(run_ids: list[str]) -> dict[str, Any]:
    prefs = load_prefs()
    prefs["favorites"] = list(run_ids)
    save_prefs(prefs)
    return prefs


def set_note(run_id: str, note: str) -> dict[str, Any]:
    prefs = load_prefs()
    notes: dict[str, str] = dict(prefs.get("notes") or {})
    if note.strip():
        notes[run_id] = note.strip()
    elif run_id in notes:
        del notes[run_id]
    prefs["notes"] = notes
    save_prefs(prefs)
    return {"run_id": run_id, "note": notes.get(run_id, "")}


def _new_preset_id() -> str:
    return f"preset_{secrets.token_hex(4)}"


def list_target_presets(ea: str | None = None) -> list[dict[str, Any]]:
    presets = list(load_prefs().get("target_presets") or [])
    if ea is None:
        return presets
    ea_s = str(ea).strip()
    return [p for p in presets if not p.get("ea") or p.get("ea") == ea_s]


def add_target_preset(
    name: str,
    targets: list[Mapping[str, Any]],
    *,
    ea: str | None = None,
) -> dict[str, Any]:
    label = (name or "").strip()[:80]
    if not label:
        raise ValueError("preset name is required")
    norm_targets = _normalize_targets(targets)
    if not norm_targets:
        raise ValueError("at least one target is required")
    prefs = load_prefs()
    preset = {
        "id": _new_preset_id(),
        "name": label,
        "ea": str(ea).strip() if ea else None,
        "targets": norm_targets,
    }
    presets: list[dict[str, Any]] = list(prefs.get("target_presets") or [])
    presets.append(preset)
    prefs["target_presets"] = presets
    save_prefs(prefs)
    return preset


def delete_target_preset(preset_id: str) -> dict[str, Any]:
    pid = (preset_id or "").strip()
    if not pid or not _PRESET_ID_RE.match(pid):
        raise ValueError(f"invalid preset id: {preset_id!r}")
    prefs = load_prefs()
    presets: list[dict[str, Any]] = list(prefs.get("target_presets") or [])
    kept = [p for p in presets if p.get("id") != pid]
    if len(kept) == len(presets):
        raise ValueError(f"preset not found: {preset_id!r}")
    prefs["target_presets"] = kept
    save_prefs(prefs)
    return {"id": pid, "deleted": True}


def get_last_target_selection(ea: str) -> dict[str, Any] | None:
    ea_id = str(ea or "").strip()
    if not ea_id:
        return None
    sel = (load_prefs().get("last_target_selection") or {}).get(ea_id)
    return dict(sel) if isinstance(sel, dict) else None


def set_last_target_selection(ea: str, selection: Mapping[str, Any]) -> dict[str, Any]:
    ea_id = str(ea or "").strip()
    if not ea_id:
        raise ValueError("ea is required")
    norm = _normalize_selection(selection)
    prefs = load_prefs()
    last_map: dict[str, Any] = dict(prefs.get("last_target_selection") or {})
    last_map[ea_id] = norm
    prefs["last_target_selection"] = last_map
    save_prefs(prefs)
    return {"ea": ea_id, "selection": norm}
