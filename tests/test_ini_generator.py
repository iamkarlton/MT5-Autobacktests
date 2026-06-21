"""Tests for src.mt5.ini_generator."""

from __future__ import annotations

import logging
import os
from datetime import date
from pathlib import Path

import pytest

from mt5.ini_generator import (
    _TEST_MODEL_MAP,
    generate_ini,
)
from utils.exceptions import ConfigError


# --- Helpers ---------------------------------------------------------------


def _job(**overrides) -> dict:
    base: dict = {
        "id": 123,
        "type": "optimization",
        "strategy": "strat_ma",
        "symbol": "EURUSD",
        "timeframe": "H1",
        "payload": {
            "ea_name": "ExampleEA",
            "start_date": "2020-01-01",
            "end_date": "2022-12-31",
            "optimization": True,
        },
    }
    base.update(overrides)
    return base


def _read_ini(path: Path) -> str:
    return path.read_text(encoding="utf-16")


def _kv(content: str) -> dict[str, str]:
    """Parse simple KEY=VALUE lines (after [Tester])."""
    out: dict[str, str] = {}
    for line in content.splitlines():
        if line.startswith(";") or line.startswith("[") or not line.strip():
            continue
        if "=" in line:
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
    return out


# --- Happy paths ----------------------------------------------------------


def test_generate_ini_optimization_happy_path(tmp_path: Path) -> None:
    ini = tmp_path / "input" / "config_job_123.ini"
    set_path = tmp_path / "input" / "params_job_123.set"
    report = tmp_path / "output" / "report_123_strat_ma_EURUSD_H1.html"

    out = generate_ini(_job(), ini, set_path, report)
    assert out == ini
    assert ini.is_file()
    content = _read_ini(ini)
    kv = _kv(content)
    # Canonical MT5 keys (without the legacy "Test" prefix).
    assert kv["Expert"] == "ExampleEA.ex5"
    assert kv["Symbol"] == "EURUSD"
    assert kv["Period"] == "H1"
    assert kv["Model"] == "1"  # default 1_min_ohlc
    assert kv["Optimization"] == "2"  # genetic
    assert kv["FromDate"] == "2020.01.01"
    assert kv["ToDate"] == "2022.12.31"
    assert kv["ReplaceReport"] == "1"
    assert kv["ShutdownTerminal"] == "1"
    assert ".set" in kv["ExpertParameters"]
    assert kv["ExpertParameters"].endswith("params_job_123.set")
    assert kv["Report"].endswith("report_123_strat_ma_EURUSD_H1.html")


def test_generate_ini_wfa_with_train_dates_only(tmp_path: Path) -> None:
    job = _job(
        type="wfa",
        payload={
            "ea_name": "ExampleEA",
            "train_start": "2020-01-01",
            "train_end": "2020-07-01",
            "test_start": "2020-07-01",
            "test_end": "2020-09-01",
            "cycle": 1,
        },
    )
    ini = tmp_path / "j.ini"
    generate_ini(job, ini, tmp_path / "p.set", tmp_path / "r.html")
    kv = _kv(_read_ini(ini))
    # Default WFA leg = train
    assert kv["FromDate"] == "2020.01.01"
    assert kv["ToDate"] == "2020.07.01"
    assert kv["Optimization"] == "0"  # no explicit optimization flag on WFA


def test_generate_ini_simple_backtest_sets_opt_zero(tmp_path: Path) -> None:
    job = _job(
        type="analysis",  # any non-optimization type
        payload={
            "ea_name": "ExampleEA",
            "start_date": "2020-01-01",
            "end_date": "2020-06-30",
        },
    )
    ini = tmp_path / "j.ini"
    generate_ini(job, ini, tmp_path / "p.set", tmp_path / "r.html")
    kv = _kv(_read_ini(ini))
    assert kv["Optimization"] == "0"


def test_generate_ini_stress_with_explicit_spread(tmp_path: Path) -> None:
    job = _job(
        type="stress",
        payload={
            "ea_name": "ExampleEA",
            "start_date": "2020-01-01",
            "end_date": "2020-06-30",
            "fixed_spread": 25,
        },
    )
    ini = tmp_path / "j.ini"
    generate_ini(job, ini, tmp_path / "p.set", tmp_path / "r.html")
    kv = _kv(_read_ini(ini))
    assert kv["FixedSpread"] == "25"


def test_generate_ini_stress_with_multiplier(tmp_path: Path) -> None:
    job = _job(
        type="stress",
        payload={
            "ea_name": "ExampleEA",
            "start_date": "2020-01-01",
            "end_date": "2020-06-30",
            "spread_multiplier": 2.5,
        },
    )
    ini = tmp_path / "j.ini"
    generate_ini(job, ini, tmp_path / "p.set", tmp_path / "r.html",
                 mt5_config={"base_spread": 10})
    kv = _kv(_read_ini(ini))
    assert kv["FixedSpread"] == "25"


# --- mt5_config layering --------------------------------------------------


def test_test_model_default_from_mt5_config(tmp_path: Path) -> None:
    job = _job()
    job["payload"].pop("optimization", None)
    ini = tmp_path / "j.ini"
    generate_ini(
        job, ini, tmp_path / "p.set", tmp_path / "r.html",
        mt5_config={"default_test_model": "every_tick"},
    )
    kv = _kv(_read_ini(ini))
    assert kv["Model"] == str(_TEST_MODEL_MAP["every_tick"])


def test_payload_test_model_overrides_mt5_config(tmp_path: Path) -> None:
    job = _job(payload={
        "ea_name": "ExampleEA",
        "start_date": "2020-01-01",
        "end_date": "2020-06-30",
        "test_model": "every_tick_real",
    })
    ini = tmp_path / "j.ini"
    generate_ini(
        job, ini, tmp_path / "p.set", tmp_path / "r.html",
        mt5_config={"default_test_model": "open_prices"},
    )
    assert _kv(_read_ini(ini))["Model"] == "4"


def test_mt5_config_adds_deposit_currency_leverage(tmp_path: Path) -> None:
    ini = tmp_path / "j.ini"
    generate_ini(
        _job(), ini, tmp_path / "p.set", tmp_path / "r.html",
        mt5_config={"deposit": 10000, "currency": "USD", "leverage": 100},
    )
    kv = _kv(_read_ini(ini))
    assert kv["Deposit"] == "10000"
    assert kv["Currency"] == "USD"
    assert kv["Leverage"] == "100"


def test_ea_name_from_mt5_config_if_payload_missing(tmp_path: Path) -> None:
    job = _job()
    job["payload"].pop("ea_name")
    ini = tmp_path / "j.ini"
    generate_ini(job, ini, tmp_path / "p.set", tmp_path / "r.html",
                 mt5_config={"ea_name": "GlobalEA"})
    assert _kv(_read_ini(ini))["Expert"] == "GlobalEA.ex5"


def test_ea_name_already_has_extension_kept(tmp_path: Path) -> None:
    job = _job()
    job["payload"]["ea_name"] = "MyEA.ex5"
    ini = tmp_path / "j.ini"
    generate_ini(job, ini, tmp_path / "p.set", tmp_path / "r.html")
    assert _kv(_read_ini(ini))["Expert"] == "MyEA.ex5"


def test_optimization_mode_string(tmp_path: Path) -> None:
    job = _job(payload={
        "ea_name": "ExampleEA",
        "start_date": "2020-01-01",
        "end_date": "2020-06-30",
        "optimization": "slow",
    })
    ini = tmp_path / "j.ini"
    generate_ini(job, ini, tmp_path / "p.set", tmp_path / "r.html")
    assert _kv(_read_ini(ini))["Optimization"] == "1"


# --- Validation -----------------------------------------------------------


@pytest.mark.parametrize(
    "missing", ["id", "type", "strategy", "symbol", "timeframe"]
)
def test_missing_required_field_raises(tmp_path: Path, missing: str) -> None:
    job = _job()
    job[missing] = None
    with pytest.raises(ConfigError, match=missing):
        generate_ini(job, tmp_path / "x.ini", tmp_path / "p.set", tmp_path / "r.html")


def test_missing_dates_raises(tmp_path: Path) -> None:
    job = _job(payload={"ea_name": "ExampleEA"})
    with pytest.raises(ConfigError, match="start_date / end_date"):
        generate_ini(job, tmp_path / "x.ini", tmp_path / "p.set", tmp_path / "r.html")


def test_missing_ea_name_raises(tmp_path: Path) -> None:
    job = _job()
    job["payload"].pop("ea_name")
    with pytest.raises(ConfigError, match="EA name missing"):
        generate_ini(job, tmp_path / "x.ini", tmp_path / "p.set", tmp_path / "r.html")


def test_unknown_test_model_raises(tmp_path: Path) -> None:
    job = _job(payload={
        "ea_name": "ExampleEA",
        "start_date": "2020-01-01",
        "end_date": "2020-06-30",
        "test_model": "tick_by_quark",
    })
    with pytest.raises(ConfigError, match="unknown test_model"):
        generate_ini(job, tmp_path / "x.ini", tmp_path / "p.set", tmp_path / "r.html")


def test_payload_must_be_mapping(tmp_path: Path) -> None:
    job = _job(payload=["nope"])  # type: ignore[arg-type]
    with pytest.raises(ConfigError, match="payload must be a mapping"):
        generate_ini(job, tmp_path / "x.ini", tmp_path / "p.set", tmp_path / "r.html")


# --- Format / encoding ----------------------------------------------------


def test_file_starts_with_utf16_bom(tmp_path: Path) -> None:
    ini = tmp_path / "j.ini"
    generate_ini(_job(), ini, tmp_path / "p.set", tmp_path / "r.html")
    raw = ini.read_bytes()
    # UTF-16 BOM is either FF FE (LE) or FE FF (BE). Python's "utf-16"
    # uses the platform's native byte order.
    assert raw[:2] in (b"\xff\xfe", b"\xfe\xff")


def test_dates_use_mt5_dot_format(tmp_path: Path) -> None:
    job = _job(payload={
        "ea_name": "ExampleEA",
        "start_date": date(2021, 3, 7),
        "end_date": date(2021, 11, 30),
    })
    ini = tmp_path / "j.ini"
    generate_ini(job, ini, tmp_path / "p.set", tmp_path / "r.html")
    kv = _kv(_read_ini(ini))
    assert kv["FromDate"] == "2021.03.07"
    assert kv["ToDate"] == "2021.11.30"


@pytest.mark.skipif(os.name != "nt", reason="CRLF check is Windows-specific")
def test_crlf_line_endings_on_windows(tmp_path: Path) -> None:
    ini = tmp_path / "j.ini"
    generate_ini(_job(), ini, tmp_path / "p.set", tmp_path / "r.html")
    raw = ini.read_bytes()
    # Strip BOM, then decode utf-16-le. Look for \r\n in the decoded text.
    decoded = raw[2:].decode("utf-16-le")
    assert "\r\n" in decoded


def test_paths_use_backslash_in_values(tmp_path: Path) -> None:
    ini = tmp_path / "j.ini"
    set_path = tmp_path / "deep" / "params_job_123.set"
    report = tmp_path / "out" / "report.html"
    generate_ini(_job(), ini, set_path, report)
    kv = _kv(_read_ini(ini))
    # Forward slashes should not appear in path-bearing values.
    for key in ("ExpertParameters", "Report"):
        assert "/" not in kv[key], f"forward slash leaked into {key}: {kv[key]}"


def test_log_message_emitted(tmp_path: Path, caplog) -> None:
    caplog.set_level(logging.INFO, logger="mt5.ini_generator")
    generate_ini(_job(), tmp_path / "j.ini", tmp_path / "p.set", tmp_path / "r.html")
    assert any("generated MT5 .ini" in rec.message for rec in caplog.records)


def test_parent_dir_created_if_missing(tmp_path: Path) -> None:
    nested = tmp_path / "a" / "b" / "c" / "job.ini"
    generate_ini(_job(), nested, tmp_path / "p.set", tmp_path / "r.html")
    assert nested.is_file()


# --- [TesterInputs] embedding (the section MT5 actually uses) -------------


def test_tester_inputs_section_embedded(tmp_path: Path) -> None:
    """MT5 reads optimization ranges from [TesterInputs] in the .ini, NOT
    from a separate .set referenced by ExpertParameters=. Without this
    section MT5 emits 'no optimized parameter selected'."""
    ini = tmp_path / "j.ini"
    inputs = [
        "TakeProfit=100||50||10||300||Y",
        "StopLoss=50||20||10||200||N",
        "UseTrailing=true",
    ]
    generate_ini(_job(), ini, tmp_path / "p.set", tmp_path / "r.html",
                 tester_inputs=inputs)
    content = _read_ini(ini)
    assert "[TesterInputs]" in content
    for line in inputs:
        assert line in content


def test_tester_inputs_accepts_multiline_string(tmp_path: Path) -> None:
    ini = tmp_path / "j.ini"
    generate_ini(_job(), ini, tmp_path / "p.set", tmp_path / "r.html",
                 tester_inputs="A=1\nB=2\n\nC=3")
    content = _read_ini(ini)
    assert "[TesterInputs]" in content
    for v in ("A=1", "B=2", "C=3"):
        assert v in content


def test_no_tester_inputs_section_when_none(tmp_path: Path) -> None:
    ini = tmp_path / "j.ini"
    generate_ini(_job(), ini, tmp_path / "p.set", tmp_path / "r.html")
    content = _read_ini(ini)
    assert "[TesterInputs]" not in content
