"""SQLite connection management for mt5-research-engine.

Module-level API:
- set_database_path(path) / get_database_path()
- get_connection()                    thread-local, lazy
- init_db()                           applies schema.sql idempotently
- execute(sql, params)                returns the cursor
- fetch_one(sql, params)              returns a sqlite3.Row or None
- fetch_all(sql, params)              returns list[sqlite3.Row]
- transaction(immediate=False)        context manager (BEGIN / COMMIT / ROLLBACK)
- close_connection()                  closes the thread-local connection

Design notes:
- One connection per thread (and therefore per worker process). Each worker
  process opens its own thread-local connection on first use, with WAL mode
  enabled so multiple processes can read/write concurrently.
- transaction(immediate=True) issues BEGIN IMMEDIATE, used by claim paths to
  serialize writers across processes and prevent two workers from grabbing
  the same job row.
- isolation_level=None turns off the sqlite3 module's implicit BEGINs so we
  control transaction boundaries ourselves through the transaction() helper.
"""

from __future__ import annotations

import logging
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable, Iterator, Sequence

from utils.exceptions import DatabaseError  # re-exported for callers

log = logging.getLogger(__name__)

__all__ = [
    "DatabaseError",
    "set_database_path",
    "get_database_path",
    "get_connection",
    "close_connection",
    "init_db",
    "execute",
    "executemany",
    "fetch_one",
    "fetch_all",
    "transaction",
]


_SCHEMA_FILE = Path(__file__).parent / "schema.sql"
_DEFAULT_BUSY_TIMEOUT_MS = 30_000

# Thread-local storage so each thread (and each worker process) holds its own
# connection. Module-level globals are shared per-process but not per-thread.
_state = threading.local()
_db_path: Path | None = None


# --- Configuration ----------------------------------------------------------


def set_database_path(path: str | Path) -> None:
    """Configure the database file used by subsequent get_connection() calls.

    Must be called once per process before any other function in this module.
    Calling it again with a different path will *not* close existing
    thread-local connections — call close_connection() first if needed.
    """
    global _db_path
    _db_path = Path(path)


def get_database_path() -> Path:
    if _db_path is None:
        raise DatabaseError(
            "Database path not configured. Call set_database_path() first."
        )
    return _db_path


# --- Connection -------------------------------------------------------------


def get_connection() -> sqlite3.Connection:
    """Return the thread-local sqlite3 connection, opening it lazily."""
    conn: sqlite3.Connection | None = getattr(_state, "conn", None)
    if conn is not None:
        return conn

    path = get_database_path()
    path.parent.mkdir(parents=True, exist_ok=True)

    # isolation_level=None: we manage BEGIN/COMMIT ourselves.
    # timeout (in seconds) is sqlite3's own busy-wait; we ALSO set
    # PRAGMA busy_timeout below for queries inside transactions.
    conn = sqlite3.connect(
        str(path),
        isolation_level=None,
        timeout=_DEFAULT_BUSY_TIMEOUT_MS / 1000,
        check_same_thread=True,
    )
    conn.row_factory = sqlite3.Row

    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute(f"PRAGMA busy_timeout = {_DEFAULT_BUSY_TIMEOUT_MS}")
        conn.execute("PRAGMA synchronous = NORMAL")
        conn.execute("PRAGMA foreign_keys = ON")
    except sqlite3.Error as e:
        conn.close()
        log.exception("failed to configure sqlite connection at %s", path)
        raise DatabaseError(f"Failed to configure connection: {e}") from e

    _state.conn = conn
    return conn


def close_connection() -> None:
    """Close the thread-local connection if one is open."""
    conn: sqlite3.Connection | None = getattr(_state, "conn", None)
    if conn is None:
        return
    try:
        conn.close()
    except sqlite3.Error:
        log.exception("error closing sqlite connection")
    finally:
        try:
            delattr(_state, "conn")
        except AttributeError:
            pass


# --- Schema -----------------------------------------------------------------


def init_db() -> None:
    """Apply schema.sql to the configured database. Idempotent.

    Note: sqlite3.Connection.executescript() issues an implicit COMMIT before
    running, so we must NOT wrap it in our own transaction() context manager.
    Each CREATE TABLE IF NOT EXISTS and CREATE INDEX IF NOT EXISTS is its own
    statement and rollback granularity at the per-statement level is fine.
    """
    if not _SCHEMA_FILE.is_file():
        raise DatabaseError(f"Schema file not found: {_SCHEMA_FILE}")
    sql = _SCHEMA_FILE.read_text(encoding="utf-8")
    conn = get_connection()
    try:
        conn.executescript(sql)
    except sqlite3.Error as e:
        log.exception("init_db failed")
        raise DatabaseError(f"init_db failed: {e}") from e


# --- Query helpers ----------------------------------------------------------


def execute(sql: str, params: Sequence[Any] | None = None) -> sqlite3.Cursor:
    """Execute a single statement and return the cursor."""
    try:
        return get_connection().execute(sql, params or ())
    except sqlite3.Error as e:
        log.exception("execute() failed: %s | params=%r", sql, params)
        raise DatabaseError(f"SQL execute failed: {e}") from e


def executemany(sql: str, seq_of_params: Iterable[Sequence[Any]]) -> sqlite3.Cursor:
    try:
        return get_connection().executemany(sql, seq_of_params)
    except sqlite3.Error as e:
        log.exception("executemany() failed: %s", sql)
        raise DatabaseError(f"SQL executemany failed: {e}") from e


def fetch_one(sql: str, params: Sequence[Any] | None = None) -> sqlite3.Row | None:
    try:
        return get_connection().execute(sql, params or ()).fetchone()
    except sqlite3.Error as e:
        log.exception("fetch_one() failed: %s | params=%r", sql, params)
        raise DatabaseError(f"SQL fetch_one failed: {e}") from e


def fetch_all(sql: str, params: Sequence[Any] | None = None) -> list[sqlite3.Row]:
    try:
        return get_connection().execute(sql, params or ()).fetchall()
    except sqlite3.Error as e:
        log.exception("fetch_all() failed: %s | params=%r", sql, params)
        raise DatabaseError(f"SQL fetch_all failed: {e}") from e


# --- Transactions -----------------------------------------------------------


@contextmanager
def transaction(immediate: bool = False) -> Iterator[sqlite3.Connection]:
    """BEGIN / COMMIT / ROLLBACK context manager.

    Args:
        immediate: when True, issues BEGIN IMMEDIATE — required by the job
            claim path so two workers cannot both succeed at grabbing the
            same row. Without it, two concurrent BEGINs could both read the
            same `pending` row before either UPDATE lands.
    """
    conn = get_connection()
    begin_sql = "BEGIN IMMEDIATE" if immediate else "BEGIN"
    try:
        conn.execute(begin_sql)
    except sqlite3.Error as e:
        log.exception("transaction begin failed")
        raise DatabaseError(f"BEGIN failed: {e}") from e

    try:
        yield conn
    except Exception:
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            log.exception("rollback failed")
        raise

    try:
        conn.execute("COMMIT")
    except sqlite3.Error as e:
        log.exception("commit failed")
        # Best-effort rollback; the COMMIT itself may have partially applied.
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        raise DatabaseError(f"COMMIT failed: {e}") from e
