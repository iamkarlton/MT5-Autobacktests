"""Tests for src.utils.exceptions."""

from __future__ import annotations

from utils.exceptions import (
    ConfigError,
    DatabaseError,
    JobError,
    MT5ExecutionError,
    MT5ResearchError,
    MT5TimeoutError,
    ParsingError,
    ReportNotFoundError,
    ScoringError,
    WFAError,
)


def test_all_inherit_from_base() -> None:
    for exc in (
        ConfigError,
        DatabaseError,
        JobError,
        MT5ExecutionError,
        ParsingError,
        ReportNotFoundError,
        ScoringError,
        WFAError,
    ):
        assert issubclass(exc, MT5ResearchError)


def test_timeout_is_execution_error() -> None:
    assert issubclass(MT5TimeoutError, MT5ExecutionError)
    assert issubclass(MT5TimeoutError, MT5ResearchError)


def test_database_error_reexported_from_db_module() -> None:
    """Module 2 callers import DatabaseError from db.database — must still work."""
    from db.database import DatabaseError as DBE
    assert DBE is DatabaseError
