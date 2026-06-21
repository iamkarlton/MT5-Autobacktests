"""Serialization helpers and defensive value coercion.

Reading MT5 HTML reports means handling locale-formatted numbers
("12 345,67 %", "1.234,5"), stray non-breaking spaces, and the occasional
empty cell. The helpers below convert those into plain Python types without
raising on bad input — they return the configured default instead.
"""

from __future__ import annotations

import json
import re
import unicodedata
from typing import Any

_NBSP = " "
_SLUG_SEP = re.compile(r"[^a-z0-9]+")


# --- JSON -------------------------------------------------------------------


def to_json(data: Any) -> str:
    """Serialize `data` to a compact JSON string.

    Non-serializable values fall back to their `str(...)` representation
    (useful for `datetime`, `Decimal`, `Path`, ...).
    """
    return json.dumps(data, default=str, ensure_ascii=False)


def from_json(text: str) -> Any:
    """Parse a JSON string. Returns None for an empty string."""
    if text is None or text == "":
        return None
    return json.loads(text)


# --- Numeric coercion -------------------------------------------------------


def safe_float(value: Any, default: float | None = None) -> float | None:
    """Best-effort conversion to float.

    Accepts:
      - native ints / floats
      - strings with thousand and decimal separators in either US ("1,234.5")
        or European ("1.234,5" / "1 234,5") notation
      - optional trailing '%' (stripped, no division)
      - non-breaking space as thousand separator
    Returns `default` on any failure (None by default).
    """
    if value is None:
        return default
    if isinstance(value, bool):
        # bool is a subclass of int — refuse it explicitly
        return float(value)
    if isinstance(value, (int, float)):
        return float(value)
    if not isinstance(value, str):
        try:
            return float(value)
        except (TypeError, ValueError):
            return default

    s = value.replace(_NBSP, " ").strip().rstrip("%").strip().replace(" ", "")
    if not s:
        return default

    if "," in s and "." in s:
        # Decide which is the decimal separator by position: the rightmost wins.
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:
        # Ambiguous: "1,234" can mean 1234 (US thousand sep) or 1.234 (EU
        # decimal). Heuristic: if every comma is followed by exactly 3 digits
        # and the first chunk is all digits, treat as a thousand separator.
        # Otherwise treat as a decimal point.
        parts = s.split(",")
        if (
            all(p.isdigit() for p in parts)
            and all(len(p) == 3 for p in parts[1:])
        ):
            s = s.replace(",", "")
        else:
            s = s.replace(",", ".")

    try:
        return float(s)
    except ValueError:
        return default


def safe_int(value: Any, default: int | None = None) -> int | None:
    """Best-effort conversion to int.

    Goes through `safe_float` so it accepts the same exotic input shapes,
    then truncates toward zero.
    """
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    f = safe_float(value, default=None)
    if f is None:
        return default
    try:
        return int(f)
    except (OverflowError, ValueError):
        return default


# --- Strings ----------------------------------------------------------------


def normalize_string(value: Any) -> str:
    """Trim, NFKC-normalize and coerce to str.

    Returns "" for None.
    """
    if value is None:
        return ""
    s = str(value)
    s = unicodedata.normalize("NFKC", s)
    return s.strip()


def slugify(value: Any) -> str:
    """Lowercase ASCII slug suitable for filenames and SQLite ids.

    Collapses any non-alphanumeric run into a single dash and strips edges.
    """
    s = normalize_string(value).lower()
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode("ascii")
    s = _SLUG_SEP.sub("-", s)
    return s.strip("-")
