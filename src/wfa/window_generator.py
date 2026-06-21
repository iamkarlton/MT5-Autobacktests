"""Generate sliding Walk-Forward windows over a date range.

Public API:
- generate_wfa_windows(start, end, ...) -> list[dict]
- validate_wfa_config(config) -> None  (raises WFAError on failure)

Durations can be expressed in years/months (calendar-friendly) or in raw
days. Years/months are approximated as 365/30 days; that's fine for window
sizing — backtests don't need calendar-exact boundaries.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Mapping

from utils.exceptions import WFAError


# --- Helpers ----------------------------------------------------------------


def _years_to_days(years: float | int) -> int:
    return int(round(float(years) * 365))


def _months_to_days(months: float | int) -> int:
    return int(round(float(months) * 30))


def _to_date(value: Any) -> date:
    if value is None:
        raise WFAError("date value is None")
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value[:10])
        except ValueError as e:
            raise WFAError(f"invalid date string {value!r}: {e}") from e
    raise WFAError(f"cannot coerce to date: {value!r}")


# --- Public API -------------------------------------------------------------


def generate_wfa_windows(
    start_date: str | date | datetime,
    end_date: str | date | datetime,
    *,
    train_years: float | None = None,
    test_years: float | None = None,
    step_months: float | int | None = None,
    train_days: int | None = None,
    test_days: int | None = None,
    step_days: int | None = None,
    min_cycles: int = 1,
    max_cycles: int | None = None,
) -> list[dict[str, Any]]:
    """Generate sliding (train, test) windows that fit inside [start, end].

    Specify durations EITHER in calendar units (`train_years`, `test_years`,
    `step_months`) OR in raw days (`train_days`, `test_days`, `step_days`).
    Mixed forms are allowed; days take precedence when both are set.

    Returns:
        list of dicts: {cycle, train_start, train_end, test_start, test_end}
        with dates as ISO YYYY-MM-DD strings and cycles 1-indexed.

    Raises:
        WFAError: invalid inputs, fewer than `min_cycles` windows fit.
    """
    if train_days is None and train_years is not None:
        train_days = _years_to_days(train_years)
    if test_days is None and test_years is not None:
        test_days = _years_to_days(test_years)
    if step_days is None and step_months is not None:
        step_days = _months_to_days(step_months)

    if train_days is None or test_days is None or step_days is None:
        raise WFAError(
            "must provide train + test + step durations "
            "(via *_days OR train_years/test_years/step_months)"
        )
    if train_days <= 0 or test_days <= 0 or step_days <= 0:
        raise WFAError(
            f"durations must be > 0 (train={train_days}, test={test_days}, step={step_days})"
        )
    if min_cycles < 1:
        raise WFAError(f"min_cycles must be >= 1, got {min_cycles}")
    if max_cycles is not None and max_cycles < 1:
        raise WFAError(f"max_cycles must be >= 1 or None, got {max_cycles}")

    s = _to_date(start_date)
    e = _to_date(end_date)
    if e <= s:
        raise WFAError(f"end ({e}) must be after start ({s})")

    windows: list[dict[str, Any]] = []
    is_start = s
    cycle = 1
    while True:
        is_end = is_start + timedelta(days=train_days)
        oos_start = is_end
        oos_end = oos_start + timedelta(days=test_days)
        if oos_end > e:
            break
        windows.append(
            {
                "cycle": cycle,
                "train_start": is_start.isoformat(),
                "train_end": is_end.isoformat(),
                "test_start": oos_start.isoformat(),
                "test_end": oos_end.isoformat(),
            }
        )
        if max_cycles is not None and len(windows) >= max_cycles:
            break
        is_start = is_start + timedelta(days=step_days)
        cycle += 1

    if len(windows) < min_cycles:
        raise WFAError(
            f"only {len(windows)} WFA window(s) fit in [{s} .. {e}] "
            f"with train={train_days}d test={test_days}d step={step_days}d; "
            f"min_cycles={min_cycles}"
        )

    return windows


def validate_wfa_config(config: Mapping[str, Any]) -> None:
    """Validate the shape of a WFA config mapping. Raises WFAError on issue."""
    if not isinstance(config, Mapping):
        raise WFAError("wfa config must be a mapping")

    window = config.get("window")
    if window is None or not isinstance(window, Mapping):
        raise WFAError("wfa config: 'window' must be a mapping")

    has_days = any(
        window.get(k) is not None
        for k in ("in_sample_days", "out_of_sample_days", "train_days", "test_days", "step_days")
    )
    has_years = any(
        window.get(k) is not None for k in ("train_years", "test_years", "step_months")
    )
    if not has_days and not has_years:
        raise WFAError(
            "wfa.window must declare durations as *_days OR "
            "train_years/test_years/step_months"
        )

    for k in (
        "in_sample_days", "out_of_sample_days", "train_days", "test_days",
        "step_days", "step_months",
    ):
        v = window.get(k)
        if v is not None:
            try:
                if int(v) <= 0:
                    raise WFAError(f"wfa.window.{k} must be > 0, got {v}")
            except (TypeError, ValueError) as e:
                raise WFAError(f"wfa.window.{k} must be numeric, got {v!r}") from e

    for k in ("train_years", "test_years"):
        v = window.get(k)
        if v is not None:
            try:
                if float(v) <= 0:
                    raise WFAError(f"wfa.window.{k} must be > 0, got {v}")
            except (TypeError, ValueError) as e:
                raise WFAError(f"wfa.window.{k} must be numeric, got {v!r}") from e

    min_cycles = config.get("min_cycles")
    if min_cycles is not None:
        try:
            if int(min_cycles) < 1:
                raise WFAError(f"wfa.min_cycles must be >= 1, got {min_cycles}")
        except (TypeError, ValueError) as e:
            raise WFAError(f"wfa.min_cycles must be int, got {min_cycles!r}") from e
