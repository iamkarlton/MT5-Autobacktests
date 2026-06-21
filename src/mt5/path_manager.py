"""Filesystem layout for a job's per-run folder.

The contract is fixed:

    runs/{phase}/{strategy}/{symbol}_{timeframe}/job_{id:06d}[_cycle_NN]/
        input/      # .ini, .set
        output/     # report HTML, equity CSV, other artifacts
        logs/       # worker log for this job
        temp/       # scratch (cleaned by housekeeping later)

A `job` is a plain dict (the row returned by `JobRepository.get_job()`).
This module never touches the database; callers pass everything in.

Windows considerations:
- The reserved characters <>:"/\\|?* are scrubbed to '_'.
- Trailing dots and spaces are stripped (Windows refuses "foo." and "foo ").
- Path length on default Windows configurations is capped at 260 chars; the
  zero-padded layout keeps every job folder well under that limit.
"""

from __future__ import annotations

import re
import string
from pathlib import Path
from typing import Any, Mapping


_FORBIDDEN_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_CONTROL_CHARS = "".join(chr(c) for c in range(32))
_DEFAULT_PLACEHOLDER = "any"
_JOB_ID_WIDTH = 6
_CYCLE_WIDTH = 2


# --- Project root -----------------------------------------------------------


def get_project_root() -> Path:
    """Return the absolute path of the project root.

    Convention: this file lives at `<project>/src/mt5/path_manager.py`, so
    the root is two `parents` up. We additionally check for a `config/`
    directory to catch the rare case where someone copy-pastes the file
    elsewhere.
    """
    candidate = Path(__file__).resolve().parents[2]
    if (candidate / "config").is_dir():
        return candidate

    # Fallback: walk up from the current working directory.
    for p in [Path.cwd().resolve(), *Path.cwd().resolve().parents]:
        if (p / "config").is_dir() and (p / "src").is_dir():
            return p

    raise RuntimeError(
        f"Cannot locate project root from {__file__!r}: "
        f"expected a 'config/' directory next to it."
    )


# --- Sanitization -----------------------------------------------------------


def _safe(name: str | None) -> str:
    """Make `name` safe for a Windows path segment without altering case.

    - Replaces forbidden chars (<>:"/\\|?*) and control chars with '_'.
    - Strips trailing dots and whitespace.
    - Returns the placeholder when the result would be empty.
    """
    if not name:
        return _DEFAULT_PLACEHOLDER
    cleaned = _FORBIDDEN_CHARS.sub("_", str(name)).strip()
    cleaned = cleaned.rstrip(". ").strip()
    cleaned = cleaned.translate(str.maketrans("", "", _CONTROL_CHARS))
    return cleaned or _DEFAULT_PLACEHOLDER


def _get_job_field(job: Mapping[str, Any], key: str, *, required: bool = False) -> Any:
    if key not in job:
        if required:
            raise KeyError(f"path_manager: job is missing required field {key!r}")
        return None
    return job[key]


def _job_id_int(job: Mapping[str, Any]) -> int:
    raw = _get_job_field(job, "id", required=True)
    try:
        return int(raw)
    except (TypeError, ValueError) as e:
        raise ValueError(f"path_manager: job 'id' is not an int: {raw!r}") from e


def _job_id_str(job: Mapping[str, Any]) -> str:
    """Plain (non-padded) job id used inside filenames."""
    return str(_job_id_int(job))


def _job_id_padded(job: Mapping[str, Any]) -> str:
    return f"{_job_id_int(job):0{_JOB_ID_WIDTH}d}"


# --- Public API -------------------------------------------------------------


def build_run_dir(job: Mapping[str, Any]) -> Path:
    """Return the absolute path of the run folder for `job`.

    Does NOT create anything on disk — use `ensure_run_dir` for that.
    """
    phase = _safe(_get_job_field(job, "type", required=True))
    strategy = _safe(_get_job_field(job, "strategy", required=True))
    symbol = _safe(_get_job_field(job, "symbol") or _DEFAULT_PLACEHOLDER)
    timeframe = _safe(_get_job_field(job, "timeframe") or _DEFAULT_PLACEHOLDER)
    job_folder = _job_id_padded(job)

    if phase == "wfa":
        cycle = (job.get("payload") or {}).get("cycle") if isinstance(
            job.get("payload"), Mapping
        ) else None
        if cycle is not None:
            try:
                cycle_int = int(cycle)
            except (TypeError, ValueError) as e:
                raise ValueError(
                    f"path_manager: WFA job cycle is not an int: {cycle!r}"
                ) from e
            job_folder = f"{job_folder}_cycle_{cycle_int:0{_CYCLE_WIDTH}d}"

    return (
        get_project_root()
        / "runs"
        / phase
        / strategy
        / f"{symbol}_{timeframe}"
        / f"job_{job_folder}"
    )


def ensure_run_dir(job: Mapping[str, Any]) -> Path:
    """Create the run folder and its standard subfolders. Returns the run dir."""
    run_dir = build_run_dir(job)
    for sub in ("input", "output", "logs", "temp"):
        (run_dir / sub).mkdir(parents=True, exist_ok=True)
    return run_dir


def get_ini_path(job: Mapping[str, Any]) -> Path:
    """Path to the per-job MT5 .ini file."""
    return build_run_dir(job) / "input" / f"config_job_{_job_id_str(job)}.ini"


def get_set_path(job: Mapping[str, Any]) -> Path:
    """Path to the per-job MT5 .set parameter file."""
    return build_run_dir(job) / "input" / f"params_job_{_job_id_str(job)}.set"


def get_report_path(job: Mapping[str, Any]) -> Path:
    """Path to the per-job HTML report MT5 should produce."""
    strategy = _safe(_get_job_field(job, "strategy", required=True))
    symbol = _safe(_get_job_field(job, "symbol") or _DEFAULT_PLACEHOLDER)
    timeframe = _safe(_get_job_field(job, "timeframe") or _DEFAULT_PLACEHOLDER)
    filename = f"report_{_job_id_str(job)}_{strategy}_{symbol}_{timeframe}.html"
    return build_run_dir(job) / "output" / filename


def get_worker_log_path(job: Mapping[str, Any]) -> Path:
    """Path to the per-job worker log."""
    return build_run_dir(job) / "logs" / f"worker_job_{_job_id_str(job)}.log"


def get_equity_curve_path(job: Mapping[str, Any]) -> Path:
    """Path to the extracted equity-curve CSV."""
    return build_run_dir(job) / "output" / f"equity_curve_job_{_job_id_str(job)}.csv"
