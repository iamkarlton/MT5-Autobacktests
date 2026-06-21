"""Tests for src.parsing.{metric_mapper, html_parser, equity_curve}."""

from __future__ import annotations

import logging
import math
from pathlib import Path

import pandas as pd
import pytest

from parsing.equity_curve import (
    compute_equity_metrics,
    extract_equity_curve_from_report,
    reconstruct_equity_from_deals,
)
from parsing.html_parser import (
    find_deals_table,
    parse_mt5_html_report,
)
from parsing.metric_mapper import (
    clean_numeric_value,
    map_raw_metric_key,
)
from utils.exceptions import ParsingError


# --- Fixtures --------------------------------------------------------------


SIMPLE_REPORT = """<!DOCTYPE html>
<html><head><title>Strategy Tester Report</title></head><body>
<table><tr><th>Strategy Tester Report</th></tr></table>
<table>
  <tr>
    <td>Total Net Profit:</td><td>1234.56</td>
    <td>Profit Factor:</td><td>1.42</td>
  </tr>
  <tr>
    <td>Gross Profit:</td><td>5678.00</td>
    <td>Gross Loss:</td><td>-4443.44</td>
  </tr>
  <tr>
    <td>Total Trades:</td><td>100</td>
    <td>Expected Payoff:</td><td>12.34</td>
  </tr>
  <tr>
    <td>Profit Trades (% of total):</td><td>60 (60.00%)</td>
    <td>Loss Trades (% of total):</td><td>40 (40.00%)</td>
  </tr>
  <tr>
    <td>Sharpe Ratio:</td><td>1.85</td>
    <td>Recovery Factor:</td><td>3.10</td>
  </tr>
  <tr>
    <td>Balance Drawdown Absolute:</td><td>450.00</td>
    <td>Balance Drawdown Maximal:</td><td>500.00 (5.00%)</td>
  </tr>
  <tr>
    <td>Maximum consecutive wins ($):</td><td>7 (350.00)</td>
    <td>Maximum consecutive losses ($):</td><td>4 (180.00)</td>
  </tr>
</table>
</body></html>
"""


REPORT_WITH_DEALS = SIMPLE_REPORT.replace(
    "</body></html>",
    """
<table>
  <tr><th>Time</th><th>Deal</th><th>Symbol</th><th>Type</th><th>Profit</th><th>Balance</th></tr>
  <tr><td>2020.01.01 00:00:00</td><td>1</td><td>EURUSD</td><td>balance</td><td>0.00</td><td>10000.00</td></tr>
  <tr><td>2020.01.02 12:00:00</td><td>2</td><td>EURUSD</td><td>buy</td><td>50.00</td><td>10050.00</td></tr>
  <tr><td>2020.01.03 12:00:00</td><td>3</td><td>EURUSD</td><td>sell</td><td>-30.00</td><td>10020.00</td></tr>
  <tr><td>2020.01.04 12:00:00</td><td>4</td><td>EURUSD</td><td>buy</td><td>100.00</td><td>10120.00</td></tr>
  <tr><td>2020.01.05 12:00:00</td><td>5</td><td>EURUSD</td><td>sell</td><td>80.00</td><td>10200.00</td></tr>
</table>
</body></html>""",
)


FRENCH_REPORT = """<html><body>
<table>
  <tr>
    <td>Profit net total:</td><td>1 234,56</td>
    <td>Facteur de profit:</td><td>1,42</td>
  </tr>
  <tr>
    <td>Transactions totales:</td><td>100</td>
    <td>Ratio Sharpe:</td><td>1,85</td>
  </tr>
</table>
</body></html>"""


@pytest.fixture
def simple_report(tmp_path: Path) -> Path:
    p = tmp_path / "report.html"
    p.write_text(SIMPLE_REPORT, encoding="utf-8")
    return p


@pytest.fixture
def report_with_deals(tmp_path: Path) -> Path:
    p = tmp_path / "report_deals.html"
    p.write_text(REPORT_WITH_DEALS, encoding="utf-8")
    return p


@pytest.fixture
def french_report(tmp_path: Path) -> Path:
    p = tmp_path / "report_fr.html"
    p.write_text(FRENCH_REPORT, encoding="utf-8")
    return p


# --- metric_mapper.map_raw_metric_key ---------------------------------------


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("Total Net Profit", "net_profit"),
        ("Total Net Profit:", "net_profit"),
        ("TOTAL NET PROFIT", "net_profit"),
        ("Profit Factor", "profit_factor"),
        ("Total Net Profit ($)", "net_profit"),
        ("Maximum consecutive wins ($)", "maximal_consecutive_wins"),
        ("Profit net total", "net_profit"),
        ("Facteur de profit", "profit_factor"),
        ("Ratio Sharpe", "sharpe"),
        ("Espérance mathématique", "expected_payoff"),
        ("Profit Trades (% of total)", "win_trades"),
    ],
)
def test_map_raw_metric_key_known(raw: str, expected: str) -> None:
    assert map_raw_metric_key(raw) == expected


@pytest.mark.parametrize("raw", ["", "Random Header", "Some Unknown Field"])
def test_map_raw_metric_key_unknown_returns_none(raw: str) -> None:
    assert map_raw_metric_key(raw) is None


# --- metric_mapper.clean_numeric_value --------------------------------------


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("1234.56", 1234.56),
        ("1 234,56", 1234.56),
        ("1,234.56", 1234.56),
        ("42%", 42.0),
        ("-12.5", -12.5),
        ("(1,234.56)", -1234.56),
        ("($1,234.56)", -1234.56),
        ("$1,000.00", 1000.0),
        ("124 (62.10%)", 124.0),  # first numeric token only
        ("7 (350.00)", 7.0),
        ("0", 0.0),
        ("0.00", 0.0),
    ],
)
def test_clean_numeric_value_parses(raw: str, expected: float) -> None:
    assert clean_numeric_value(raw) == pytest.approx(expected)


@pytest.mark.parametrize(
    "raw",
    [None, "", "  ", "n/a", "N/A", "-", "—", "abc"],
)
def test_clean_numeric_value_returns_none_for_garbage(raw) -> None:
    assert clean_numeric_value(raw) is None


def test_clean_numeric_value_passes_through_numbers() -> None:
    assert clean_numeric_value(42) == 42.0
    assert clean_numeric_value(3.14) == 3.14


def test_clean_numeric_value_rejects_bool() -> None:
    assert clean_numeric_value(True) is None
    assert clean_numeric_value(False) is None


# --- html_parser.parse_mt5_html_report --------------------------------------


def test_parse_simple_report(simple_report: Path) -> None:
    metrics = parse_mt5_html_report(simple_report)
    assert metrics["net_profit"] == pytest.approx(1234.56)
    assert metrics["profit_factor"] == pytest.approx(1.42)
    assert metrics["gross_profit"] == pytest.approx(5678.00)
    assert metrics["gross_loss"] == pytest.approx(-4443.44)
    assert metrics["trades"] == 100
    assert metrics["expected_payoff"] == pytest.approx(12.34)
    assert metrics["sharpe"] == pytest.approx(1.85)
    assert metrics["recovery_factor"] == pytest.approx(3.10)
    assert metrics["win_trades"] == 60
    assert metrics["loss_trades"] == 40
    assert metrics["balance_drawdown_abs"] == pytest.approx(450.00)
    assert metrics["maximal_consecutive_wins"] == 7
    assert metrics["maximal_consecutive_losses"] == 4
    # Derived
    assert metrics["winrate"] == pytest.approx(60.0)


def test_parse_returns_raw_metrics(simple_report: Path) -> None:
    metrics = parse_mt5_html_report(simple_report)
    assert "raw_metrics" in metrics
    raw = metrics["raw_metrics"]
    assert "Total Net Profit" in raw
    assert raw["Total Net Profit"] == "1234.56"


def test_parse_unknown_labels_kept_in_raw_only(tmp_path: Path) -> None:
    p = tmp_path / "r.html"
    p.write_text("""<html><body><table>
        <tr><td>Mystery Metric:</td><td>42</td></tr>
        <tr><td>Total Net Profit:</td><td>100</td></tr>
        </table></body></html>""", encoding="utf-8")
    metrics = parse_mt5_html_report(p)
    assert metrics["net_profit"] == 100.0
    assert metrics["raw_metrics"]["Mystery Metric"] == "42"


def test_parse_french_report(french_report: Path) -> None:
    metrics = parse_mt5_html_report(french_report)
    assert metrics["net_profit"] == pytest.approx(1234.56)
    assert metrics["profit_factor"] == pytest.approx(1.42)
    assert metrics["trades"] == 100
    assert metrics["sharpe"] == pytest.approx(1.85)


def test_parse_incomplete_report_does_not_raise(tmp_path: Path) -> None:
    p = tmp_path / "r.html"
    p.write_text(
        "<html><body><table>"
        "<tr><td>Total Net Profit:</td><td>100</td></tr>"
        "</table></body></html>",
        encoding="utf-8",
    )
    metrics = parse_mt5_html_report(p)
    assert metrics["net_profit"] == 100.0
    assert metrics["profit_factor"] is None
    assert metrics["trades"] is None


def test_parse_missing_file_raises(tmp_path: Path) -> None:
    with pytest.raises(ParsingError, match="not found"):
        parse_mt5_html_report(tmp_path / "absent.html")


def test_parse_empty_file_raises(tmp_path: Path) -> None:
    p = tmp_path / "empty.html"
    p.write_bytes(b"")
    with pytest.raises(ParsingError, match="empty"):
        parse_mt5_html_report(p)


def test_parse_xml_optimization_report(tmp_path: Path) -> None:
    """MT5 in optimization mode writes XML reports (Excel SpreadsheetML).
    Parser must extract key/value pairs from them too."""
    xml_content = """<?xml version="1.0" encoding="UTF-8"?>
<Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet"
          xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet">
  <Worksheet ss:Name="Tester Report">
    <Table>
      <Row><Cell><Data ss:Type="String">Total Net Profit:</Data></Cell>
           <Cell><Data ss:Type="Number">5320.50</Data></Cell></Row>
      <Row><Cell><Data ss:Type="String">Profit Factor:</Data></Cell>
           <Cell><Data ss:Type="Number">1.85</Data></Cell></Row>
      <Row><Cell><Data ss:Type="String">Total Trades:</Data></Cell>
           <Cell><Data ss:Type="Number">227</Data></Cell></Row>
    </Table>
  </Worksheet>
</Workbook>"""
    # .html.xml extension as MT5 produces
    p = tmp_path / "report.html.xml"
    p.write_text(xml_content, encoding="utf-8")
    metrics = parse_mt5_html_report(p)
    assert metrics["net_profit"] == pytest.approx(5320.50)
    assert metrics["profit_factor"] == pytest.approx(1.85)
    assert metrics["trades"] == 227


def test_parse_xml_detected_by_content_even_with_html_extension(tmp_path: Path) -> None:
    """If a .html file actually contains XML, detect it by sniffing."""
    xml_content = """<?xml version="1.0"?>
<Workbook xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet">
  <Worksheet>
    <Table>
      <Row><Cell><Data>Total Net Profit:</Data></Cell>
           <Cell><Data>1000.0</Data></Cell></Row>
    </Table>
  </Worksheet>
</Workbook>"""
    p = tmp_path / "report.html"  # misleading extension
    p.write_text(xml_content, encoding="utf-8")
    metrics = parse_mt5_html_report(p)
    assert metrics["net_profit"] == 1000.0


def test_parse_utf16_encoded_report(tmp_path: Path) -> None:
    p = tmp_path / "u16.html"
    p.write_text(SIMPLE_REPORT, encoding="utf-16")
    metrics = parse_mt5_html_report(p)
    assert metrics["net_profit"] == pytest.approx(1234.56)


def test_parse_all_standard_keys_present(simple_report: Path) -> None:
    metrics = parse_mt5_html_report(simple_report)
    for key in (
        "net_profit", "gross_profit", "gross_loss", "profit_factor",
        "expected_payoff", "drawdown_abs", "drawdown_pct",
        "balance_drawdown_abs", "balance_drawdown_pct",
        "equity_drawdown_abs", "equity_drawdown_pct",
        "trades", "short_trades", "long_trades", "win_trades", "loss_trades",
        "winrate", "sharpe", "recovery_factor",
        "maximal_consecutive_wins", "maximal_consecutive_losses",
        "raw_metrics",
    ):
        assert key in metrics, f"missing standard key: {key}"


# --- html_parser.find_deals_table -------------------------------------------


def test_find_deals_table_present(report_with_deals: Path) -> None:
    table = find_deals_table(report_with_deals)
    assert table is not None
    header = [c.lower() for c in table[0]]
    assert "balance" in header
    assert "profit" in header
    # 5 deal rows below the header
    assert len(table) == 6


def test_find_deals_table_absent(simple_report: Path) -> None:
    assert find_deals_table(simple_report) is None


# --- equity_curve ----------------------------------------------------------


def test_extract_equity_curve_returns_dataframe(report_with_deals: Path) -> None:
    df = extract_equity_curve_from_report(report_with_deals)
    assert df is not None
    assert "balance" in df.columns
    assert "equity" in df.columns
    assert len(df) == 5
    assert df["balance"].iloc[0] == pytest.approx(10000.00)
    assert df["balance"].iloc[-1] == pytest.approx(10200.00)


def test_extract_equity_curve_no_deals_returns_none_and_warns(
    simple_report: Path, caplog
) -> None:
    caplog.set_level(logging.WARNING, logger="parsing.equity_curve")
    df = extract_equity_curve_from_report(simple_report)
    assert df is None
    assert any("no deals table" in r.message for r in caplog.records)


def test_reconstruct_equity_from_raw_table() -> None:
    table = [
        ["Time", "Profit", "Balance"],
        ["2020.01.01 00:00", "0.00", "10000"],
        ["2020.01.02 00:00", "50",  "10050"],
        ["2020.01.03 00:00", "-30", "10020"],
    ]
    df = reconstruct_equity_from_deals(table)
    assert df is not None
    assert list(df.columns) == ["time", "balance", "equity"]
    assert df["balance"].tolist() == [10000.0, 10050.0, 10020.0]


def test_reconstruct_equity_handles_dataframe_input() -> None:
    raw = pd.DataFrame({
        "time": ["2020.01.01", "2020.01.02"],
        "balance": ["10000", "10100"],
    })
    df = reconstruct_equity_from_deals(raw)
    assert df is not None
    assert df["balance"].tolist() == [10000.0, 10100.0]


def test_reconstruct_equity_no_balance_column_returns_none() -> None:
    raw = pd.DataFrame({"time": ["t"], "profit": ["10"]})
    assert reconstruct_equity_from_deals(raw) is None


def test_reconstruct_equity_empty_returns_none() -> None:
    assert reconstruct_equity_from_deals([]) is None
    assert reconstruct_equity_from_deals([["Time", "Balance"]]) is None


# --- equity_curve.compute_equity_metrics -----------------------------------


def test_compute_equity_metrics_basic() -> None:
    df = pd.DataFrame({"balance": [10000, 10100, 10050, 10200, 10300]})
    m = compute_equity_metrics(df)
    assert m["equity_start"] == 10000.0
    assert m["equity_end"] == 10300.0
    assert m["equity_peak"] == 10300.0
    # One mid drop: 10100 -> 10050 = 0.495%
    assert m["max_equity_drawdown_pct"] == pytest.approx(0.495, rel=1e-2)
    assert m["returns_std"] >= 0.0
    assert 0.0 <= m["equity_smoothness"] <= 1.0
    assert -1.0 <= m["equity_regression_r2"] <= 1.0
    assert "stability_score" in m


def test_compute_equity_metrics_perfect_linear_growth() -> None:
    """R² should be ~1 for a perfectly linear curve."""
    df = pd.DataFrame({"balance": list(range(10000, 10100))})
    m = compute_equity_metrics(df)
    assert m["equity_regression_r2"] == pytest.approx(1.0, abs=1e-6)


def test_compute_equity_metrics_handles_empty() -> None:
    assert compute_equity_metrics(None) == {}
    assert compute_equity_metrics(pd.DataFrame()) == {}
    assert compute_equity_metrics(pd.DataFrame({"foo": [1, 2]})) == {}


def test_compute_equity_metrics_returns_finite_values() -> None:
    df = pd.DataFrame({"balance": [10000, 10000, 10000]})  # flat
    m = compute_equity_metrics(df)
    assert math.isfinite(m["returns_std"])
    assert math.isfinite(m["equity_smoothness"])
    assert math.isfinite(m["stability_score"])
