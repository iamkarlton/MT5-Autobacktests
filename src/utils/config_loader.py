"""YAML configuration loaders.

All loaders resolve paths relative to the project root (the parent of
`src/`) so they work the same whether called from a script, a test or
the dashboard.

Public functions:
- load_yaml(path)
- load_global_config()
- load_strategy_config(name_or_path)
- load_wfa_config()
- load_scoring_config()
- load_filters_config()
- load_mt5_instances_config()      (bonus, mirrors load_*_config)
- validate_required_keys(config, required_keys)
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable

import yaml

from .exceptions import ConfigError


REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = REPO_ROOT / "config"
STRATEGIES_DIR = REPO_ROOT / "strategies"


# --- Low-level loader -------------------------------------------------------


def load_yaml(path: str | Path) -> dict[str, Any]:
    """Load a YAML file and return its top-level mapping.

    Args:
        path: absolute path, or path relative to the project root.

    Raises:
        ConfigError: if the file is missing, unreadable, malformed, or its
            top-level value isn't a mapping.
    """
    p = Path(path)
    if not p.is_absolute():
        p = REPO_ROOT / p
    if not p.is_file():
        raise ConfigError(f"YAML file not found: {p}")
    try:
        with p.open("r", encoding="utf-8") as fh:
            data = yaml.safe_load(fh)
    except yaml.YAMLError as e:
        raise ConfigError(f"Invalid YAML in {p}: {e}") from e

    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ConfigError(
            f"Top-level YAML in {p} must be a mapping, got {type(data).__name__}"
        )
    return data


# --- Standard loaders -------------------------------------------------------


def load_global_config() -> dict[str, Any]:
    """Load `config/global.yaml`."""
    return load_yaml(CONFIG_DIR / "global.yaml")


# Defaults applied when the global.yaml is missing the `pipeline` section or
# any of its sub-keys. These also drive the contract for new strategies — a
# strategy with no `tester.model` of its own inherits these.
_PIPELINE_DEFAULTS: dict[str, Any] = {
    "version": 2,
    "screening":  {"test_model": "1_min_ohlc"},
    "validation": {"test_model": "every_tick_real"},
}


def load_pipeline_config() -> dict[str, Any]:
    """Return the `pipeline:` section of global.yaml, with safe defaults.

    Shape:
        {
          "version": 2,
          "screening":  {"test_model": "1_min_ohlc"},
          "validation": {"test_model": "every_tick_real"},
        }

    Missing keys fall back to the v2 defaults. A missing file or missing
    `pipeline:` block also yields v2 defaults so legacy installs keep running.
    """
    try:
        cfg = load_global_config()
    except ConfigError:
        return dict(_PIPELINE_DEFAULTS)
    raw = cfg.get("pipeline") if isinstance(cfg, dict) else None
    if not isinstance(raw, dict):
        return dict(_PIPELINE_DEFAULTS)

    out: dict[str, Any] = {"version": int(raw.get("version", _PIPELINE_DEFAULTS["version"]))}
    for stage in ("screening", "validation"):
        stage_cfg = raw.get(stage)
        defaults = _PIPELINE_DEFAULTS[stage]
        if isinstance(stage_cfg, dict):
            out[stage] = {
                "test_model": str(stage_cfg.get("test_model", defaults["test_model"])),
            }
        else:
            out[stage] = dict(defaults)
    return out


def load_wfa_config() -> dict[str, Any]:
    """Load `config/wfa.yaml`."""
    return load_yaml(CONFIG_DIR / "wfa.yaml")


def load_scoring_config() -> dict[str, Any]:
    """Load `config/scoring.yaml`."""
    return load_yaml(CONFIG_DIR / "scoring.yaml")


def load_filters_config() -> dict[str, Any]:
    """Load `config/filters.yaml`."""
    return load_yaml(CONFIG_DIR / "filters.yaml")


def load_mt5_instances_config() -> dict[str, Any]:
    """Load `config/mt5_instances.yaml`."""
    return load_yaml(CONFIG_DIR / "mt5_instances.yaml")


def load_strategy_config(name_or_path: str | Path) -> dict[str, Any]:
    """Load a strategy config.

    Accepts either:
    - a strategy id (folder name under `strategies/`), or
    - a direct path to a `config.yaml`.
    """
    p = Path(name_or_path)
    candidates: list[Path] = []
    if p.suffix in (".yaml", ".yml") and p.is_file():
        candidates.append(p)
    elif p.is_absolute() or len(p.parts) > 1:
        candidates.extend([p, p / "config.yaml"])
    else:
        candidates.append(STRATEGIES_DIR / str(name_or_path) / "config.yaml")

    for candidate in candidates:
        if candidate.is_file():
            return load_yaml(candidate)

    raise ConfigError(
        f"Strategy config not found for {name_or_path!r} "
        f"(searched: {[str(c) for c in candidates]})"
    )


# --- Validation -------------------------------------------------------------


def validate_required_keys(
    config: dict[str, Any],
    required_keys: Iterable[str],
) -> dict[str, Any]:
    """Ensure every key in `required_keys` is present at the top level.

    Returns the config unchanged on success.
    Raises ConfigError listing the missing keys otherwise.
    """
    if not isinstance(config, dict):
        raise ConfigError(
            f"validate_required_keys: config must be a mapping, "
            f"got {type(config).__name__}"
        )
    missing = [k for k in required_keys if k not in config]
    if missing:
        raise ConfigError(f"Missing required config keys: {missing}")
    return config
