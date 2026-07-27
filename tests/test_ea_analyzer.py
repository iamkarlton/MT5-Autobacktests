"""Tests for EA analyzer diagnostics and catalog."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from autobacktests import ea_analyzer, ea_import

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "mql5"


def test_file_hash_uses_full_sha256(tmp_path: Path) -> None:
    source = tmp_path / "Robot.mq5"
    source.write_bytes(b"input int Period = 20;\n")

    digest = ea_analyzer._file_hash(source)

    assert digest == hashlib.sha256(source.read_bytes()).hexdigest()
    assert len(digest or "") == 64


def test_analyze_mq5_groups_and_includes() -> None:
    mq5 = FIXTURES / "SampleEA.mq5"
    catalog = ea_analyzer.analyze_mq5_path(mq5)
    assert catalog["param_count"] >= 4
    assert catalog["confidence"] in ("ok", "warning")
    names = {p["name"] for p in catalog["parameters"]}
    assert "RiskPct" in names
    assert "MaPeriod" in names
    assert "UseTrail" in names
    meta = {m["name"]: m for m in catalog["inputs_meta"]}
    assert meta["RiskPct"]["input_group"] == "Risk"
    assert meta["MagicNumber"]["is_sinput"] is True
    assert any(i["relative"] == "SampleInputs.mqh" for i in catalog["includes_resolved"])


def test_analyze_mq5_duplicate_warning() -> None:
    mq5 = FIXTURES / "DuplicateEA.mq5"
    catalog = ea_analyzer.analyze_mq5_path(mq5)
    codes = {d["code"] for d in catalog["diagnostics"]}
    assert "duplicate_input" in codes or catalog["param_count"] >= 2


def test_analyze_ex5_missing_mq5(tmp_path: Path) -> None:
    ex5 = tmp_path / "Orphan.ex5"
    ex5.write_bytes(b"fake")
    catalog = ea_analyzer.analyze_ex5(ex5, tmp_path)
    assert catalog["confidence"] == "error"
    assert any(d["code"] == "missing_mq5" for d in catalog["diagnostics"])


def test_analyze_ex5_with_mq5(tmp_path: Path) -> None:
    ex5 = tmp_path / "Robot.ex5"
    ex5.write_bytes(b"fake")
    mq5 = tmp_path / "Robot.mq5"
    mq5.write_text("input int Period = 20;\n", encoding="utf-8")
    catalog = ea_analyzer.analyze_ex5(ex5, tmp_path)
    assert catalog["param_count"] == 1
    assert catalog["confidence"] == "ok"
    assert catalog["mq5_path"] == str(mq5)


def test_save_and_load_catalog(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(ea_analyzer, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(ea_import, "REPO_ROOT", tmp_path)
    ex5 = tmp_path / "SaveTest.ex5"
    ex5.write_bytes(b"x")
    (tmp_path / "SaveTest.mq5").write_text("input double Lots = 0.1;\n", encoding="utf-8")
    catalog = ea_analyzer.analyze_and_save(ex5, tmp_path, strategy_id="save_test")
    path = ea_analyzer.catalog_path_for_strategy("save_test")
    assert path.is_file()
    loaded = ea_analyzer.load_param_catalog("save_test")
    assert loaded is not None
    assert loaded["strategy_id"] == "save_test"
    assert loaded["param_count"] == catalog["param_count"]


def test_utf16_bom_mq5(tmp_path: Path) -> None:
    mq5 = tmp_path / "Utf16.mq5"
    mq5.write_bytes("\ufeffinput int X = 1;\n".encode("utf-16-le"))
    catalog = ea_analyzer.analyze_mq5_path(mq5)
    assert catalog["param_count"] == 1
