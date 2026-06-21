"""Structured logging setup, multiprocessing-friendly.

setup_logger() returns a named `logging.Logger`:
- Always attaches a stderr handler with the platform-standard format.
- Optionally attaches a FileHandler when `log_file` is provided.
- Idempotent inside a single process: a second call with the same `name`
  returns the same logger without duplicating handlers.

Multiprocessing notes
---------------------
Python's stdlib FileHandler is NOT safe across processes writing to the same
file: log lines can interleave or be truncated. The convention in this
project is therefore one log file per worker process — e.g. pass
`logs/worker_<id>.log`, not a shared `platform.log`.

A queue-based handler could lift that restriction, but is overkill for a
single-machine research workstation.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path


_DEFAULT_FORMAT = (
    "%(asctime)s %(levelname)-7s [%(processName)s:%(process)d] "
    "%(name)s %(module)s | %(message)s"
)
_DEFAULT_DATEFMT = "%Y-%m-%dT%H:%M:%S"


def setup_logger(
    name: str,
    log_file: str | Path | None = None,
    level: str | int = "INFO",
) -> logging.Logger:
    """Return a configured `logging.Logger`.

    Args:
        name: dot-separated logger name (e.g. "worker.mt5_01").
        log_file: optional path to a per-process log file. Parent dir is
            created on demand.
        level: log level as a string ("DEBUG", "INFO", ...) or int constant.

    Returns:
        The configured logger. Repeated calls with the same `name` return the
        same instance and do not stack handlers.
    """
    logger = logging.getLogger(name)
    logger.setLevel(level)
    # Don't propagate to root: the dashboard / scripts may add their own
    # handlers at the root, and propagation would double every message.
    logger.propagate = False

    if logger.handlers:
        # Already configured in this process. Only update the level so
        # callers can re-tune verbosity without rebuilding handlers.
        return logger

    formatter = logging.Formatter(_DEFAULT_FORMAT, datefmt=_DEFAULT_DATEFMT)

    stream = logging.StreamHandler(sys.stderr)
    stream.setFormatter(formatter)
    logger.addHandler(stream)

    if log_file is not None:
        file_path = Path(log_file)
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_handler = logging.FileHandler(file_path, encoding="utf-8")
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)

    return logger


def reset_logger(name: str) -> None:
    """Remove every handler attached to `name`. Intended for tests."""
    logger = logging.getLogger(name)
    for handler in list(logger.handlers):
        try:
            handler.close()
        finally:
            logger.removeHandler(handler)
