"""Tests for src.utils.config_loader."""

from __future__ import annotations

from pathlib import Path

import pytest

from utils.config_loader import (
    REPO_ROOT,
    load_filters_config,
    load_global_config,
    load_mt5_instances_config,
    load_pipeline_config,
    load_scoring_config,
    load_strategy_config,
    load_wfa_config,
    load_yaml,
    validate_required_keys,
)
from utils.exceptions import ConfigError


def test_repo_root_points_to_project() -> None:
    assert (REPO_ROOT / "config" / "global.yaml").is_file()


def test_load_yaml_missing_file(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="not found"):
        load_yaml(tmp_path / "nope.yaml")


def test_load_yaml_invalid_top_level(tmp_path: Path) -> None:
    bad = tmp_path / "list.yaml"
    bad.write_text("- a\n- b\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="mapping"):
        load_yaml(bad)


def test_load_yaml_invalid_syntax(tmp_path: Path) -> None:
    bad = tmp_path / "bad.yaml"
    bad.write_text("a: : b\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="Invalid YAML"):
        load_yaml(bad)


def test_load_yaml_empty_file_returns_empty_dict(tmp_path: Path) -> None:
    p = tmp_path / "empty.yaml"
    p.write_text("", encoding="utf-8")
    assert load_yaml(p) == {}


def test_load_global_config_loads() -> None:
    cfg = load_global_config()
    assert "workers" in cfg
    assert "paths" in cfg


def test_load_wfa_scoring_filters_mt5() -> None:
    assert "window" in load_wfa_config()
    assert "weights" in load_scoring_config()
    assert "trades" in load_filters_config()
    assert "instances" in load_mt5_instances_config()


def test_load_strategy_config_by_name() -> None:
    cfg = load_strategy_config("example_strategy")
    assert cfg["strategy"]["id"] == "example_strategy"


def test_load_strategy_config_by_path() -> None:
    p = REPO_ROOT / "strategies" / "example_strategy" / "config.yaml"
    cfg = load_strategy_config(p)
    assert cfg["strategy"]["id"] == "example_strategy"


def test_load_strategy_config_unknown_raises() -> None:
    with pytest.raises(ConfigError, match="Strategy config not found"):
        load_strategy_config("nope_strategy_does_not_exist")


def test_validate_required_keys_ok() -> None:
    cfg = {"a": 1, "b": 2, "c": 3}
    assert validate_required_keys(cfg, ["a", "b"]) is cfg


def test_validate_required_keys_missing() -> None:
    with pytest.raises(ConfigError, match="Missing required config keys"):
        validate_required_keys({"a": 1}, ["a", "missing"])


def test_validate_required_keys_rejects_non_dict() -> None:
    with pytest.raises(ConfigError, match="mapping"):
        validate_required_keys(["not", "a", "dict"], ["a"])  # type: ignore[arg-type]


# --- Pipeline v2 config -----------------------------------------------------


def test_load_pipeline_config_from_global_yaml() -> None:
    """The real config/global.yaml should produce a well-formed pipeline dict."""
    p = load_pipeline_config()
    assert p["version"] == 2
    assert p["screening"]["test_model"] == "1_min_ohlc"
    assert p["validation"]["test_model"] == "every_tick_real"


def test_load_pipeline_config_defaults_when_missing(monkeypatch) -> None:
    """If global.yaml has no pipeline section, defaults must still kick in."""
    monkeypatch.setattr(
        "utils.config_loader.load_global_config",
        lambda: {"project": {"name": "x"}},
    )
    p = load_pipeline_config()
    assert p["version"] == 2
    assert p["screening"]["test_model"] == "1_min_ohlc"
    assert p["validation"]["test_model"] == "every_tick_real"


def test_load_pipeline_config_partial_override(monkeypatch) -> None:
    """A partial pipeline block fills in only the missing pieces with defaults."""
    monkeypatch.setattr(
        "utils.config_loader.load_global_config",
        lambda: {"pipeline": {"screening": {"test_model": "every_tick"}}},
    )
    p = load_pipeline_config()
    # Overridden by user
    assert p["screening"]["test_model"] == "every_tick"
    # Falls back to default
    assert p["validation"]["test_model"] == "every_tick_real"


def test_load_pipeline_config_survives_load_failure(monkeypatch) -> None:
    """load_global_config raising ConfigError → defaults, never crash."""
    def _boom():
        raise ConfigError("simulated")
    monkeypatch.setattr("utils.config_loader.load_global_config", _boom)
    p = load_pipeline_config()
    assert p["version"] == 2
    assert p["screening"]["test_model"] == "1_min_ohlc"
