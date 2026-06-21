"""Parse MT5 runtime errors and surface actionable suggestions.

A typical MT5 Tester error line looks like:

    critical runtime error 502 in OnInit function (array out of range,
    module Experts\\1-EA_VwapRvolTrend.ex5, file CRegime.mqh, line 26,
    col 18)

This module turns that wall of text into structured fields and matches
the error code (or message keywords) against a small troubleshooting
guide. No magic — just regexes and a hand-curated dict — but it saves
the user from having to Google MT5 error codes.
"""

from __future__ import annotations

import re
from typing import Any, Mapping


# Main regex: captures error code + function + the parenthesized payload.
_RUNTIME_ERROR_RE = re.compile(
    r"(?:critical\s+)?runtime\s+error\s+(?P<code>\d+)"
    r"(?:\s+in\s+(?P<function>\w+)\s+function)?"
    r"\s*\((?P<payload>[^)]+)\)?",
    re.IGNORECASE,
)

# Sub-regexes pulled from the payload (comma-separated key:value-ish parts).
_MODULE_RE = re.compile(r"module\s+(?P<module>[^\s,]+)", re.IGNORECASE)
_FILE_RE = re.compile(r"file\s+(?P<file>[^\s,]+)", re.IGNORECASE)
_LINE_RE = re.compile(r"line\s+(?P<line>\d+)", re.IGNORECASE)
_COL_RE = re.compile(r"col\s+(?P<col>\d+)", re.IGNORECASE)

# Plain OnInit-non-zero (no error code) — the "your EA returned 1 in OnInit" case.
_ONINIT_NONZERO_RE = re.compile(
    r"OnInit\s+returned\s+non-?zero\s+code\s+(?P<retcode>-?\d+)",
    re.IGNORECASE,
)


def parse_mt5_error(message: str | None) -> dict[str, Any]:
    """Return a structured dict from a Tester error string.

    Shape:
        {
          "raw":       original message,
          "kind":      "runtime_error" | "oninit_nonzero" | "unknown",
          "code":      int | None,            (runtime error code)
          "function":  "OnInit" | "OnTick" | ... | None,
          "summary":   short human-readable description (e.g. "array out of range"),
          "module":    e.g. "Experts\\1-EA_VwapRvolTrend.ex5" | None,
          "file":      "CRegime.mqh" | None,  (source file inside the EA project)
          "line":      int | None,
          "col":       int | None,
          "retcode":   int | None,            (for oninit_nonzero only)
        }
    """
    out: dict[str, Any] = {
        "raw":      message or "",
        "kind":     "unknown",
        "code":     None,
        "function": None,
        "summary":  None,
        "module":   None,
        "file":     None,
        "line":     None,
        "col":      None,
        "retcode":  None,
    }
    if not message:
        return out

    m = _RUNTIME_ERROR_RE.search(message)
    if m:
        out["kind"] = "runtime_error"
        try:
            out["code"] = int(m.group("code"))
        except (TypeError, ValueError):
            pass
        out["function"] = m.group("function")
        payload = m.group("payload") or ""
        # The payload's leading comma-separated chunk is usually the summary
        # (e.g. "array out of range"). Drop the first key-ish slug if present.
        first_part = payload.split(",", 1)[0].strip()
        if first_part and ":" not in first_part:
            out["summary"] = first_part
        mm = _MODULE_RE.search(payload)
        if mm:
            out["module"] = mm.group("module")
        mm = _FILE_RE.search(payload)
        if mm:
            out["file"] = mm.group("file")
        mm = _LINE_RE.search(payload)
        if mm:
            out["line"] = int(mm.group("line"))
        mm = _COL_RE.search(payload)
        if mm:
            out["col"] = int(mm.group("col"))
        return out

    m = _ONINIT_NONZERO_RE.search(message)
    if m:
        out["kind"] = "oninit_nonzero"
        out["function"] = "OnInit"
        try:
            out["retcode"] = int(m.group("retcode"))
        except (TypeError, ValueError):
            pass
        out["summary"] = "EA's OnInit() returned a non-zero code (user-level reject)"
        return out

    return out


# --- Troubleshooting guide ------------------------------------------------
# Keys are MT5 runtime error codes. Each entry has:
#   title:       one-line description
#   likely:      list of plausible root causes
#   actions:     list of suggested next steps
#
# See https://www.mql5.com/en/docs/runtime_errors for the full code list.

_TROUBLESHOOTING: dict[int, dict[str, Any]] = {
    502: {
        "title": "Array out of range",
        "likely": [
            "The EA reads a bar/array index that doesn't exist yet — "
            "typically when the test period starts before enough history is "
            "loaded for an indicator's longest period.",
            "The EA loops over a fixed-size buffer and goes past its end.",
            "Symbol-specific arrays are queried before all required symbols "
            "have synced (multi-symbol EAs hit this).",
        ],
        "actions": [
            "Inspect the source file/line shown above — it points exactly at "
            "the bad array access in YOUR EA code.",
            "Try a later start_date (push the period forward by N bars to "
            "let indicators warm up).",
            "If the EA uses a higher-TF indicator (H4/D1), ensure the test "
            "period covers enough bars on THAT timeframe too.",
            "Add a `if (bar_index < array_size)` guard in the EA's MQL5 code.",
        ],
    },
    4101: {
        "title": "Invalid trade volume",
        "likely": [
            "EA computed a position size below the broker's minimum lot.",
            "Lot rounding logic isn't aligned with the symbol's volume step.",
        ],
        "actions": [
            "Lower the risk/lot size parameter, or set a higher deposit.",
            "Check the symbol specifications (min/max/step volume) on this broker.",
        ],
    },
    4109: {
        "title": "Trade is not allowed",
        "likely": [
            "Symbol/account doesn't allow algorithmic trading in this market state.",
        ],
        "actions": [
            "Enable AutoTrading on the chart / account.",
            "Check the symbol is tradable on the broker demo account.",
        ],
    },
    4111: {
        "title": "Not enough money",
        "likely": [
            "Test deposit too low for the position size the EA tries to open.",
        ],
        "actions": [
            "Increase deposit in tester.deposit (config/global.yaml or strategy YAML).",
            "Lower risk per trade in the EA params.",
        ],
    },
}


def suggest_fixes(
    parsed: Mapping[str, Any],
    config: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Look up troubleshooting tips for a parsed error.

    Returns:
        {
          "title":   short error name (e.g. "Array out of range"),
          "likely":  list[str] — plausible root causes
          "actions": list[str] — concrete things to try
          "doc_url": link to MT5 docs (when applicable)
        }
    """
    kind = parsed.get("kind")
    if kind == "oninit_nonzero":
        # Already handled (and well-explained) by the log_scanner message.
        return {
            "title":  "EA refused to initialize (OnInit returned non-zero)",
            "likely": [
                "The EA's OnInit() actively rejected the configuration — "
                "typically an internal symbol/timeframe whitelist mismatch.",
                "Required external data (CSV, indicator handles) couldn't be loaded.",
                "Param values are outside the EA's accepted range.",
            ],
            "actions": [
                "Look for a `Symboles_Tradables` / `Symbol_Whitelist` / similar "
                "param in the EA — make sure your test symbol is included.",
                "Check the EA's expected input file (e.g. news calendar CSV) "
                "exists at the path the EA expects.",
                "Use the Parameters editor above to tighten or widen ranges.",
            ],
            "doc_url": "",
        }

    if kind != "runtime_error":
        return {
            "title":  "Unrecognized MT5 error",
            "likely": ["No diagnostic available — see the raw message below."],
            "actions": ["Open the MT5 Tester log for the full context."],
            "doc_url": "https://www.mql5.com/en/docs/runtime_errors",
        }

    code = parsed.get("code")
    entry = _TROUBLESHOOTING.get(int(code) if code is not None else -1)
    if not entry:
        return {
            "title":  f"MT5 runtime error {code}",
            "likely": [parsed.get("summary") or "No known diagnostic for this code."],
            "actions": [
                "Search the MQL5 docs for runtime error code "
                f"{code} — link below.",
                "Inspect the source file/line shown above.",
            ],
            "doc_url": "https://www.mql5.com/en/docs/runtime_errors",
        }

    return {
        "title":   entry["title"],
        "likely":  entry["likely"],
        "actions": entry["actions"],
        "doc_url": "https://www.mql5.com/en/docs/runtime_errors",
    }


def has_known_diagnosis(parsed: Mapping[str, Any]) -> bool:
    """True if `parsed` is either a known kind or a known error code."""
    if parsed.get("kind") in ("oninit_nonzero",):
        return True
    code = parsed.get("code")
    if code is None:
        return False
    return int(code) in _TROUBLESHOOTING


def format_mt5_failure(log_path, error_message: str) -> str:
    """One-line diagnosis for runner log from mt5.log tail + error message."""
    from pathlib import Path
    p = Path(log_path)
    parsed = parse_mt5_error(error_message)
    if p.is_file():
        try:
            tail = p.read_text(encoding="utf-8", errors="replace")[-4000:]
            for line in reversed(tail.splitlines()):
                if "runtime error" in line.lower() or "oninit" in line.lower():
                    parsed = parse_mt5_error(line)
                    break
        except OSError:
            pass
    tips = suggest_fixes(parsed)
    loc = ""
    if parsed.get("file"):
        loc = f" at {parsed['file']}:{parsed.get('line')}"
    return f"{tips['title']}{loc}"
