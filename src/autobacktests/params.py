"""Strategy parameters — UI-friendly loading, validation, merging, saving.

Strategy YAMLs accept two shapes for `parameters:`:
    list form    →  - name: X
                       type: int
                       value: 10
                       start: 5
                       step: 1
                       stop: 15
                       optimize: true

    mapping form →  X:
                      type: int
                      value: 10
                      ...

This module always converts to a stable **list form** for the dashboard
editor, and writes back in the same shape (list) on save. The runner's
.set generators already accept both forms, so this is safe.

`param_overrides` in a test's config.json mirror the YAML list shape — they
fully replace the corresponding YAML entries when the runner merges them.
"""

from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path
from typing import Any, Mapping

import yaml

from utils.config_loader import REPO_ROOT, load_yaml
from utils.exceptions import ConfigError


_VALID_TYPES = ("int", "float", "double", "bool", "string", "enum")
_NUMERIC_TYPES = ("int", "float", "double")
_MQL5_COLOR_VALUE_RE = re.compile(r"^clr[A-Za-z]+$")


# --- Loading ---------------------------------------------------------------


def yaml_path_for_ea(ea_id: str) -> Path:
    p = REPO_ROOT / "strategies" / ea_id / "config.yaml"
    if not p.is_file():
        raise ConfigError(f"strategy YAML not found for EA {ea_id!r}: expected at {p}")
    return p


def _is_mql5_color_value(value: Any) -> bool:
    return isinstance(value, str) and bool(_MQL5_COLOR_VALUE_RE.match(value.strip()))


def _color_options_for_value(value: Any) -> list[dict[str, str]]:
    from autobacktests.ea_import import _MQL5_COLOR_OPTIONS

    opts = list(_MQL5_COLOR_OPTIONS)
    s = str(value).strip()
    if s and s not in {o["value"] for o in opts}:
        opts = [{"value": s, "label": s}, *opts]
    return opts


def _looks_like_bool_value(value: Any) -> bool:
    if isinstance(value, bool):
        return True
    if isinstance(value, str):
        return value.strip().lower() in ("true", "false", "1", "0", "yes", "no", "on", "off")
    return False


def _infer_source_type(ptype: str, spec: Mapping[str, Any]) -> str:
    if spec.get("options") or ptype == "enum":
        return "enum"
    val = spec.get("default", spec.get("value"))
    if _is_mql5_color_value(val):
        return "enum"
    if spec.get("source_type"):
        return str(spec["source_type"])
    if ptype == "bool":
        return "bool"
    if ptype == "string":
        return "text"
    return "numeric"


def _coerce_entry(name: str, spec: Mapping[str, Any]) -> dict:
    """Build a normalized param dict from a YAML entry."""
    ptype = str(spec.get("type") or "float").lower()
    value = spec.get("default", spec.get("value"))
    options = spec.get("options")
    source_type_hint = str(spec.get("source_type") or "").lower()
    if source_type_hint == "bool" or (
        ptype in _NUMERIC_TYPES and _looks_like_bool_value(value)
    ):
        ptype = "bool"
        value = _coerce_bool_value(value)
        spec = {k: v for k, v in spec.items() if k not in ("start", "step", "stop")}

    if _is_mql5_color_value(value) and not options:
        ptype = "enum"
        options = _color_options_for_value(value)

    if options and ptype not in ("enum",):
        ptype = "enum"

    out: dict[str, Any] = {
        "name":     str(name),
        "type":     ptype,
        "value":    value,
        "start":    spec.get("start"),
        "step":     spec.get("step"),
        "stop":     spec.get("stop"),
        "optimize": bool(spec.get("optimize", False)),
        "source_type": _infer_source_type(ptype, {**spec, "options": options, "value": value}),
    }
    if options:
        out["options"] = [
            {"value": str(o.get("value", o)), "label": str(o.get("label", o.get("value", o)))}
            if isinstance(o, Mapping)
            else {"value": str(o), "label": str(o)}
            for o in options
        ]
    return out


def load_params_for_ea(ea_id: str) -> list[dict[str, Any]]:
    """Return the EA's parameters as a list of normalized dicts (preserves order)."""
    cfg = load_yaml(yaml_path_for_ea(ea_id))
    raw = cfg.get("parameters")
    if raw is None:
        return []
    out: list[dict[str, Any]] = []
    if isinstance(raw, list):
        for entry in raw:
            if not isinstance(entry, Mapping):
                continue
            name = entry.get("name")
            if not name:
                continue
            spec = {k: v for k, v in entry.items() if k != "name"}
            out.append(_coerce_entry(name, spec))
    elif isinstance(raw, Mapping):
        for name, spec in raw.items():
            if not isinstance(spec, Mapping):
                continue
            out.append(_coerce_entry(name, spec))
    return out


# --- Suggested optimization ranges ------------------------------------------


def suggest_optimization_range(
    value: Any,
    ptype: str,
) -> tuple[int | float, int | float, int | float]:
    """Heuristic start/step/stop from a default value (numeric params only)."""
    ptype_l = (ptype or "float").lower()
    try:
        num = float(value)
    except (TypeError, ValueError):
        num = 1.0

    if ptype_l == "int":
        v = int(round(num))
        span = max(10, abs(v), int(abs(v) * 0.5) or 1)
        step = max(1, span // 10 or 1)
        start = max(0, v - span)
        stop = v + span
        return start, step, stop

    span = max(abs(num) * 0.5, 0.1) if num else 1.0
    step = round(span / 10, 4) or 0.01
    start = round(max(0.0, num - span), 4)
    stop = round(num + span, 4)
    return start, step, stop


def enrich_params_with_suggested_ranges(
    params: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Fill missing start/step/stop on numeric params (does not enable optimize)."""
    out: list[dict[str, Any]] = []
    for raw in params:
        p = dict(raw)
        ptype = (p.get("type") or "").lower()
        if ptype not in _NUMERIC_TYPES:
            out.append(p)
            continue
        if (
            p.get("start") is not None
            and p.get("step") is not None
            and p.get("stop") is not None
        ):
            out.append(p)
            continue
        start, step, stop = suggest_optimization_range(
            p.get("value") if p.get("value") is not None else p.get("default"),
            ptype,
        )
        if p.get("start") is None or p.get("start") == "":
            p["start"] = start
        if p.get("step") is None or p.get("step") == "":
            p["step"] = step
        if p.get("stop") is None or p.get("stop") == "":
            p["stop"] = stop
        out.append(p)
    return out


# --- Validation ------------------------------------------------------------


def _to_float(v: Any) -> float | None:
    if v is None or v == "":
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def validate_params(params: list[Mapping[str, Any]]) -> list[str]:
    """Return human-readable error messages, or [] if everything is fine.

    Rules per param:
      - type must be in _VALID_TYPES
      - value (or default) must be present
      - if optimize=True:
          - type must be numeric
          - start, step, stop must be present and numeric
          - start < stop, step > 0
    """
    errors: list[str] = []
    seen: set[str] = set()
    for p in params:
        name = (p.get("name") or "").strip()
        if not name:
            errors.append("Empty param name")
            continue
        if name in seen:
            errors.append(f"Duplicate param name: {name}")
        seen.add(name)

        ptype = (p.get("type") or "").lower()
        if ptype not in _VALID_TYPES:
            errors.append(f"{name}: type {ptype!r} not in {_VALID_TYPES}")
            continue

        if p.get("value") is None and p.get("default") is None:
            errors.append(f"{name}: value is required")

        if ptype == "enum":
            opts = p.get("options") or []
            if not opts:
                errors.append(
                    f"{name}: enum requires options — use « Recharger depuis .mq5 » in EA manager"
                )
                continue
            allowed = {str(o.get("value") if isinstance(o, Mapping) else o) for o in opts}
            val = p.get("value")
            if val is not None and str(val) not in allowed:
                errors.append(f"{name}: value {val!r} not in enum options")
            if p.get("optimize"):
                errors.append(f"{name}: optimize=true is not supported for enum parameters")
            continue

        if not p.get("optimize"):
            continue

        if ptype not in _NUMERIC_TYPES:
            errors.append(f"{name}: optimize=true requires a numeric type (got {ptype})")
            continue
        start = _to_float(p.get("start"))
        stop = _to_float(p.get("stop"))
        step = _to_float(p.get("step"))
        if start is None or stop is None or step is None:
            errors.append(f"{name}: optimize=true requires start, step, stop (numeric)")
            continue
        if start >= stop:
            errors.append(f"{name}: start ({start}) must be < stop ({stop})")
        if step <= 0:
            errors.append(f"{name}: step ({step}) must be > 0")
    return errors


# --- Merging into a strategy_cfg ------------------------------------------


def _coerce_bool_value(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        return value.strip().lower() in ("true", "1", "yes", "on")
    return bool(value)


def _coerce_numeric_value(value: Any, ptype: str) -> int | float:
    if value is None or value == "":
        raise ValueError("empty numeric value")
    num = float(value)
    return int(num) if ptype == "int" else num


def _normalize_override_entry(p: Mapping[str, Any]) -> dict[str, Any] | None:
    """Normalize one dashboard param row for MT5 .set generation."""
    name = p.get("name")
    if not name:
        return None

    ptype = str(p.get("type") or "float").lower()
    source_type = str(p.get("source_type") or "").lower()
    options = p.get("options")

    if options or source_type == "enum" or _is_mql5_color_value(p.get("value")):
        ptype = "enum"
    elif source_type == "bool" or ptype == "bool":
        ptype = "bool"
    elif source_type == "text" or ptype == "string":
        ptype = "string"

    raw_value = p.get("value", p.get("default"))
    if source_type == "bool" or _looks_like_bool_value(raw_value):
        ptype = "bool"
    if ptype == "bool":
        value: Any = _coerce_bool_value(raw_value)
    elif ptype in _NUMERIC_TYPES and raw_value not in (None, ""):
        value = _coerce_numeric_value(raw_value, ptype)
    else:
        value = raw_value

    entry: dict[str, Any] = {
        "name": str(name),
        "type": ptype,
        "value": value,
        "default": value,
        "optimize": bool(p.get("optimize", False)),
    }
    if source_type:
        entry["source_type"] = source_type
    if options:
        entry["options"] = options

    for k in ("start", "step", "stop"):
        v = p.get(k)
        if v is None or v == "":
            continue
        if ptype in _NUMERIC_TYPES:
            try:
                entry[k] = _coerce_numeric_value(v, ptype)
            except ValueError:
                pass

    return entry


def merge_overrides_into_strategy(
    strategy_cfg: Mapping[str, Any],
    overrides: list[Mapping[str, Any]] | None,
) -> dict[str, Any]:
    """Return a copy of `strategy_cfg` with `parameters` replaced by overrides.

    When `overrides` is None or empty, the original strategy_cfg is returned
    unchanged (no parameter editing happened in the UI).

    The merge is a FULL REPLACE of the `parameters` block — the override list
    is assumed to be the complete edited param set (it always is when coming
    from the dashboard, since the editor shows every param).
    """
    if not overrides:
        return dict(strategy_cfg) if isinstance(strategy_cfg, Mapping) else strategy_cfg

    from mt5.set_generator import _resolve_parameters

    base_specs = _resolve_parameters(strategy_cfg)
    out = dict(strategy_cfg)
    new_params: list[dict[str, Any]] = []
    for p in overrides:
        if not isinstance(p, Mapping):
            continue
        entry = _normalize_override_entry(p)
        if entry is None:
            continue
        base = base_specs.get(entry["name"], {})
        if not entry.get("optimize"):
            for k in ("start", "step", "stop"):
                if k not in entry and k in base:
                    entry[k] = base[k]
            if entry.get("type") == "enum" and "options" not in entry and base.get("options"):
                entry["options"] = base["options"]
        new_params.append(entry)
    out["parameters"] = new_params
    return out


def _coerce_to_spec_type(raw: Any, spec: Mapping[str, Any]) -> Any:
    """Coerce a candidate/OHLC value to the type declared in the strategy spec."""
    ptype = str(spec.get("type") or "float").lower()
    if raw is None or raw == "":
        return spec.get("default", spec.get("value"))
    if ptype == "bool":
        return _coerce_bool_value(raw)
    if ptype == "int":
        return _coerce_numeric_value(raw, "int")
    if ptype in _NUMERIC_TYPES:
        return _coerce_numeric_value(raw, ptype)
    if ptype == "enum":
        return str(raw)
    return raw


def build_full_candidate_params(
    strategy_cfg: Mapping[str, Any],
    candidate_params: Mapping[str, Any] | None,
) -> tuple["OrderedDict[str, dict[str, Any]]", dict[str, Any]]:
    """Merge OHLC candidate values into the full dashboard strategy parameter set.

    OHLC optimization reports only include optimized inputs. Tick/WFA backtests
    must still send every EA input (fixed dashboard values + optimized values).

    Returns:
        (fixed_specs, audit) where `fixed_specs` is an OrderedDict suitable for
        `mt5.set_generator.generate_fixed_set` (name -> {default, type}) and
        `audit` documents inherited vs overridden parameter names.
    """
    from collections import OrderedDict

    from mt5.set_generator import _resolve_parameters

    specs = _resolve_parameters(strategy_cfg)
    partial = dict(candidate_params or {})
    fixed: "OrderedDict[str, dict[str, Any]]" = OrderedDict()
    inherited: list[str] = []
    overridden: list[str] = []

    for name, spec in specs.items():
        base = dict(spec)
        ptype = str(base.get("type") or "float").lower()
        if name in partial:
            value = _coerce_to_spec_type(partial[name], base)
            overridden.append(name)
        else:
            value = base.get("default", base.get("value"))
            inherited.append(name)
        fixed[name] = {"default": value, "type": ptype}

    audit = {
        "total_params": len(fixed),
        "candidate_partial_count": len(partial),
        "inherited_from_dashboard": inherited,
        "overridden_by_ohlc": overridden,
    }
    return fixed, audit


def apply_test_params_to_strategy(
    strategy_cfg: Mapping[str, Any],
    ea_id: str,
    overrides: list[Mapping[str, Any]] | None,
) -> dict[str, Any]:
    """Merge dashboard param overrides into an already-loaded strategy config.

    When overrides are missing/empty, normalizes parameters through the same
    coerce path as the dashboard (fixes enum rows stored as type=bool in YAML).
    """
    if overrides:
        errors = validate_params(overrides)
        if errors:
            raise ConfigError("invalid param_overrides: " + "; ".join(errors))
        return merge_overrides_into_strategy(strategy_cfg, overrides)
    normalized = load_params_for_ea(ea_id)
    if normalized:
        return merge_overrides_into_strategy(strategy_cfg, normalized)
    return dict(strategy_cfg) if isinstance(strategy_cfg, Mapping) else strategy_cfg


# --- Saving back to YAML --------------------------------------------------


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


def save_params_to_yaml(
    ea_id: str,
    params: list[Mapping[str, Any]],
) -> Path:
    """Atomically rewrite strategies/<ea_id>/config.yaml with the new param list.

    Preserves every other top-level section of the YAML (strategy, universe,
    tester, etc.) — only `parameters:` is replaced.
    """
    errors = validate_params(params)
    if errors:
        raise ConfigError("Cannot save invalid params: " + "; ".join(errors))

    path = yaml_path_for_ea(ea_id)
    existing = load_yaml(path)
    out = dict(existing) if isinstance(existing, Mapping) else {}

    out["parameters"] = []
    for p in params:
        ptype = str(p.get("type") or "float").lower()
        if p.get("options") or _is_mql5_color_value(p.get("value")):
            ptype = "enum"
        entry: dict[str, Any] = {
            "name":     str(p["name"]),
            "type":     ptype,
            "value":    p.get("value"),
            "optimize": bool(p.get("optimize", False)),
        }
        source_type = p.get("source_type")
        if ptype == "enum" or p.get("options"):
            entry["source_type"] = "enum"
        elif ptype == "bool":
            entry["source_type"] = "bool"
        elif source_type:
            entry["source_type"] = source_type
        if p.get("options"):
            entry["options"] = p.get("options")
        if ptype in _NUMERIC_TYPES:
            for k in ("start", "step", "stop"):
                v = p.get(k)
                if v is not None and v != "":
                    entry[k] = v
        out["parameters"].append(entry)

    header = (
        f"# Strategy: {ea_id}\n"
        "# Last edited via the dashboard Settings page.\n\n"
    )
    yaml_str = yaml.safe_dump(
        out, sort_keys=False, default_flow_style=False, allow_unicode=True
    )
    _atomic_write(path, header + yaml_str)
    return path


def params_to_set_text(params: Mapping[str, Any] | list[Mapping[str, Any]]) -> str:
    """Format parameters as MT5 .set lines (Name=value)."""
    lines: list[str] = []
    if isinstance(params, Mapping) and not isinstance(params, list):
        items = sorted(params.items(), key=lambda kv: kv[0].lower())
        for name, value in items:
            lines.append(f"{name}={value}")
        return "\n".join(lines)
    for p in params:
        if not isinstance(p, Mapping):
            continue
        name = p.get("name")
        if not name:
            continue
        val = p.get("value")
        if val is None:
            continue
        lines.append(f"{name}={val}")
    return "\n".join(lines)
