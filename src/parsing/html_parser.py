"""Parse an MT5 strategy-tester HTML report into a standardized metrics dict.

Tolerance is the rule: a partial / truncated report yields a dict with the
fields it could find and `None` for the rest. Only a fully unreadable file
(missing path, decode failure, unparseable structure) raises ParsingError.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup

from utils.exceptions import ParsingError
from .metric_mapper import clean_numeric_value, map_raw_metric_key

log = logging.getLogger(__name__)


_STANDARD_KEYS: tuple[str, ...] = (
    "net_profit", "gross_profit", "gross_loss",
    "profit_factor", "expected_payoff",
    "drawdown_abs", "drawdown_pct",
    "balance_drawdown_abs", "balance_drawdown_pct",
    "equity_drawdown_abs", "equity_drawdown_pct",
    "trades", "short_trades", "long_trades", "win_trades", "loss_trades",
    "winrate",
    "sharpe", "recovery_factor",
    "maximal_consecutive_wins", "maximal_consecutive_losses",
)

_INT_KEYS: frozenset[str] = frozenset({
    "trades", "short_trades", "long_trades", "win_trades", "loss_trades",
    "maximal_consecutive_wins", "maximal_consecutive_losses",
})


# --- File I/O --------------------------------------------------------------


def _read_html(path: Path) -> str:
    """Read the report file with best-effort encoding detection."""
    try:
        raw = path.read_bytes()
    except OSError as e:
        raise ParsingError(f"Cannot read report {path}: {e}") from e

    if not raw:
        raise ParsingError(f"Report file is empty: {path}")

    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", errors="replace")
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw.decode("utf-8-sig", errors="replace")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


def _make_soup(html: str) -> BeautifulSoup:
    try:
        return BeautifulSoup(html, "lxml")
    except Exception:
        # lxml not available or html unparseable by it — fall back to stdlib.
        return BeautifulSoup(html, "html.parser")


def _looks_like_xml(text: str) -> bool:
    """Detect the XML optimization report format MT5 writes alongside HTML."""
    head = text.lstrip()[:200].lower()
    if head.startswith("<?xml"):
        return True
    # MT5 XML reports start with <Report> or similar near the top
    for marker in ("<report", "<workbook", "<optimization"):
        if marker in head:
            return True
    return False


def _xml_to_tables(text: str) -> list[list[list[str]]]:
    """Convert MT5's XML optimization report to the same nested-list shape
    `_extract_key_values` consumes.

    MT5 XML structure (observed in MetaTrader 5 build 4400+):

        <?xml version="1.0" encoding="UTF-16"?>
        <Workbook ...>
          <Worksheet ss:Name="Tester Report">
            <Table>
              <Row><Cell><Data>Total Net Profit:</Data></Cell>
                   <Cell><Data>5320.50</Data></Cell></Row>
              ...
            </Table>
          </Worksheet>
        </Workbook>

    This is the Excel SpreadsheetML format. We flatten every <Row> into a
    list of cell-text strings and yield one list per <Table>.
    """
    try:
        soup = BeautifulSoup(text, "lxml-xml")
    except Exception:
        try:
            soup = BeautifulSoup(text, "xml")
        except Exception:
            return []

    tables: list[list[list[str]]] = []
    for table_node in soup.find_all(re.compile(r"^Table$", re.I)):
        rows: list[list[str]] = []
        for row_node in table_node.find_all(re.compile(r"^Row$", re.I)):
            cells: list[str] = []
            for cell in row_node.find_all(re.compile(r"^Cell$", re.I)):
                # <Cell><Data ss:Type="...">value</Data></Cell> or
                # <Cell>value</Cell>
                data = cell.find(re.compile(r"^Data$", re.I))
                txt = (data.get_text(" ", strip=True) if data
                       else cell.get_text(" ", strip=True))
                cells.append(txt)
            if cells:
                rows.append(cells)
        if rows:
            tables.append(rows)
    return tables


# --- Table extraction ------------------------------------------------------


def _cells_text(cells: list) -> list[str]:
    return [c.get_text(" ", strip=True) for c in cells]


def _extract_tables(soup: BeautifulSoup) -> list[list[list[str]]]:
    """Return every table as a list of rows; each row is a list of cell texts."""
    tables: list[list[list[str]]] = []
    for table in soup.find_all("table"):
        rows: list[list[str]] = []
        for tr in table.find_all("tr"):
            cells = tr.find_all(["td", "th"])
            rows.append(_cells_text(cells))
        if rows:
            tables.append(rows)
    return tables


def _extract_key_values(tables: list[list[list[str]]]) -> dict[str, str]:
    """Walk every cell-pair in every row of every table.

    MT5 summary tables typically use a 4-column layout: label, value, label,
    value. We greedily pair every odd/even cell. A "label" is any cell whose
    text ends with ':' OR is followed by a cell that contains a digit.
    """
    out: dict[str, str] = {}
    for table in tables:
        for row in table:
            i = 0
            n = len(row)
            while i + 1 < n:
                label = (row[i] or "").strip()
                value = (row[i + 1] or "").strip()
                if label and value:
                    looks_like_label = label.endswith(":") or _has_digit(value)
                    if looks_like_label:
                        # Strip a single trailing colon for the audit dict.
                        clean_label = label[:-1].strip() if label.endswith(":") else label
                        # First occurrence wins (later duplicates ignored).
                        out.setdefault(clean_label, value)
                i += 2
    return out


def _has_digit(s: str) -> bool:
    return any(ch.isdigit() for ch in s)


# Header column names emitted by MT5's "Tester Optimizator Results" sheet.
# When we see these in a row, we know the table is a tabular optimization
# result (each subsequent row is one pass), not a 2-column summary.
_OPTIMIZATION_HEADER_KEYS: tuple[str, ...] = (
    "Pass", "Result", "Profit", "Profit Factor", "Trades",
)

# Map MT5 optimization column → our standard metric key.
_OPTIMIZATION_COL_TO_STD: dict[str, str] = {
    "profit":          "net_profit",
    "expected payoff": "expected_payoff",
    "profit factor":   "profit_factor",
    "recovery factor": "recovery_factor",
    "sharpe ratio":    "sharpe",
    "equity dd %":     "drawdown_pct",
    "equity dd":       "drawdown_pct",
    "drawdown %":      "drawdown_pct",
    "trades":          "trades",
    "deals":           "trades",
}


def _is_optimization_table(table: list[list[str]]) -> bool:
    """True if the first row looks like an MT5 optimization-results header."""
    if len(table) < 2:
        return False
    header = [c.strip() for c in table[0]]
    matched = sum(
        1 for k in _OPTIMIZATION_HEADER_KEYS
        if any(k.lower() == h.lower() for h in header)
    )
    # At least 3 of the canonical column names present + data rows below
    return matched >= 3 and len(table) >= 2


def _best_pass_from_optimization_table(
    table: list[list[str]],
) -> tuple[dict[str, str], dict[str, str], int]:
    """Pick the most promising pass from a tabular optimization result.

    Returns:
        (standard_metrics, params_for_best_pass, n_passes)

    The "best" is selected by `Result` (the optimization criterion column)
    when available, falling back to `Profit`. MT5 normally sorts the table
    by Result DESC so row[1] is the best — but we sort defensively in case
    the build / locale changes that behaviour.
    """
    from .metric_mapper import clean_numeric_value

    header = [c.strip() for c in table[0]]
    data_rows = [
        # Pad row to header width to avoid IndexError on partial rows.
        (row + [""] * (len(header) - len(row)))[: len(header)]
        for row in table[1:]
        if any(cell.strip() for cell in row)
    ]
    if not data_rows:
        return {}, {}, 0

    # Identify the sort column: prefer Result, fall back to Profit, then Pass.
    def _col_index(*candidates: str) -> int | None:
        lower = [h.lower() for h in header]
        for cand in candidates:
            if cand.lower() in lower:
                return lower.index(cand.lower())
        return None

    sort_col = _col_index("Result", "Profit", "Custom")
    if sort_col is not None:
        try:
            data_rows.sort(
                key=lambda r: clean_numeric_value(r[sort_col]) or float("-inf"),
                reverse=True,
            )
        except Exception:  # noqa: BLE001  defensive
            pass
    best = data_rows[0]

    # Map metric columns into our standard vocabulary.
    standard: dict[str, str] = {}
    # Anything beyond the known metric columns is a strategy parameter.
    metric_col_indices: set[int] = set()
    for col_name, std_key in _OPTIMIZATION_COL_TO_STD.items():
        for i, h in enumerate(header):
            if h.strip().lower() == col_name:
                standard[std_key] = best[i]
                metric_col_indices.add(i)
                break
    # Special-case "Result" / "Pass" — keep for audit but don't map to std.
    for label in ("Pass", "Result", "Custom"):
        for i, h in enumerate(header):
            if h.strip().lower() == label.lower():
                metric_col_indices.add(i)

    params: dict[str, str] = {}
    for i, h in enumerate(header):
        if i in metric_col_indices:
            continue
        params[h.strip()] = best[i]

    return standard, params, len(data_rows)


# --- Public API -------------------------------------------------------------


def parse_mt5_html_report(report_path: str | Path) -> dict[str, Any]:
    """Parse a strategy-tester HTML report into a standardized metrics dict.

    The returned dict always contains every key in `_STANDARD_KEYS` (with
    None when the report didn't carry the metric) plus a `raw_metrics` audit
    dict.
    """
    path = Path(report_path)
    if not path.is_file():
        raise ParsingError(f"Report file not found: {path}")

    html = _read_html(path)

    # MT5 sometimes writes the report as XML (.html.xml or .xml extension
    # in optimization mode) instead of HTML. Detect and route accordingly.
    if path.suffix.lower() == ".xml" or _looks_like_xml(html):
        tables = _xml_to_tables(html)
    else:
        try:
            soup = _make_soup(html)
        except Exception as e:
            raise ParsingError(f"Could not parse HTML in {path}: {e}") from e
        tables = _extract_tables(soup)

    # Special path: MT5 OPTIMIZATION reports are a header row + N data rows
    # (one per pass). The classic label:value pairing doesn't apply.
    # Pick the best pass and treat its row as our metrics source.
    optimization_std: dict[str, str] = {}
    best_params: dict[str, str] = {}
    n_passes: int = 0
    for table in tables:
        if _is_optimization_table(table):
            optimization_std, best_params, n_passes = (
                _best_pass_from_optimization_table(table)
            )
            break

    # For backtest reports (or any non-optimization summary tables), use
    # the label/value scan. Skipped when an optimization table was found.
    if optimization_std:
        raw: dict[str, str] = {}
    else:
        raw = _extract_key_values(tables)

    result: dict[str, Any] = {k: None for k in _STANDARD_KEYS}
    result["raw_metrics"] = dict(raw)

    for raw_key, raw_value in raw.items():
        std_key = map_raw_metric_key(raw_key)
        if std_key is None:
            continue
        if result.get(std_key) is not None:
            continue  # keep the first value mapped
        result[std_key] = clean_numeric_value(raw_value)

    # Inject metrics from the optimization best pass (overrides the label/value
    # scan when both are present — optimization data is more authoritative).
    for std_key, raw_value in optimization_std.items():
        v = clean_numeric_value(raw_value)
        if v is not None:
            result[std_key] = v
    if best_params:
        result["raw_metrics"]["params"] = best_params
        result["raw_metrics"]["best_params"] = best_params
    if n_passes:
        result["raw_metrics"]["_n_optimization_passes"] = n_passes

    # Derive winrate from win_trades / trades if both present and winrate missing.
    if (
        result.get("winrate") is None
        and result.get("win_trades") is not None
        and result.get("trades")
    ):
        try:
            result["winrate"] = (
                float(result["win_trades"]) / float(result["trades"]) * 100.0
            )
        except (TypeError, ValueError, ZeroDivisionError):
            pass

    # Cast integer-like metrics to int when present.
    for k in _INT_KEYS:
        v = result.get(k)
        if v is None:
            continue
        try:
            result[k] = int(v)
        except (TypeError, ValueError):
            pass

    extracted = sum(1 for k in _STANDARD_KEYS if result.get(k) is not None)
    log.info(
        "parsed report %s — %d/%d standard metrics, %d raw entries",
        path.name, extracted, len(_STANDARD_KEYS), len(raw),
    )
    return result


def parse_mt5_optimization_passes(
    report_path: str | Path,
) -> list[dict[str, Any]]:
    """Return every pass found in an MT5 optimization report.

    Each entry is a dict with two keys:
        - "metrics": {std_key: value, ...} mapping to our standard vocabulary
          (subset of `_STANDARD_KEYS`), with values cast to int/float.
        - "params": {param_name: value, ...} the per-pass strategy parameters,
          values kept as strings (MT5 doesn't tell us their type).

    Returns [] when the report has no optimization table (e.g. it's a plain
    single-run backtest report). Order matches the report (MT5 normally sorts
    by Result DESC, so the first entry is the best pass).
    """
    path = Path(report_path)
    if not path.is_file():
        raise ParsingError(f"Report file not found: {path}")

    html = _read_html(path)
    if path.suffix.lower() == ".xml" or _looks_like_xml(html):
        tables = _xml_to_tables(html)
    else:
        try:
            soup = _make_soup(html)
        except Exception as e:
            raise ParsingError(f"Could not parse HTML in {path}: {e}") from e
        tables = _extract_tables(soup)

    for table in tables:
        if _is_optimization_table(table):
            return _all_passes_from_optimization_table(table)
    return []


def _all_passes_from_optimization_table(
    table: list[list[str]],
) -> list[dict[str, Any]]:
    """Extract every pass from a tabular optimization result.

    Mirrors `_best_pass_from_optimization_table` but yields all rows, sorted
    by Result DESC (fallback Profit, fallback Pass) so passes[0] is always
    the same row `_best_pass_from_optimization_table` would have picked.
    Metrics are mapped via `_OPTIMIZATION_COL_TO_STD` and cast numerically;
    everything else (the parameter columns) is kept as a string under "params".
    """
    header = [c.strip() for c in table[0]]
    data_rows = [
        (row + [""] * (len(header) - len(row)))[: len(header)]
        for row in table[1:]
        if any(cell.strip() for cell in row)
    ]
    if not data_rows:
        return []

    # Sort defensively — matches _best_pass_from_optimization_table's choice.
    def _col_index(*candidates: str) -> int | None:
        lower = [h.lower() for h in header]
        for cand in candidates:
            if cand.lower() in lower:
                return lower.index(cand.lower())
        return None
    sort_col = _col_index("Result", "Profit", "Custom")
    if sort_col is not None:
        try:
            data_rows.sort(
                key=lambda r: clean_numeric_value(r[sort_col]) or float("-inf"),
                reverse=True,
            )
        except Exception:  # noqa: BLE001
            pass

    metric_col_indices: dict[int, str] = {}
    for col_name, std_key in _OPTIMIZATION_COL_TO_STD.items():
        for i, h in enumerate(header):
            if h.strip().lower() == col_name:
                metric_col_indices[i] = std_key
                break
    # Mark non-metric admin columns so they don't get treated as params.
    admin_indices: set[int] = set()
    for label in ("Pass", "Result", "Custom"):
        for i, h in enumerate(header):
            if h.strip().lower() == label.lower():
                admin_indices.add(i)

    passes: list[dict[str, Any]] = []
    for row in data_rows:
        metrics: dict[str, Any] = {}
        for i, std_key in metric_col_indices.items():
            v = clean_numeric_value(row[i])
            if v is not None:
                if std_key in _INT_KEYS:
                    try:
                        v = int(v)
                    except (TypeError, ValueError):
                        pass
                metrics[std_key] = v
        params: dict[str, str] = {}
        for i, h in enumerate(header):
            if i in metric_col_indices or i in admin_indices:
                continue
            params[h.strip()] = row[i]
        passes.append({"metrics": metrics, "params": params})
    return passes


def find_deals_table(report_path: str | Path) -> list[list[str]] | None:
    """Locate the deals/transactions table inside the report, if any.

    Heuristic: among tables with >5 rows, pick the one whose header row
    contains both "profit" and ("balance" or "deal" or "order").
    """
    path = Path(report_path)
    if not path.is_file():
        raise ParsingError(f"Report file not found: {path}")
    html = _read_html(path)
    soup = _make_soup(html)
    tables = _extract_tables(soup)
    return _pick_deals_table(tables)


def _pick_deals_table(tables: list[list[list[str]]]) -> list[list[str]] | None:
    best: list[list[str]] | None = None
    best_score = 0
    for table in tables:
        if len(table) < 3:
            continue
        # Find a row that looks like a header (contains keywords; mostly text).
        header_idx = None
        for i, row in enumerate(table[:3]):
            joined = " | ".join(row).lower()
            if (
                "profit" in joined
                and any(kw in joined for kw in ("balance", "deal", "order"))
            ):
                header_idx = i
                break
        if header_idx is None:
            continue
        # Score = number of body rows
        score = len(table) - header_idx - 1
        if score > best_score:
            best_score = score
            best = table[header_idx:]
    return best
