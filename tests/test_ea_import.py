"""Tests for EA import and .set / .mq5 parsing."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from autobacktests import ea_import
from utils.exceptions import ConfigError


def test_parse_set_optimized_and_fixed(tmp_path: Path) -> None:
    set_file = tmp_path / "test.set"
    set_file.write_text(
        "Lots=0.10||0.01||0.01||1.00||Y\n"
        "MagicNumber=12345\n",
        encoding="utf-8",
    )
    params = ea_import.parse_set_file(str(set_file))
    assert len(params) == 2
    lots = params[0]
    assert lots["name"] == "Lots"
    assert lots["optimize"] is True
    assert lots["start"] == "0.01"
    magic = params[1]
    assert magic["name"] == "MagicNumber"
    assert magic["optimize"] is False


def test_parse_mq5_inputs(tmp_path: Path) -> None:
    mq5 = tmp_path / "Sample.mq5"
    mq5.write_text(
        "input int    MaPeriod = 50;\n"
        "input double RiskPct = 1.5;\n"
        "input bool   UseTrail = true;\n",
        encoding="utf-8",
    )
    params = ea_import.parse_mq5_inputs(str(mq5))
    assert len(params) == 3
    names = {p["name"] for p in params}
    assert names == {"MaPeriod", "RiskPct", "UseTrail"}
    by_name = {p["name"]: p for p in params}
    assert by_name["MaPeriod"]["type"] == "int"
    assert by_name["MaPeriod"]["value"] == 50
    assert by_name["UseTrail"]["type"] == "bool"
    assert by_name["UseTrail"]["value"] is True
    assert by_name["MaPeriod"]["start"] is not None
    assert by_name["MaPeriod"]["stop"] is not None


def test_create_strategy_from_ex5(tmp_path: Path, monkeypatch) -> None:
    strategies_root = tmp_path / "strategies"
    strategies_root.mkdir()
    monkeypatch.setattr(ea_import, "REPO_ROOT", tmp_path)

    ex5 = tmp_path / "MyRobot.ex5"
    ex5.write_bytes(b"fake")

    result = ea_import.create_strategy_from_paths(
        ea_path=str(ex5),
        strategy_id="my_robot",
        parameters=[
            {
                "name": "Lots",
                "type": "float",
                "value": 0.1,
                "start": 0.01,
                "step": 0.01,
                "stop": 1.0,
                "optimize": True,
            }
        ],
    )
    assert result["strategy_id"] == "my_robot"
    cfg_path = strategies_root / "my_robot" / "config.yaml"
    assert cfg_path.is_file()
    cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    assert cfg["strategy"]["ea_name"] == "MyRobot.ex5"
    assert cfg["strategy"]["ea_path"] == str(ex5.resolve())
    assert len(cfg["parameters"]) == 1


def test_list_strategy_summaries(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(ea_import, "REPO_ROOT", tmp_path)
    folder = tmp_path / "strategies" / "demo_ea"
    folder.mkdir(parents=True)
    (folder / "config.yaml").write_text(
        "strategy:\n  id: demo_ea\n  ea_name: Demo.ex5\n  ea_path: C:/x/Demo.ex5\n"
        "parameters:\n  - name: A\n    type: int\n    value: 1\n    optimize: false\n",
        encoding="utf-8",
    )
    rows = ea_import.list_strategy_summaries()
    assert len(rows) == 1
    assert rows[0]["id"] == "demo_ea"
    assert rows[0]["param_count"] == 1


def test_normalize_ea_path_missing_raises(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="not found"):
        ea_import.normalize_ea_path(str(tmp_path / "nope.ex5"))


def test_scan_ea_folder_recursive(tmp_path: Path) -> None:
    sub = tmp_path / "pack" / "nested"
    sub.mkdir(parents=True)
    (tmp_path / "RootEA.ex5").write_bytes(b"1")
    (sub / "NestedEA.ex5").write_bytes(b"2")
    found = ea_import.scan_ea_folder(tmp_path, recursive=True)
    assert len(found) == 2
    names = {p.name for p in found}
    assert names == {"RootEA.ex5", "NestedEA.ex5"}


def test_find_param_sources_mq5_and_set_beside_ex5(tmp_path: Path) -> None:
    ex5 = tmp_path / "Robot.ex5"
    ex5.write_bytes(b"x")
    (tmp_path / "Robot.set").write_text("Lots=0.1||0.01||0.01||1||Y\n", encoding="utf-8")
    (tmp_path / "Robot.mq5").write_text("input int X = 1;\n", encoding="utf-8")
    set_p, mq5_p, source = ea_import.find_param_sources(ex5, tmp_path)
    assert source == "mq5+set"
    assert set_p is not None
    assert mq5_p is not None


def test_find_param_sources_mq5_when_no_set(tmp_path: Path) -> None:
    ex5 = tmp_path / "OnlyMq5.ex5"
    ex5.write_bytes(b"x")
    (tmp_path / "sub" / "OnlyMq5.mq5").parent.mkdir(parents=True)
    (tmp_path / "sub" / "OnlyMq5.mq5").write_text(
        "input double Risk = 1.0;\n", encoding="utf-8"
    )
    _, mq5_p, source = ea_import.find_param_sources(ex5, tmp_path, recursive=True)
    assert source == "mq5"
    assert mq5_p is not None


def test_import_strategy_folder(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(ea_import, "REPO_ROOT", tmp_path)
    experts = tmp_path / "Experts"
    experts.mkdir()
    ex5 = experts / "MyBot.ex5"
    ex5.write_bytes(b"ea")
    (experts / "MyBot.set").write_text("P=1||0||1||10||Y\n", encoding="utf-8")

    out = ea_import.import_strategy_folder(str(experts), recursive=True)
    assert out["total_ex5"] == 1
    assert out["imported"] == 1
    assert out["failed"] == 0
    assert (tmp_path / "strategies" / "mybot" / "config.yaml").is_file()
    row = out["results"][0]
    assert row["param_source"] == "set"
    assert row["param_count"] == 1


def test_normalize_folder_path_strips_quotes(tmp_path: Path) -> None:
    folder = tmp_path / "quoted"
    folder.mkdir()
    resolved = ea_import.normalize_folder_path(f'"{folder}"')
    assert resolved == folder.resolve()


def test_preview_ea_folder(tmp_path: Path) -> None:
    experts = tmp_path / "Experts"
    experts.mkdir()
    (experts / "Bot.ex5").write_bytes(b"x")
    (experts / "sub" / "Other.ex5").parent.mkdir(parents=True)
    (experts / "sub" / "Other.ex5").write_bytes(b"y")

    preview = ea_import.preview_ea_folder(str(experts))
    assert preview["total_ex5"] == 2
    assert preview["folder_exists"] is True
    assert len(preview["sample_ex5"]) == 2


def test_parse_mq5_sinput_and_input_group(tmp_path: Path) -> None:
    mq5 = tmp_path / "EA.mq5"
    mq5.write_text(
        'input group "Settings"\n'
        "sinput double Risk = 1.0;\n"
        "input bool UseNews = false;\n",
        encoding="utf-8",
    )
    params = ea_import.parse_mq5_inputs(str(mq5))
    names = {p["name"] for p in params}
    assert names == {"Risk", "UseNews"}
    by_name = {p["name"]: p for p in params}
    assert by_name["Risk"]["type"] == "float"
    assert by_name["Risk"]["value"] == 1.0


def test_parse_mq5_input_without_default(tmp_path: Path) -> None:
    mq5 = tmp_path / "EA.mq5"
    mq5.write_text("input int Period;\n", encoding="utf-8")
    params = ea_import.parse_mq5_inputs(str(mq5))
    assert len(params) == 1
    assert params[0]["name"] == "Period"
    assert params[0]["type"] == "int"
    assert params[0]["value"] == 0


def test_parse_mq5_inputs_from_include(tmp_path: Path) -> None:
    include_dir = tmp_path / "Include"
    include_dir.mkdir()
    (include_dir / "Inputs.mqh").write_text(
        "input double LotSize = 0.1;\n", encoding="utf-8"
    )
    mq5 = tmp_path / "EA.mq5"
    mq5.write_text(
        '#include "Inputs.mqh"\n'
        "input int Magic = 42;\n",
        encoding="utf-8",
    )
    params = ea_import.parse_mq5_inputs(str(mq5))
    names = {p["name"] for p in params}
    assert names == {"LotSize", "Magic"}


def test_parse_mq5_utf16(tmp_path: Path) -> None:
    mq5 = tmp_path / "Utf16.mq5"
    mq5.write_bytes("input int X = 7;\n".encode("utf-16-le"))
    params = ea_import.parse_mq5_inputs(str(mq5))
    assert len(params) == 1
    assert params[0]["name"] == "X"
    assert params[0]["value"] == 7


def test_resolve_mq5_index_fallback(tmp_path: Path) -> None:
    ex5 = tmp_path / "Liquidity Predator.ex5"
    ex5.write_bytes(b"x")
    (tmp_path / "LiquidityPredator.mq5").write_text(
        "input int Bars = 10;\n", encoding="utf-8"
    )
    _, mq5, source = ea_import.resolve_mq5_for_ex5(ex5, tmp_path)
    assert mq5 is not None
    assert source == "mq5_index"
    params, src, _ = ea_import._load_params_for_ex5(ex5, tmp_path, recursive=True)
    assert src == "mq5_index"
    assert len(params) == 1


def test_preview_ea_folder_items(tmp_path: Path) -> None:
    experts = tmp_path / "Experts"
    experts.mkdir()
    ex5 = experts / "Bot.ex5"
    ex5.write_bytes(b"x")
    (experts / "Bot.mq5").write_text("input int A = 1;\n", encoding="utf-8")

    preview = ea_import.preview_ea_folder(str(experts))
    assert preview["total_ex5"] == 1
    assert preview["zero_param_count"] == 0
    assert len(preview["items"]) == 1
    item = preview["items"][0]
    assert item["param_count"] == 1
    assert item["param_source"] == "mq5"
    assert item["mq5_path"] is not None


def test_mq5_empty_warning(tmp_path: Path) -> None:
    ex5 = tmp_path / "Empty.ex5"
    ex5.write_bytes(b"x")
    (tmp_path / "Empty.mq5").write_text("// no inputs\n", encoding="utf-8")
    params, source, warning = ea_import._load_params_for_ex5(
        ex5, tmp_path, recursive=True
    )
    assert params == []
    assert source == "mq5_empty"
    assert warning is not None


def test_import_strategy_folder_updates_existing(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(ea_import, "REPO_ROOT", tmp_path)
    experts = tmp_path / "Experts"
    experts.mkdir()
    (experts / "Dup.ex5").write_bytes(b"ea")
    ea_import.import_strategy_folder(str(experts))
    out2 = ea_import.import_strategy_folder(str(experts))
    assert out2["updated"] == 1
    assert out2["imported"] == 0


def test_archive_hides_strategy_from_list(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(ea_import, "REPO_ROOT", tmp_path)
    sid = "hidden_ea"
    ea_import.write_strategy_config(
        sid,
        {
            "strategy": {"id": sid, "ea_name": "Hidden.ex5", "source": "imported"},
            "parameters": [],
        },
    )
    listed = ea_import.list_strategy_summaries()
    assert any(s["id"] == sid for s in listed)

    ea_import.archive_strategy(sid)
    listed_active = ea_import.list_strategy_summaries(include_archived=False)
    assert not any(s["id"] == sid for s in listed_active)

    listed_all = ea_import.list_strategy_summaries(include_archived=True)
    archived = next(s for s in listed_all if s["id"] == sid)
    assert archived["archived"] is True
    assert archived["archived_at"]


def test_restore_strategy_makes_active_again(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(ea_import, "REPO_ROOT", tmp_path)
    sid = "restore_me"
    ea_import.write_strategy_config(
        sid,
        {
            "strategy": {"id": sid, "ea_name": "Restore.ex5", "source": "imported"},
            "parameters": [],
        },
    )
    ea_import.archive_strategy(sid)
    ea_import.restore_strategy(sid)
    listed = ea_import.list_strategy_summaries()
    row = next(s for s in listed if s["id"] == sid)
    assert row["archived"] is False


def test_import_strategy_folder_with_selection(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(ea_import, "REPO_ROOT", tmp_path)
    experts = tmp_path / "Experts"
    experts.mkdir()
    ex_a = experts / "A.ex5"
    ex_b = experts / "B.ex5"
    ex_a.write_bytes(b"a")
    ex_b.write_bytes(b"b")
    (experts / "A.set").write_text("P=1||0||1||5||Y\n", encoding="utf-8")

    out = ea_import.import_strategy_folder(
        str(experts),
        strategy_ids=["a"],
    )
    assert out["total_ex5"] == 1
    assert out["imported"] == 1
    assert (tmp_path / "strategies" / "a" / "config.yaml").is_file()
    assert not (tmp_path / "strategies" / "b" / "config.yaml").is_file()

    out_paths = ea_import.import_strategy_folder(
        str(experts),
        ea_paths=[str(ex_b)],
    )
    assert out_paths["total_ex5"] == 1
    assert out_paths["imported"] == 1
    assert (tmp_path / "strategies" / "b" / "config.yaml").is_file()


def test_archive_all_active_strategies(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(ea_import, "REPO_ROOT", tmp_path)

    def _write(sid: str, archived: bool = False) -> None:
        strat: dict = {"id": sid, "ea_name": f"{sid}.ex5", "source": "imported"}
        if archived:
            strat["archived"] = True
        ea_import.write_strategy_config(
            sid,
            {"strategy": strat, "parameters": []},
        )

    _write("ea_a")
    _write("ea_b")
    _write("ea_c")
    _write("already_archived", archived=True)

    out = ea_import.archive_all_active_strategies()
    assert out["archived_count"] == 3
    assert out["skipped_count"] == 1
    assert out["failed"] == 0
    assert len(ea_import.list_strategy_summaries()) == 0
    all_rows = ea_import.list_strategy_summaries(include_archived=True)
    assert len(all_rows) == 4
    assert sum(1 for r in all_rows if r["archived"]) == 4
