"""Tests for MQL5 color input handling (clrYellow, etc.)."""

from __future__ import annotations

from pathlib import Path

import pytest

from autobacktests import ea_import
from autobacktests.params import load_params_for_ea
from mt5.set_generator import generate_optimization_set


def test_parse_mq5_color_input(tmp_path: Path) -> None:
    mq5 = tmp_path / "ColorEA.mq5"
    mq5.write_text(
        "input color Couleur_VWAP = clrYellow;\n"
        "input int Lots = 1;\n",
        encoding="utf-8",
    )
    params = ea_import.parse_mq5_inputs(str(mq5))
    color = next(p for p in params if p["name"] == "Couleur_VWAP")
    assert color["type"] == "enum"
    assert color["source_type"] == "enum"
    assert color["value"] == "clrYellow"
    assert len(color["options"]) > 0
    assert any(o["value"] == "clrYellow" for o in color["options"])


def test_set_generator_enum_color(tmp_path: Path) -> None:
    cfg = {
        "parameters": [
            {
                "name": "Couleur_VWAP",
                "type": "enum",
                "value": "clrYellow",
                "optimize": False,
            },
        ],
    }
    p = tmp_path / "params.set"
    generate_optimization_set(cfg, p)
    text = p.read_text(encoding="utf-16")
    assert "Couleur_VWAP=clrYellow" in text


def test_set_generator_float_clr_fallback(tmp_path: Path) -> None:
    """Stale YAML with type float + clr* still writes .set without crashing."""
    cfg = {
        "parameters": [
            {
                "name": "Couleur_VWAP",
                "type": "float",
                "value": "clrYellow",
                "optimize": False,
            },
        ],
    }
    p = tmp_path / "params.set"
    generate_optimization_set(cfg, p)
    text = p.read_text(encoding="utf-16")
    assert "Couleur_VWAP=clrYellow" in text


def test_load_params_coerces_clr_from_yaml(tmp_path: Path, monkeypatch) -> None:
    strat_dir = tmp_path / "strategies" / "color_ea"
    strat_dir.mkdir(parents=True)
    yaml_path = strat_dir / "config.yaml"
    yaml_path.write_text(
        "strategy:\n  id: color_ea\nparameters:\n"
        "  - name: Couleur_VWAP\n    type: float\n    value: clrDodgerBlue\n"
        "    optimize: false\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(
        "autobacktests.params.REPO_ROOT", tmp_path, raising=False
    )
    params = load_params_for_ea("color_ea")
    p = next(x for x in params if x["name"] == "Couleur_VWAP")
    assert p["type"] == "enum"
    assert p["source_type"] == "enum"
    assert p["value"] == "clrDodgerBlue"
    assert p.get("options")
