"""Custom exception hierarchy for mt5-research-engine.

All raised exceptions in `src/` inherit from `MT5ResearchError`, so callers
can catch every platform-specific error in one shot without swallowing
unrelated stdlib exceptions:

    try:
        ...
    except MT5ResearchError:
        ...
"""

from __future__ import annotations


class MT5ResearchError(Exception):
    """Base class for every platform-specific error."""


# --- Configuration ----------------------------------------------------------


class ConfigError(MT5ResearchError):
    """Invalid, missing or unparsable configuration."""


# --- Database / queue -------------------------------------------------------


class DatabaseError(MT5ResearchError):
    """Database-level failure: connection, schema or query."""


class JobError(MT5ResearchError):
    """Invalid job state, transition or payload."""


# --- MT5 execution ----------------------------------------------------------


class MT5ExecutionError(MT5ResearchError):
    """The MT5 terminal failed (crash, non-zero exit, unusable state)."""


class MT5TimeoutError(MT5ExecutionError):
    """An MT5 backtest exceeded its allotted runtime and was killed."""


# --- Reporting / parsing ----------------------------------------------------


class ReportNotFoundError(MT5ResearchError):
    """The expected HTML report file is missing after MT5 exited."""


class ParsingError(MT5ResearchError):
    """The HTML report could not be parsed into structured metrics."""


# --- Scoring / WFA ----------------------------------------------------------


class ScoringError(MT5ResearchError):
    """Filter, scorer or ranking failed."""


class WFAError(MT5ResearchError):
    """Walk-forward analysis failed (window generation or aggregation)."""
