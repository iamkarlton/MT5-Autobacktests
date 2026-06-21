"""Generate the .ini file consumed by MT5's strategy tester in batch mode.

The .ini lives in the job's `input/` folder. MT5 expects:
- UTF-16 LE with BOM encoding (this is what MT5 itself writes via the
  tester's "Save Configuration" menu).
- Windows path separators (backslash) inside the [Tester] values.
- Dates as YYYY.MM.DD (dots, not dashes).

The generator takes a job dict + auxiliary paths and writes the file. It
never launches MT5 and does not touch the database.

Precedence for resolving any field (highest first):
    1. job payload      (per-job overrides)
    2. mt5_config arg   (per-worker / global tester settings)
    3. hardcoded sane default
"""

from __future__ import annotations

import logging
from datetime import date, datetime
from pathlib import Path
from typing import Any, Mapping

from utils.exceptions import ConfigError

log = logging.getLogger(__name__)


# --- MT5 enums ---------------------------------------------------------------


# MT5 TestModel codes from the tester documentation.
_TEST_MODEL_MAP: dict[str, int] = {
    "every_tick": 0,
    "1_min_ohlc": 1,
    "open_prices": 2,
    "every_tick_real": 4,
}

# MT5 TestOptimization codes.
_OPT_MODE_MAP: dict[str, int] = {
    "none": 0,
    "off": 0,
    "disabled": 0,
    "slow": 1,
    "slow_complete": 1,
    "genetic": 2,
    "all_symbols": 3,
}

_DEFAULT_TEST_MODEL = "1_min_ohlc"


# --- Helpers ----------------------------------------------------------------


def _format_date(value: Any) -> str:
    """Format an ISO date or `date`/`datetime` to MT5's YYYY.MM.DD."""
    if isinstance(value, datetime):
        d = value.date()
    elif isinstance(value, date):
        d = value
    else:
        try:
            d = date.fromisoformat(str(value)[:10])
        except (ValueError, TypeError) as e:
            raise ConfigError(f"Cannot parse date {value!r}: {e}") from e
    return d.strftime("%Y.%m.%d")


def _win_path(p: Any) -> str:
    """Render a path with backslashes, as expected by MT5 .ini values."""
    return str(Path(p)).replace("/", "\\")


def _normalize_ea_name(name: Any) -> str:
    """MT5 wants the .ex5 extension on TestExpert; append it if missing."""
    s = str(name).strip()
    if not s:
        raise ConfigError("EA name is empty")
    if not s.lower().endswith(".ex5"):
        s = s + ".ex5"
    return s


def normalize_ea_ex5_name(name: Any) -> str:
    """Return the Expert filename MT5 expects (always ends with `.ex5`)."""
    return _normalize_ea_name(name)


def _resolve_dates(job: Mapping[str, Any], payload: Mapping[str, Any]) -> tuple[str, str]:
    start = payload.get("start_date")
    end = payload.get("end_date")
    if start and end:
        return _format_date(start), _format_date(end)
    # WFA fallback: default to the train leg if explicit start/end are absent.
    if job.get("type") == "wfa":
        start = payload.get("train_start")
        end = payload.get("train_end")
        if start and end:
            return _format_date(start), _format_date(end)
    raise ConfigError(
        f"job {job.get('id')}: payload missing start_date / end_date "
        f"(WFA jobs also accept train_start / train_end as a fallback)"
    )


def _resolve_test_model(
    payload: Mapping[str, Any],
    mt5_config: Mapping[str, Any] | None,
) -> int:
    name = (
        payload.get("test_model")
        or (mt5_config or {}).get("default_test_model")
        or _DEFAULT_TEST_MODEL
    )
    if name not in _TEST_MODEL_MAP:
        raise ConfigError(
            f"unknown test_model {name!r}; "
            f"expected one of {sorted(_TEST_MODEL_MAP)}"
        )
    return _TEST_MODEL_MAP[name]


def _resolve_optimization_mode(
    job_type: str, payload: Mapping[str, Any]
) -> int:
    explicit = payload.get("optimization")
    if isinstance(explicit, bool):
        return _OPT_MODE_MAP["genetic"] if explicit else _OPT_MODE_MAP["none"]
    if isinstance(explicit, str):
        key = explicit.lower()
        if key not in _OPT_MODE_MAP:
            raise ConfigError(
                f"unknown optimization mode {explicit!r}; "
                f"expected one of {sorted(set(_OPT_MODE_MAP))}"
            )
        return _OPT_MODE_MAP[key]
    if isinstance(explicit, int):
        if explicit not in {0, 1, 2, 3}:
            raise ConfigError(f"invalid optimization mode int {explicit!r}")
        return explicit
    # Default by job type.
    if job_type == "optimization":
        return _OPT_MODE_MAP["genetic"]
    return _OPT_MODE_MAP["none"]


def _resolve_ea(
    payload: Mapping[str, Any],
    mt5_config: Mapping[str, Any] | None,
) -> str:
    ea = payload.get("ea_name") or (mt5_config or {}).get("ea_name")
    if not ea:
        raise ConfigError(
            "EA name missing — supply payload['ea_name'] or mt5_config['ea_name']"
        )
    return _normalize_ea_name(ea)


def _maybe_fixed_spread(
    job: Mapping[str, Any],
    payload: Mapping[str, Any],
    mt5_config: Mapping[str, Any] | None,
) -> int | None:
    """Compute TestFixedSpread for stress jobs.

    Order of precedence:
      1. payload.fixed_spread (explicit)
      2. mt5_config.base_spread × payload.spread_multiplier
    Returns None when nothing applies.
    """
    if job.get("type") != "stress":
        return None
    if "fixed_spread" in payload:
        try:
            return int(payload["fixed_spread"])
        except (TypeError, ValueError) as e:
            raise ConfigError(
                f"invalid fixed_spread {payload['fixed_spread']!r}: {e}"
            ) from e
    base = (mt5_config or {}).get("base_spread")
    mult = payload.get("spread_multiplier")
    if base is not None and mult is not None:
        try:
            return int(round(float(base) * float(mult)))
        except (TypeError, ValueError) as e:
            raise ConfigError(f"invalid spread inputs: {e}") from e
    return None


# --- Validation -------------------------------------------------------------


_REQUIRED_JOB_FIELDS = ("id", "type", "strategy", "symbol", "timeframe")


def _validate_job(job: Mapping[str, Any]) -> Mapping[str, Any]:
    """Ensure the job carries every field generate_ini needs."""
    for field in _REQUIRED_JOB_FIELDS:
        if field not in job or job[field] in (None, ""):
            raise ConfigError(f"job missing required field {field!r}")
    payload = job.get("payload")
    if payload is None:
        return {}
    if not isinstance(payload, Mapping):
        raise ConfigError(
            f"job {job['id']}: payload must be a mapping, got {type(payload).__name__}"
        )
    return payload


# --- Public API -------------------------------------------------------------


def generate_ini(
    job: Mapping[str, Any],
    ini_path: str | Path,
    set_path: str | Path,
    report_path: str | Path,
    mt5_config: Mapping[str, Any] | None = None,
    tester_inputs: list[str] | str | None = None,
) -> Path:
    """Write the MT5 strategy-tester .ini for `job`.

    Args:
        job: job dict (e.g. from `JobRepository.get_job()`). Must carry
            id, type, strategy, symbol, timeframe and a payload mapping.
        ini_path: target file for the .ini (created if its parent exists).
        set_path: path to the .set parameter file (referenced inside .ini
            for the GUI, but optimization actually reads `tester_inputs`).
        report_path: path where MT5 will write the HTML report.
        mt5_config: optional per-worker / global tester settings:
            default_test_model, ea_name, deposit, currency, leverage,
            base_spread (for stress).
        tester_inputs: parameter lines to embed verbatim under a
            `[TesterInputs]` section. MT5 reads optimization ranges from
            HERE, not from `ExpertParameters=`. Accepts either a list of
            lines or a single multi-line string. When None, no section is
            written and the EA runs with its default inputs.

    Returns:
        The absolute Path of the file that was written.

    Raises:
        ConfigError: missing or invalid required fields.
    """
    payload = _validate_job(job)
    job_type = job["type"]

    start_str, end_str = _resolve_dates(job, payload)
    test_model = _resolve_test_model(payload, mt5_config)
    opt_mode = _resolve_optimization_mode(job_type, payload)
    ea = _resolve_ea(payload, mt5_config)
    fixed_spread = _maybe_fixed_spread(job, payload, mt5_config)

    cfg = mt5_config or {}

    # Modern MT5 expects keys WITHOUT the "Test" prefix (canonical builds 1600+).
    # The old "TestExpert=" / "TestSymbol=" style is a MT4 legacy and is
    # silently ignored by modern MT5 terminals — the .ini is read, but no
    # tester runs. Use the canonical names.
    lines: list[str] = [
        "; ----------------------------------------------------------------",
        "; MT5 strategy-tester configuration",
        f"; Job id      : {job['id']}",
        f"; Job type    : {job_type}",
        f"; Strategy    : {job['strategy']}",
        f"; Symbol / TF : {job['symbol']} / {job['timeframe']}",
        f"; Date range  : {start_str} -> {end_str}",
        "; Generated by mt5-research-engine — do not edit by hand.",
        "; ----------------------------------------------------------------",
        "[Tester]",
        f"Expert={ea}",
        f"ExpertParameters={_win_path(set_path)}",
        f"Symbol={job['symbol']}",
        f"Period={job['timeframe']}",
        f"Model={test_model}",
        f"Optimization={opt_mode}",
        f"FromDate={start_str}",
        f"ToDate={end_str}",
        "ForwardMode=0",
        f"Report={_win_path(report_path)}",
        "ReplaceReport=1",
        "ShutdownTerminal=1",
    ]

    if "deposit" in cfg:
        lines.append(f"Deposit={cfg['deposit']}")
    if "currency" in cfg:
        lines.append(f"Currency={cfg['currency']}")
    if "leverage" in cfg:
        lines.append(f"Leverage={cfg['leverage']}")
    lines.append("ExecutionMode=0")
    if fixed_spread is not None:
        lines.append(f"FixedSpread={fixed_spread}")

    # Embed [TesterInputs] — MT5 reads optimization ranges from here.
    if tester_inputs:
        inputs_lines: list[str]
        if isinstance(tester_inputs, str):
            inputs_lines = tester_inputs.splitlines()
        else:
            inputs_lines = list(tester_inputs)
        # Drop empty lines so the section stays clean.
        inputs_lines = [ln for ln in inputs_lines if ln.strip()]
        if inputs_lines:
            lines.append("")
            lines.append("[TesterInputs]")
            lines.extend(inputs_lines)

    content = "\n".join(lines) + "\n"

    ini_path = Path(ini_path)
    ini_path.parent.mkdir(parents=True, exist_ok=True)
    # "utf-16" tells Python to emit the BOM and the native byte order
    # (LE on Windows / macOS / x86 Linux). MT5 reads UTF-16 LE with BOM.
    # write_text uses newline=None, so '\n' becomes '\r\n' on Windows.
    ini_path.write_text(content, encoding="utf-16")

    log.info(
        "generated MT5 .ini at %s (job_id=%s type=%s)",
        ini_path, job["id"], job_type,
    )
    return ini_path
