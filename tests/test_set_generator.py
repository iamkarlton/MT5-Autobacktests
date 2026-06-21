"""Tests for src.mt5.set_generator."""

from __future__ import annotations

from collections import OrderedDict
from pathlib import Path

import pytest

from mt5.set_generator import (
    generate_fixed_set,
    generate_optimization_set,
    generate_stress_set,
    generate_wfa_train_set,
)
from utils.exceptions import ConfigError


# --- Helpers ---------------------------------------------------------------


def _strategy_mapping_form() -> dict:
    return {
        "strategy": {"name": "strat_ma", "expert_file": "StratMA.ex5"},
        "parameters": OrderedDict(
            [
                ("MA_Period", {
                    "default": 20, "start": 10, "stop": 80, "step": 5,
                    "optimize": True, "type": "int",
                }),
                ("RiskPercent", {
                    "default": 1.0, "start": 0.5, "stop": 2.0, "step": 0.25,
                    "optimize": True, "type": "float",
                }),
                ("UseTrailing", {
                    "default": True, "optimize": False, "type": "bool",
                }),
            ]
        ),
    }


def _strategy_list_form() -> dict:
    return {
        "strategy": {"id": "example_strategy"},
        "parameters": [
            {"name": "TakeProfit", "type": "int", "value": 100,
             "start": 50, "step": 10, "stop": 300, "optimize": True},
            {"name": "StopLoss", "type": "int", "value": 50,
             "start": 20, "step": 10, "stop": 200, "optimize": True},
            {"name": "UseTrailing", "type": "bool", "value": True,
             "optimize": False},
        ],
    }


def _read_set(path: Path) -> list[str]:
    # MT5 expects UTF-16 LE BOM for .set files (it's what MT5 itself produces).
    text = path.read_text(encoding="utf-16")
    return [line for line in text.splitlines() if line.strip()]


def _kv_pair(line: str) -> tuple[str, str]:
    k, _, v = line.partition("=")
    return k, v


# --- generate_optimization_set --------------------------------------------


def test_optimization_mapping_form(tmp_path: Path) -> None:
    p = tmp_path / "params.set"
    names = generate_optimization_set(_strategy_mapping_form(), p)
    assert names == ["MA_Period", "RiskPercent", "UseTrailing"]
    lines = _read_set(p)
    # MT5 canonical: value || start || step || stop || Y
    assert lines[0] == "MA_Period=20||10||5||80||Y"
    assert lines[1] == "RiskPercent=1.0||0.5||0.25||2.0||Y"
    assert lines[2] == "UseTrailing=true||false||0||true||N"


def test_optimization_list_form(tmp_path: Path) -> None:
    p = tmp_path / "params.set"
    names = generate_optimization_set(_strategy_list_form(), p)
    assert names == ["TakeProfit", "StopLoss", "UseTrailing"]
    lines = _read_set(p)
    assert lines[0] == "TakeProfit=100||50||10||300||Y"
    assert lines[1] == "StopLoss=50||20||10||200||Y"
    assert lines[2] == "UseTrailing=true||false||0||true||N"


def test_optimization_preserves_order(tmp_path: Path) -> None:
    cfg = {
        "parameters": OrderedDict(
            [
                ("Zebra", {"default": 1, "optimize": False, "type": "int"}),
                ("Alpha", {"default": 2, "optimize": False, "type": "int"}),
                ("MidCase", {"default": 3, "optimize": False, "type": "int"}),
            ]
        )
    }
    p = tmp_path / "p.set"
    names = generate_optimization_set(cfg, p)
    assert names == ["Zebra", "Alpha", "MidCase"]
    lines = _read_set(p)
    assert [_kv_pair(l)[0] for l in lines] == names


def test_optimization_preserves_name_case(tmp_path: Path) -> None:
    cfg = {"parameters": {"MA_Period": {"default": 5,
                                         "optimize": False, "type": "int"}}}
    p = tmp_path / "p.set"
    generate_optimization_set(cfg, p)
    assert _read_set(p)[0].startswith("MA_Period=")


def test_optimization_mixed_optimize_flags(tmp_path: Path) -> None:
    cfg = {
        "parameters": OrderedDict([
            ("A", {"default": 10, "start": 5, "stop": 50, "step": 5,
                   "optimize": True, "type": "int"}),
            ("B", {"default": 99, "optimize": False, "type": "int"}),
        ])
    }
    p = tmp_path / "p.set"
    generate_optimization_set(cfg, p)
    lines = _read_set(p)
    # value || start || step || stop || Y (start and step equal here, so order-invariant)
    assert lines[0] == "A=10||5||5||50||Y"
    assert lines[1] == "B=99"


def test_optimization_returns_names_list(tmp_path: Path) -> None:
    names = generate_optimization_set(_strategy_mapping_form(), tmp_path / "p.set")
    assert isinstance(names, list)
    assert all(isinstance(n, str) for n in names)


def test_optimization_matches_mt5_native_fixed_format(tmp_path: Path) -> None:
    """Fixed params must use value||start||step||stop||N like MT5 GUI exports."""
    cfg = {
        "parameters": [
            {
                "name": "EntryTimeframe",
                "type": "enum",
                "value": "PERIOD_H1",
                "optimize": False,
                "options": [{"value": "PERIOD_M5"}, {"value": "PERIOD_H1"}],
            },
            {
                "name": "FlatMinutesBeforeClose",
                "type": "int",
                "value": 10,
                "start": 5,
                "step": 1,
                "stop": 15,
                "optimize": False,
            },
            {
                "name": "RiskPerTradePct",
                "type": "float",
                "value": 0.6,
                "start": 0.3,
                "step": 0.06,
                "stop": 0.9,
                "optimize": True,
            },
        ]
    }
    p = tmp_path / "p.set"
    generate_optimization_set(cfg, p)
    lines = _read_set(p)
    assert lines[0] == "EntryTimeframe=PERIOD_H1||0||0||49153||N"
    assert lines[1] == "FlatMinutesBeforeClose=10||5||1||15||N"
    assert lines[2] == "RiskPerTradePct=0.6||0.3||0.06||0.9||Y"


# --- generate_fixed_set ----------------------------------------------------


def test_fixed_set_basic(tmp_path: Path) -> None:
    p = tmp_path / "p.set"
    names = generate_fixed_set(
        OrderedDict([("MA_Period", 20), ("RiskPercent", 1.5), ("UseTrailing", True)]),
        p,
    )
    assert names == ["MA_Period", "RiskPercent", "UseTrailing"]
    lines = _read_set(p)
    assert lines == ["MA_Period=20", "RiskPercent=1.5", "UseTrailing=true"]


def test_fixed_set_with_spec_dicts(tmp_path: Path) -> None:
    # Caller may pass full spec dicts (with default+type) rather than raw values.
    p = tmp_path / "p.set"
    generate_fixed_set(
        OrderedDict([
            ("X", {"default": 1.0, "type": "float"}),
            ("Y", {"value": 5, "type": "int"}),
        ]),
        p,
    )
    assert _read_set(p) == ["X=1.0", "Y=5"]


def test_fixed_set_rejects_non_mapping(tmp_path: Path) -> None:
    with pytest.raises(ConfigError):
        generate_fixed_set([("A", 1)], tmp_path / "p.set")  # type: ignore[arg-type]


def test_fixed_set_rejects_empty(tmp_path: Path) -> None:
    with pytest.raises(ConfigError):
        generate_fixed_set({}, tmp_path / "p.set")


def test_fixed_set_spec_missing_value(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="missing 'default'"):
        generate_fixed_set({"X": {"type": "int"}}, tmp_path / "p.set")


# --- generate_wfa_train_set -----------------------------------------------


def test_wfa_train_uses_candidate_as_new_default(tmp_path: Path) -> None:
    cfg = _strategy_mapping_form()
    candidate = {"MA_Period": 35}  # override one default
    p = tmp_path / "p.set"
    generate_wfa_train_set(cfg, candidate, p)
    lines = _read_set(p)
    # Range unchanged, default = candidate value.
    assert lines[0] == "MA_Period=35||10||5||80||Y"
    # The other params keep their strategy default.
    assert lines[1] == "RiskPercent=1.0||0.5||0.25||2.0||Y"


def test_wfa_train_with_no_candidate_matches_optimization_set(tmp_path: Path) -> None:
    cfg = _strategy_mapping_form()
    a = tmp_path / "a.set"
    b = tmp_path / "b.set"
    generate_optimization_set(cfg, a)
    generate_wfa_train_set(cfg, None, b)
    assert _read_set(a) == _read_set(b)


def test_wfa_train_rejects_bad_candidate_type(tmp_path: Path) -> None:
    with pytest.raises(ConfigError):
        generate_wfa_train_set(
            _strategy_mapping_form(),
            [("MA_Period", 30)],  # type: ignore[arg-type]
            tmp_path / "p.set",
        )


def test_wfa_train_ignores_candidate_keys_unknown_to_strategy(tmp_path: Path) -> None:
    cfg = _strategy_mapping_form()
    p = tmp_path / "p.set"
    names = generate_wfa_train_set(cfg, {"UnknownParam": 42}, p)
    assert "UnknownParam" not in names
    # Strategy's three params still all there.
    assert names == ["MA_Period", "RiskPercent", "UseTrailing"]


# --- generate_stress_set ---------------------------------------------------


def test_stress_set_basic(tmp_path: Path) -> None:
    params = OrderedDict([("MA_Period", 20), ("RiskPercent", 1.0)])
    p = tmp_path / "p.set"
    generate_stress_set(params, None, p)
    assert _read_set(p) == ["MA_Period=20", "RiskPercent=1.0"]


def test_stress_set_ea_overrides(tmp_path: Path) -> None:
    params = OrderedDict([("MA_Period", 20), ("RiskPercent", 1.0)])
    p = tmp_path / "p.set"
    generate_stress_set(
        params,
        {"ea_overrides": {"SlippagePips": 5, "RiskPercent": 0.5}},
        p,
    )
    lines = _read_set(p)
    # RiskPercent overridden, SlippagePips appended.
    assert "RiskPercent=0.5" in lines
    assert "SlippagePips=5" in lines
    assert "MA_Period=20" in lines


def test_stress_set_alt_overrides_key(tmp_path: Path) -> None:
    p = tmp_path / "p.set"
    generate_stress_set({"A": 1}, {"params": {"B": 2}}, p)
    lines = _read_set(p)
    assert "A=1" in lines
    assert "B=2" in lines


def test_stress_set_rejects_bad_overrides(tmp_path: Path) -> None:
    with pytest.raises(ConfigError):
        generate_stress_set({"A": 1}, {"ea_overrides": [("B", 2)]}, tmp_path / "p.set")


# --- Validation ------------------------------------------------------------


def test_validation_missing_default(tmp_path: Path) -> None:
    cfg = {"parameters": {"X": {"optimize": False, "type": "int"}}}
    with pytest.raises(ConfigError, match="missing 'default'"):
        generate_optimization_set(cfg, tmp_path / "p.set")


def test_validation_start_not_less_than_stop(tmp_path: Path) -> None:
    cfg = {"parameters": {"X": {
        "default": 10, "start": 50, "stop": 50, "step": 1,
        "optimize": True, "type": "int",
    }}}
    with pytest.raises(ConfigError, match="start"):
        generate_optimization_set(cfg, tmp_path / "p.set")


def test_validation_step_must_be_positive(tmp_path: Path) -> None:
    cfg = {"parameters": {"X": {
        "default": 10, "start": 1, "stop": 50, "step": 0,
        "optimize": True, "type": "int",
    }}}
    with pytest.raises(ConfigError, match="step"):
        generate_optimization_set(cfg, tmp_path / "p.set")


def test_validation_optimize_requires_range(tmp_path: Path) -> None:
    cfg = {"parameters": {"X": {
        "default": 10, "start": 1, "step": 1,
        "optimize": True, "type": "int",
    }}}
    with pytest.raises(ConfigError, match="stop"):
        generate_optimization_set(cfg, tmp_path / "p.set")


def test_validation_bool_cannot_be_optimized(tmp_path: Path) -> None:
    cfg = {"parameters": {"Flag": {
        "default": True, "start": 0, "stop": 1, "step": 1,
        "optimize": True, "type": "bool",
    }}}
    with pytest.raises(ConfigError, match="numeric type"):
        generate_optimization_set(cfg, tmp_path / "p.set")


def test_validation_unknown_type(tmp_path: Path) -> None:
    cfg = {"parameters": {"X": {
        "default": 10, "optimize": False, "type": "complex",
    }}}
    with pytest.raises(ConfigError, match="unknown type"):
        generate_optimization_set(cfg, tmp_path / "p.set")


def test_validation_empty_parameters(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="empty"):
        generate_optimization_set({"parameters": {}}, tmp_path / "p.set")


def test_validation_missing_parameters_key(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="parameters"):
        generate_optimization_set({"strategy": {"name": "x"}}, tmp_path / "p.set")


# --- Type formatting -------------------------------------------------------


def test_int_format(tmp_path: Path) -> None:
    p = tmp_path / "p.set"
    generate_fixed_set(OrderedDict([("X", 42)]), p)
    assert _read_set(p) == ["X=42"]


def test_float_format_keeps_decimal(tmp_path: Path) -> None:
    p = tmp_path / "p.set"
    generate_fixed_set(OrderedDict([("X", 1.0), ("Y", 0.25)]), p)
    lines = _read_set(p)
    assert "X=1.0" in lines
    assert "Y=0.25" in lines


def test_bool_format_with_type_hint(tmp_path: Path) -> None:
    p = tmp_path / "p.set"
    # Pass via a spec dict so the type hint applies.
    generate_fixed_set(
        OrderedDict([
            ("Flag", {"default": True, "type": "bool"}),
            ("CountAsInt", {"default": True, "type": "int"}),
        ]),
        p,
    )
    lines = _read_set(p)
    assert "Flag=true" in lines
    assert "CountAsInt=1" in lines  # type hint wins over Python's True


def test_string_format(tmp_path: Path) -> None:
    p = tmp_path / "p.set"
    generate_fixed_set(OrderedDict([("Tag", "abc")]), p)
    assert _read_set(p) == ["Tag=abc"]


# --- File / directory behaviour --------------------------------------------


def test_parent_dir_created(tmp_path: Path) -> None:
    p = tmp_path / "deep" / "nested" / "p.set"
    generate_fixed_set({"X": 1}, p)
    assert p.is_file()


def test_file_is_utf16_with_bom(tmp_path: Path) -> None:
    """MT5 saves its own .set files in UTF-16 LE BOM; matching avoids the
    "no optimized parameter selected" error caused by a UTF-8 .set that MT5
    silently rejects."""
    p = tmp_path / "p.set"
    generate_fixed_set({"X": 1}, p)
    raw = p.read_bytes()
    assert raw[:2] in (b"\xff\xfe", b"\xfe\xff")  # UTF-16 BOM present
