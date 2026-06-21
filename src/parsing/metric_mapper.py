"""Translate raw MT5 report labels into our standardized vocabulary.

The mapping is intentionally extensible — add a row to `_RAW_TO_STANDARD`
when a new label is encountered in the wild. Keys are normalized
(lowercase, trailing ':' stripped, trailing parenthetical stripped) so
"Total Net Profit:", "Total Net Profit ($)" and "TOTAL NET PROFIT" all hit
the same entry.
"""

from __future__ import annotations

import re
from typing import Any

from utils.serialization import safe_float


# --- Key mapping ------------------------------------------------------------


_TRAILING_PAREN = re.compile(r"\s*\([^)]*\)\s*$")


_RAW_TO_STANDARD: dict[str, str] = {
    # ---- English (MT5 strategy tester defaults) ----
    "total net profit": "net_profit",
    "net profit": "net_profit",
    "gross profit": "gross_profit",
    "gross loss": "gross_loss",
    "profit factor": "profit_factor",
    "expected payoff": "expected_payoff",
    "recovery factor": "recovery_factor",
    "sharpe ratio": "sharpe",
    "sharpe": "sharpe",

    "total trades": "trades",
    "trades": "trades",
    "short trades": "short_trades",
    "long trades": "long_trades",
    "profit trades": "win_trades",
    "loss trades": "loss_trades",

    "maximum consecutive wins": "maximal_consecutive_wins",
    "maximal consecutive wins": "maximal_consecutive_wins",
    "maximum consecutive losses": "maximal_consecutive_losses",
    "maximal consecutive losses": "maximal_consecutive_losses",

    "balance drawdown absolute": "balance_drawdown_abs",
    "balance drawdown maximal": "balance_drawdown_pct",
    "equity drawdown absolute": "equity_drawdown_abs",
    "equity drawdown maximal": "equity_drawdown_pct",
    "maximal drawdown": "drawdown_abs",
    "maximum drawdown": "drawdown_abs",
    "relative drawdown": "drawdown_pct",
    "drawdown": "drawdown_abs",

    # ---- French (MT5 localized to French) ----
    # Older / generic variants
    "profit net total": "net_profit",
    "profit brute": "gross_profit",   # rare typo with feminine ending
    "perte brute": "gross_loss",
    "facteur de profit": "profit_factor",
    "espérance mathématique": "expected_payoff",
    "esperance mathematique": "expected_payoff",
    "facteur de récupération": "recovery_factor",
    "facteur de recuperation": "recovery_factor",
    "ratio sharpe": "sharpe",
    "ratio de sharpe": "sharpe",

    "transactions totales": "trades",
    "transactions courtes": "short_trades",
    "transactions longues": "long_trades",
    "transactions gagnantes": "win_trades",
    "transactions perdantes": "loss_trades",

    "gains consécutifs maximaux": "maximal_consecutive_wins",
    "gains consecutifs maximaux": "maximal_consecutive_wins",
    "pertes consécutives maximales": "maximal_consecutive_losses",
    "pertes consecutives maximales": "maximal_consecutive_losses",

    "drawdown maximal du solde": "balance_drawdown_pct",
    "drawdown absolu du solde": "balance_drawdown_abs",
    "drawdown maximal d'équité": "equity_drawdown_pct",
    "drawdown absolu d'équité": "equity_drawdown_abs",
    "drawdown relatif": "drawdown_pct",

    # ---- French — Tickmill / MT5 build 4400+ actual emitted labels ----
    # Tested against a real Tickmill Europe report (US500/M5, Mar 2026).
    "profit total net": "net_profit",
    "profit brut": "gross_profit",
    "perte brut": "gross_loss",    # masculine — what MT5 actually emits
    "nb trades": "trades",
    "nombre de trades": "trades",
    # 'Positions Courtes' etc. — the "(gagnées %)" trailing parenthetical is
    # stripped by _normalize_raw_key, so we map the bare prefix.
    "positions courtes": "short_trades",
    "positions longues": "long_trades",
    # Drawdown row values are dual ("1580.88 (15.77%)"); clean_numeric_value
    # returns the FIRST numeric token, so:
    #   - "Solde Drawdown Maximal" -> absolute  -> *_abs
    #   - "Solde Drawdown Relatif" -> percent  -> *_pct (and same for Fond)
    "solde drawdown absolu":   "balance_drawdown_abs",
    "solde drawdown maximal":  "balance_drawdown_abs",
    "solde drawdown relatif":  "balance_drawdown_pct",
    "fonds drawdown absolu":   "equity_drawdown_abs",
    "fond drawdown maximal":   "equity_drawdown_abs",
    "fond drawdown relatif":   "equity_drawdown_pct",
    "fonds drawdown maximal":  "equity_drawdown_abs",
    "fonds drawdown relatif":  "equity_drawdown_pct",
}


# --- Public API -------------------------------------------------------------


def _normalize_raw_key(raw_key: str) -> str:
    """Lowercase, strip whitespace/colon, strip a trailing parenthetical."""
    if raw_key is None:
        return ""
    key = str(raw_key).strip()
    if key.endswith(":"):
        key = key[:-1].strip()
    key = _TRAILING_PAREN.sub("", key)
    return key.lower().strip()


def map_raw_metric_key(raw_key: str) -> str | None:
    """Return the standardized metric name for `raw_key`, or None if unknown."""
    return _RAW_TO_STANDARD.get(_normalize_raw_key(raw_key))


# --- Numeric cleaning -------------------------------------------------------


_CURRENCY_RE = re.compile(r"[$€£¥₽]")
_NAN_TOKENS = {"", "n/a", "na", "nan", "-", "—", "–"}
# A signed numeric token: optional minus, then digits with separators.
# Includes regular space ( ) and non-breaking space ( ) as
# thousand separators, and either '.' or ',' for the decimal point.
_NUMERIC_TOKEN = re.compile(r"-?\d[\d  .,]*")


def clean_numeric_value(value: Any) -> float | None:
    """Best-effort conversion of an MT5 cell value to float.

    Handles:
      - native numerics (int, float)
      - currency symbols ($, €, £, ¥, ₽)
      - thousand separators (regular space, NBSP, comma, period)
      - decimal point (',' or '.')
      - trailing '%' (stripped, NOT divided by 100)
      - parentheses for negatives: "($1,234.56)" -> -1234.56
      - multi-value cells like "124 (62.10%)" -> 124  (first numeric token)
      - explicit None / empty / "n/a" / "-" -> None
    """
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)

    s = str(value).strip()
    if not s or s.lower() in _NAN_TOKENS:
        return None

    # Strip currency symbols anywhere in the string.
    s = _CURRENCY_RE.sub("", s).strip()
    if not s:
        return None

    # Parens => negative wrapper. Strip them and recurse.
    if s.startswith("(") and s.endswith(")"):
        inner = s[1:-1].strip()
        inner_val = clean_numeric_value(inner)
        if inner_val is None:
            return None
        return -abs(inner_val)

    # Find the first signed numeric token. This drops trailing parts like
    # "(62.10%)" or " USD" without confusing the parser.
    m = _NUMERIC_TOKEN.search(s)
    if not m:
        return None
    token = m.group(0).strip()
    if not token or token in {"-", "."}:
        return None

    return safe_float(token)
