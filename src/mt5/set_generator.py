"""Generate the .set parameter file consumed by MT5's strategy tester.

A .set file is used in two modes:

1. Optimization: each line declares a range for the genetic optimizer.
       Name=default||step||start||stop||Y

2. Fixed (backtest, stress, WFA test leg): each line pins a single value.
       Name=value

Two YAML shapes are accepted for strategy parameters:

    parameters:
      MA_Period:
        default: 20
        start: 10
        step:  5
        stop:  80
        optimize: true
        type: int

    parameters:
      - name: MA_Period
        value: 20             # also accepted as 'default'
        start: 10
        step:  5
        stop:  80
        optimize: true
        type: int

Both forms preserve declaration order. Parameter names are written verbatim
(case preserved) — MT5 input names are case-sensitive.
"""

from __future__ import annotations

import logging
from collections import OrderedDict
from pathlib import Path
from typing import Any, Mapping

from utils.exceptions import ConfigError

log = logging.getLogger(__name__)


_VALID_TYPES = {"int", "float", "double", "bool", "string", "enum"}
_NUMERIC_TYPES = {"int", "float", "double"}
_DEFAULT_TYPE = "float"


# --- Value formatting -------------------------------------------------------


def _format_float(v: float) -> str:
    """Compact float rendering preserving precision, always with a decimal."""
    s = f"{v:.10g}"
    if "." not in s and "e" not in s and "E" not in s:
        s += ".0"
    return s


def _format_value(value: Any, type_hint: str | None) -> str:
    """Format a Python value into the textual form MT5 expects.

    `type_hint` wins over Python type inference. This matters for bool,
    because `isinstance(True, int) is True` in Python — without the hint a
    boolean typed as 'int' would render as "true" instead of "1".
    """
    hint = (type_hint or "").lower()
    if hint == "bool":
        return "true" if bool(value) else "false"
    if hint == "int":
        return str(int(value))
    if hint == "enum":
        return str(value)
    if hint in ("float", "double"):
        try:
            return _format_float(float(value))
        except (TypeError, ValueError):
            return str(value)
    if hint == "string":
        return str(value)
    # No / unknown hint — fall back to Python type.
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return _format_float(value)
    return str(value)


# --- Parameter loading ------------------------------------------------------


def _resolve_parameters(strategy_config: Mapping[str, Any]) -> "OrderedDict[str, dict]":
    """Return an ordered (name -> spec) mapping from the strategy config.

    Supports both the mapping form (key = name) and the list form (each entry
    has a `name` field). Order is preserved either way.
    """
    if not isinstance(strategy_config, Mapping):
        raise ConfigError("strategy_config must be a mapping")
    raw = strategy_config.get("parameters")
    if raw is None:
        raise ConfigError("strategy_config missing 'parameters'")

    out: "OrderedDict[str, dict]" = OrderedDict()
    if isinstance(raw, Mapping):
        for name, spec in raw.items():
            if not isinstance(spec, Mapping):
                raise ConfigError(f"parameter {name!r}: spec must be a mapping")
            out[str(name)] = dict(spec)
        return out

    if isinstance(raw, list):
        for entry in raw:
            if not isinstance(entry, Mapping):
                raise ConfigError(f"parameter entry must be a mapping: {entry!r}")
            name = entry.get("name")
            if not name:
                raise ConfigError(f"parameter entry missing 'name': {entry!r}")
            spec = {k: v for k, v in entry.items() if k != "name"}
            # The list form often uses 'value' instead of 'default'.
            if "default" not in spec and "value" in spec:
                spec["default"] = spec["value"]
            out[str(name)] = spec
        return out

    raise ConfigError("parameters must be a mapping or a list")


def _validate_spec(name: str, spec: Mapping[str, Any]) -> None:
    """Per-parameter validation. Raises ConfigError on the first problem."""
    if "default" not in spec:
        raise ConfigError(f"parameter {name!r}: missing 'default'")
    type_hint = (spec.get("type") or _DEFAULT_TYPE).lower()
    if type_hint not in _VALID_TYPES:
        raise ConfigError(
            f"parameter {name!r}: unknown type {type_hint!r} "
            f"(expected one of {sorted(_VALID_TYPES)})"
        )
    if not spec.get("optimize", False):
        return
    if type_hint not in _NUMERIC_TYPES:
        raise ConfigError(
            f"parameter {name!r}: optimize=true requires a numeric type, "
            f"got {type_hint!r}"
        )
    for required in ("start", "step", "stop"):
        if required not in spec:
            raise ConfigError(
                f"parameter {name!r}: optimize=true requires {required!r}"
            )
    try:
        start = float(spec["start"])
        stop = float(spec["stop"])
        step = float(spec["step"])
    except (TypeError, ValueError) as e:
        raise ConfigError(
            f"parameter {name!r}: start/step/stop must be numeric"
        ) from e
    if start >= stop:
        raise ConfigError(
            f"parameter {name!r}: start ({start}) must be < stop ({stop})"
        )
    if step <= 0:
        raise ConfigError(f"parameter {name!r}: step ({step}) must be > 0")


def _enum_stop_value(spec: Mapping[str, Any]) -> int:
    """MT5 uses 0..N index range for enum inputs in .set files."""
    options = spec.get("options") or []
    if options:
        first = options[0]
        label = str(first.get("value") if isinstance(first, Mapping) else first)
        if label.startswith("PERIOD_"):
            return 49153
        return max(0, len(options) - 1)
    return 49153


def _render_optimization_line(name: str, spec: Mapping[str, Any]) -> str:
    """Render one line in the format MT5 itself writes for genetic optimization.

    MT5 ignores dashboard values when fixed params are sent as ``Name=value``
    only — they must use the 5-field form with a trailing ``N`` (fixed) or
    ``Y`` (optimize), matching exports from the Strategy Tester GUI.
    """
    type_hint = (spec.get("type") or _DEFAULT_TYPE).lower()
    default = spec["default"]

    if spec.get("optimize", False):
        return (
            f"{name}="
            f"{_format_value(default, type_hint)}||"
            f"{_format_value(spec['start'], type_hint)}||"
            f"{_format_value(spec['step'], type_hint)}||"
            f"{_format_value(spec['stop'], type_hint)}||Y"
        )

    if type_hint == "string":
        return f"{name}={_format_value(default, type_hint)}"

    if type_hint == "bool":
        d = _format_value(default, type_hint)
        return f"{name}={d}||false||0||true||N"

    if type_hint == "enum":
        d = _format_value(default, type_hint)
        stop = _enum_stop_value(spec)
        return f"{name}={d}||0||0||{stop}||N"

    if type_hint in _NUMERIC_TYPES and all(k in spec for k in ("start", "step", "stop")):
        return (
            f"{name}="
            f"{_format_value(default, type_hint)}||"
            f"{_format_value(spec['start'], type_hint)}||"
            f"{_format_value(spec['step'], type_hint)}||"
            f"{_format_value(spec['stop'], type_hint)}||N"
        )

    return f"{name}={_format_value(default, type_hint)}"


def _render_line(name: str, spec: Mapping[str, Any]) -> str:
    """Single-value line for fixed (non-optimization) .set files."""
    type_hint = (spec.get("type") or _DEFAULT_TYPE).lower()
    return f"{name}={_format_value(spec['default'], type_hint)}"


# --- Writer -----------------------------------------------------------------


def _write(set_path: str | Path, lines: list[str]) -> Path:
    """Write `lines` to `set_path` as UTF-16 LE BOM. Parent dirs created on demand.

    MT5 writes its own .set files in UTF-16 LE BOM (same as .ini). Using
    plain UTF-8 made MT5 silently fail to parse the file ("no optimized
    parameter selected" even with valid Y flag). Matching MT5's own format
    is the safe bet.
    """
    p = Path(set_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    content = "\n".join(lines) + ("\n" if lines else "")
    p.write_text(content, encoding="utf-16")
    return p


# --- Public API -------------------------------------------------------------


def generate_optimization_set(
    strategy_config: Mapping[str, Any],
    set_path: str | Path,
) -> list[str]:
    """Write the .set used to launch a genetic optimization.

    Uses MT5's native 5-field ``value||start||step||stop||Y/N`` format so the
    terminal honours fixed inputs during genetic optimization (not only the
    ``||Y`` parameters).

    Returns the ordered list of parameter names written.
    """
    params = _resolve_parameters(strategy_config)
    if not params:
        raise ConfigError("strategy_config['parameters'] is empty")

    lines: list[str] = []
    written: list[str] = []
    for name, spec in params.items():
        _validate_spec(name, spec)
        lines.append(_render_optimization_line(name, spec))
        written.append(name)

    out = _write(set_path, lines)
    log.info("wrote optimization .set at %s (%d params)", out, len(written))
    return written


def generate_fixed_set(
    params: Mapping[str, Any],
    set_path: str | Path,
) -> list[str]:
    """Write a .set that pins every parameter to a fixed value.

    `params` is a flat {name: value} mapping. Values may also be a dict with
    `default` (or `value`) and `type` to control formatting — useful when the
    caller has already loaded full param specs.

    Returns the ordered list of parameter names written.
    """
    if not isinstance(params, Mapping):
        raise ConfigError("params must be a mapping")
    if not params:
        raise ConfigError("params is empty")

    lines: list[str] = []
    written: list[str] = []
    for name, value in params.items():
        if not name:
            raise ConfigError(f"empty parameter name: {name!r}")
        type_hint: str | None = None
        if isinstance(value, Mapping):
            if "default" in value:
                v = value["default"]
            elif "value" in value:
                v = value["value"]
            else:
                raise ConfigError(
                    f"parameter {name!r}: spec missing 'default' / 'value'"
                )
            type_hint = value.get("type")
        else:
            v = value
        lines.append(f"{name}={_format_value(v, type_hint)}")
        written.append(str(name))

    out = _write(set_path, lines)
    log.info("wrote fixed .set at %s (%d params)", out, len(written))
    return written


def generate_wfa_train_set(
    strategy_config: Mapping[str, Any],
    candidate_params: Mapping[str, Any] | None,
    set_path: str | Path,
) -> list[str]:
    """Write the .set used during the WFA train (re-optimization) leg.

    Behaves like `generate_optimization_set` but, for any parameter present
    in `candidate_params`, replaces its `default` with the candidate's value
    so the genetic search starts near the previously-selected optimum.
    Ranges (start/step/stop) and the optimize flag are unchanged.
    """
    params = _resolve_parameters(strategy_config)
    if not params:
        raise ConfigError("strategy_config['parameters'] is empty")
    candidate = candidate_params or {}
    if not isinstance(candidate, Mapping):
        raise ConfigError("candidate_params must be a mapping or None")

    lines: list[str] = []
    written: list[str] = []
    for name, spec in params.items():
        spec = dict(spec)
        if name in candidate:
            spec["default"] = candidate[name]
        _validate_spec(name, spec)
        lines.append(_render_optimization_line(name, spec))
        written.append(name)

    out = _write(set_path, lines)
    log.info(
        "wrote WFA-train .set at %s (%d params, %d candidate overrides)",
        out, len(written), sum(1 for n in written if n in candidate),
    )
    return written


def generate_stress_set(
    params: Mapping[str, Any],
    stress_config: Mapping[str, Any] | None,
    set_path: str | Path,
) -> list[str]:
    """Write a fixed .set for a stress test.

    The final parameter set is `params` overlaid with EA-side overrides from
    `stress_config['ea_overrides']` (or `['params']`). MT5-level shocks like
    spread/slippage are injected via the .ini file (Module 6), not here.
    """
    if not isinstance(params, Mapping):
        raise ConfigError("params must be a mapping")
    if stress_config is not None and not isinstance(stress_config, Mapping):
        raise ConfigError("stress_config must be a mapping or None")

    final: dict[str, Any] = dict(params)
    if stress_config:
        overrides = (
            stress_config.get("ea_overrides")
            or stress_config.get("params")
            or {}
        )
        if not isinstance(overrides, Mapping):
            raise ConfigError(
                "stress_config['ea_overrides'] / ['params'] must be a mapping"
            )
        final.update(overrides)

    return generate_fixed_set(final, set_path)
