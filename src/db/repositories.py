"""Typed repositories on top of src.db.database.

Each repository is a thin namespace of @staticmethods. They:
- accept and return plain dicts (sqlite3.Row is converted on the way out),
- serialize / deserialize JSON columns transparently,
- log every error before re-raising as DatabaseError.

The expensive method is JobRepository.fetch_next_pending_job(): it claims a
job atomically using BEGIN IMMEDIATE so two workers cannot grab the same row.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any

from .database import (
    DatabaseError,
    execute,
    fetch_all,
    fetch_one,
    transaction,
)

log = logging.getLogger(__name__)


# --- Helpers ----------------------------------------------------------------


def _now_iso() -> str:
    """UTC ISO-8601 timestamp at second resolution.

    Format chosen so lexicographic ordering == chronological ordering.
    """
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _to_json(value: Any) -> str | None:
    """Serialize Python value to JSON. Pass-through for None and existing JSON strings."""
    if value is None:
        return None
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, default=str, ensure_ascii=False)
    except (TypeError, ValueError) as e:
        raise DatabaseError(f"Cannot serialize value to JSON: {e}") from e


def _from_json(value: Any) -> Any:
    """Deserialize a JSON column. Return the raw value if it isn't valid JSON."""
    if value is None or not isinstance(value, str):
        return value
    try:
        return json.loads(value)
    except (json.JSONDecodeError, ValueError):
        return value


def _row_to_dict(row: sqlite3.Row | None, *, json_fields: tuple[str, ...] = ()) -> dict | None:
    if row is None:
        return None
    out = dict(row)
    for f in json_fields:
        if f in out:
            out[f] = _from_json(out[f])
    return out


def _rows_to_dicts(
    rows: list[sqlite3.Row], *, json_fields: tuple[str, ...] = ()
) -> list[dict]:
    return [_row_to_dict(r, json_fields=json_fields) or {} for r in rows]


# --- Jobs -------------------------------------------------------------------


_JOB_COLUMNS = (
    "id, type, strategy, symbol, timeframe, status, priority, parent_id, "
    "group_id, payload, retries, max_retries, run_dir, mt5_instance_id, "
    "error_message, created_at, started_at, finished_at, "
    "processed_by_orchestrator"
)

_ALLOWED_JOB_TYPES = {"optimization", "selection", "wfa", "stress", "analysis"}
_ALLOWED_JOB_STATUSES = {"pending", "running", "done", "failed", "cancelled"}


class JobRepository:
    """CRUD and lifecycle helpers for the `jobs` table."""

    @staticmethod
    def create_job(job: dict[str, Any]) -> int:
        """Insert a new job and return its id.

        Required keys: type, strategy, group_id.
        Optional keys: symbol, timeframe, status (default 'pending'),
            priority (default 100), parent_id, payload (dict / str / None),
            max_retries (default 2), run_dir, mt5_instance_id.
        """
        required = {"type", "strategy", "group_id"}
        missing = required - job.keys()
        if missing:
            raise DatabaseError(f"create_job: missing required fields {sorted(missing)}")

        job_type = job["type"]
        if job_type not in _ALLOWED_JOB_TYPES:
            raise DatabaseError(f"create_job: invalid type {job_type!r}")

        status = job.get("status", "pending")
        if status not in _ALLOWED_JOB_STATUSES:
            raise DatabaseError(f"create_job: invalid status {status!r}")

        params = (
            job_type,
            job["strategy"],
            job.get("symbol"),
            job.get("timeframe"),
            status,
            int(job.get("priority", 100)),
            job.get("parent_id"),
            job["group_id"],
            _to_json(job.get("payload")),
            int(job.get("retries", 0)),
            int(job.get("max_retries", 2)),
            job.get("run_dir"),
            job.get("mt5_instance_id"),
            job.get("error_message"),
            _now_iso(),
            job.get("started_at"),
            job.get("finished_at"),
            int(job.get("processed_by_orchestrator", 0)),
        )
        cur = execute(
            """
            INSERT INTO jobs (
                type, strategy, symbol, timeframe, status, priority, parent_id,
                group_id, payload, retries, max_retries, run_dir,
                mt5_instance_id, error_message, created_at, started_at,
                finished_at, processed_by_orchestrator
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            params,
        )
        return int(cur.lastrowid)

    @staticmethod
    def get_job(job_id: int) -> dict | None:
        row = fetch_one(f"SELECT {_JOB_COLUMNS} FROM jobs WHERE id = ?", (job_id,))
        return _row_to_dict(row, json_fields=("payload",))

    @staticmethod
    def fetch_next_pending_job(worker_id: str | None = None) -> dict | None:
        """Atomically claim the next pending job and mark it running.

        Selection order: priority ASC, id ASC (smaller priority value first).
        Returns the claimed job as a dict, or None if no pending job exists.

        The BEGIN IMMEDIATE acquires a RESERVED lock on the database file,
        which prevents any other writer (in this or another process) from
        beginning a transaction until we commit. Two workers calling this
        method concurrently are therefore serialized and exactly one of them
        gets the row.
        """
        now = _now_iso()
        with transaction(immediate=True) as conn:
            row = conn.execute(
                f"SELECT {_JOB_COLUMNS} FROM jobs "
                "WHERE status = 'pending' "
                "ORDER BY priority ASC, id ASC LIMIT 1"
            ).fetchone()
            if row is None:
                return None
            conn.execute(
                "UPDATE jobs SET status='running', started_at=?, "
                "mt5_instance_id=COALESCE(?, mt5_instance_id) WHERE id=?",
                (now, worker_id, row["id"]),
            )
            claimed = dict(row)
            claimed["status"] = "running"
            claimed["started_at"] = now
            if worker_id is not None:
                claimed["mt5_instance_id"] = worker_id
            claimed["payload"] = _from_json(claimed["payload"])
            return claimed

    @staticmethod
    def mark_running(job_id: int, mt5_instance_id: str | None = None) -> None:
        execute(
            "UPDATE jobs SET status='running', started_at=?, "
            "mt5_instance_id=COALESCE(?, mt5_instance_id) WHERE id=?",
            (_now_iso(), mt5_instance_id, job_id),
        )

    @staticmethod
    def mark_done(job_id: int) -> None:
        execute(
            "UPDATE jobs SET status='done', finished_at=?, error_message=NULL "
            "WHERE id=?",
            (_now_iso(), job_id),
        )

    @staticmethod
    def mark_failed(job_id: int, error_message: str, retry: bool = False) -> None:
        """Mark a job as failed.

        If retry=True AND retries < max_retries, the job goes back to
        'pending' with retries+1 instead of 'failed', so the scheduler can
        pick it up again. Otherwise it lands in 'failed' terminally.
        """
        if retry:
            with transaction() as conn:
                row = conn.execute(
                    "SELECT retries, max_retries FROM jobs WHERE id=?", (job_id,)
                ).fetchone()
                if row is None:
                    raise DatabaseError(f"mark_failed: job {job_id} not found")
                if row["retries"] < row["max_retries"]:
                    conn.execute(
                        "UPDATE jobs SET status='pending', retries=retries+1, "
                        "error_message=?, started_at=NULL, finished_at=NULL, "
                        "mt5_instance_id=NULL WHERE id=?",
                        (error_message, job_id),
                    )
                    return
                conn.execute(
                    "UPDATE jobs SET status='failed', finished_at=?, "
                    "error_message=? WHERE id=?",
                    (_now_iso(), error_message, job_id),
                )
                return

        execute(
            "UPDATE jobs SET status='failed', finished_at=?, error_message=? "
            "WHERE id=?",
            (_now_iso(), error_message, job_id),
        )

    @staticmethod
    def increment_retry(job_id: int) -> int:
        """Increment the retries counter and return the new value."""
        with transaction() as conn:
            conn.execute("UPDATE jobs SET retries = retries + 1 WHERE id = ?", (job_id,))
            row = conn.execute("SELECT retries FROM jobs WHERE id=?", (job_id,)).fetchone()
            if row is None:
                raise DatabaseError(f"increment_retry: job {job_id} not found")
            return int(row["retries"])

    @staticmethod
    def reset_stale_running_jobs(max_age_minutes: int) -> int:
        """Reset running jobs that started more than `max_age_minutes` ago.

        Used by the scheduler to recover from worker crashes (the worker
        died mid-job and the row is stuck in 'running' forever). Returns
        the number of rows reset.
        """
        cutoff = (
            datetime.now(timezone.utc) - timedelta(minutes=max_age_minutes)
        ).isoformat(timespec="seconds")
        cur = execute(
            "UPDATE jobs SET status='pending', started_at=NULL, "
            "mt5_instance_id=NULL "
            "WHERE status='running' AND started_at IS NOT NULL "
            "AND started_at < ?",
            (cutoff,),
        )
        return cur.rowcount

    @staticmethod
    def fetch_completed_unprocessed_jobs() -> list[dict]:
        """Return jobs marked `done` that the orchestrator has not yet seen."""
        rows = fetch_all(
            f"SELECT {_JOB_COLUMNS} FROM jobs "
            "WHERE status='done' AND processed_by_orchestrator=0 "
            "ORDER BY finished_at ASC, id ASC"
        )
        return _rows_to_dicts(rows, json_fields=("payload",))

    @staticmethod
    def mark_processed_by_orchestrator(job_id: int) -> None:
        execute(
            "UPDATE jobs SET processed_by_orchestrator=1 WHERE id=?", (job_id,)
        )

    @staticmethod
    def fetch_jobs_by_group(group_id: str) -> list[dict]:
        rows = fetch_all(
            f"SELECT {_JOB_COLUMNS} FROM jobs WHERE group_id=? "
            "ORDER BY id ASC",
            (group_id,),
        )
        return _rows_to_dicts(rows, json_fields=("payload",))

    @staticmethod
    def fetch_jobs_by_status(status: str) -> list[dict]:
        if status not in _ALLOWED_JOB_STATUSES:
            raise DatabaseError(f"fetch_jobs_by_status: invalid status {status!r}")
        rows = fetch_all(
            f"SELECT {_JOB_COLUMNS} FROM jobs WHERE status=? ORDER BY id ASC",
            (status,),
        )
        return _rows_to_dicts(rows, json_fields=("payload",))

    @staticmethod
    def count_jobs_by_status() -> dict[str, int]:
        rows = fetch_all("SELECT status, COUNT(*) AS n FROM jobs GROUP BY status")
        counts = {s: 0 for s in _ALLOWED_JOB_STATUSES}
        for r in rows:
            counts[r["status"]] = int(r["n"])
        return counts

    @staticmethod
    def cancel_job(job_id: int) -> None:
        """Mark a job as cancelled. Has no effect on already-terminal jobs."""
        execute(
            "UPDATE jobs SET status='cancelled', finished_at=? "
            "WHERE id=? AND status IN ('pending','running')",
            (_now_iso(), job_id),
        )


# --- Results ---------------------------------------------------------------


_RESULT_COLUMNS = (
    "id, job_id, group_id, strategy, symbol, timeframe, phase, "
    "net_profit, gross_profit, gross_loss, profit_factor, expected_payoff, "
    "drawdown_abs, drawdown_pct, trades, winrate, sharpe, recovery_factor, "
    "stability_score, final_score, passed_filters, raw_metrics, "
    "equity_curve_path, report_path, created_at"
)


class ResultRepository:
    """Per-run extracted metrics."""

    @staticmethod
    def insert_result(result: dict[str, Any]) -> int:
        required = {"job_id", "group_id", "strategy", "phase"}
        missing = required - result.keys()
        if missing:
            raise DatabaseError(f"insert_result: missing fields {sorted(missing)}")
        params = (
            int(result["job_id"]),
            result["group_id"],
            result["strategy"],
            result.get("symbol"),
            result.get("timeframe"),
            result["phase"],
            result.get("net_profit"),
            result.get("gross_profit"),
            result.get("gross_loss"),
            result.get("profit_factor"),
            result.get("expected_payoff"),
            result.get("drawdown_abs"),
            result.get("drawdown_pct"),
            result.get("trades"),
            result.get("winrate"),
            result.get("sharpe"),
            result.get("recovery_factor"),
            result.get("stability_score"),
            result.get("final_score"),
            int(result["passed_filters"])
                if result.get("passed_filters") is not None else None,
            _to_json(result.get("raw_metrics")),
            result.get("equity_curve_path"),
            result.get("report_path"),
            _now_iso(),
        )
        cur = execute(
            """
            INSERT INTO results (
                job_id, group_id, strategy, symbol, timeframe, phase,
                net_profit, gross_profit, gross_loss, profit_factor,
                expected_payoff, drawdown_abs, drawdown_pct, trades, winrate,
                sharpe, recovery_factor, stability_score, final_score,
                passed_filters, raw_metrics, equity_curve_path, report_path,
                created_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            params,
        )
        return int(cur.lastrowid)

    @staticmethod
    def get_by_job_id(job_id: int) -> dict | None:
        row = fetch_one(
            f"SELECT {_RESULT_COLUMNS} FROM results WHERE job_id=? "
            "ORDER BY id DESC LIMIT 1",
            (job_id,),
        )
        return _row_to_dict(row, json_fields=("raw_metrics",))

    @staticmethod
    def get_by_group(group_id: str) -> list[dict]:
        rows = fetch_all(
            f"SELECT {_RESULT_COLUMNS} FROM results WHERE group_id=? "
            "ORDER BY id ASC",
            (group_id,),
        )
        return _rows_to_dicts(rows, json_fields=("raw_metrics",))


# --- Optimization candidates -----------------------------------------------


_CANDIDATE_COLUMNS = (
    "id, source_job_id, group_id, strategy, symbol, timeframe, params, "
    "score, rank, selected_for_wfa, created_at"
)


class CandidateRepository:
    """Optimization candidates fed to scoring / WFA."""

    @staticmethod
    def insert_candidate(candidate: dict[str, Any]) -> int:
        required = {"source_job_id", "group_id", "strategy", "params"}
        missing = required - candidate.keys()
        if missing:
            raise DatabaseError(
                f"insert_candidate: missing fields {sorted(missing)}"
            )
        params = (
            int(candidate["source_job_id"]),
            candidate["group_id"],
            candidate["strategy"],
            candidate.get("symbol"),
            candidate.get("timeframe"),
            _to_json(candidate["params"]),
            candidate.get("score"),
            candidate.get("rank"),
            int(candidate.get("selected_for_wfa", 0)),
            _now_iso(),
        )
        cur = execute(
            """
            INSERT INTO optimization_candidates (
                source_job_id, group_id, strategy, symbol, timeframe, params,
                score, rank, selected_for_wfa, created_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?)
            """,
            params,
        )
        return int(cur.lastrowid)

    @staticmethod
    def get_by_group(group_id: str) -> list[dict]:
        rows = fetch_all(
            f"SELECT {_CANDIDATE_COLUMNS} FROM optimization_candidates "
            "WHERE group_id=? ORDER BY rank ASC, id ASC",
            (group_id,),
        )
        return _rows_to_dicts(rows, json_fields=("params",))

    @staticmethod
    def mark_selected_for_wfa(candidate_ids: list[int]) -> int:
        if not candidate_ids:
            return 0
        placeholders = ",".join("?" * len(candidate_ids))
        cur = execute(
            f"UPDATE optimization_candidates SET selected_for_wfa=1 "
            f"WHERE id IN ({placeholders})",
            tuple(candidate_ids),
        )
        return cur.rowcount


# --- WFA --------------------------------------------------------------------


_WFA_RESULT_COLUMNS = (
    "id, job_id, group_id, strategy, symbol, timeframe, cycle, "
    "train_start, train_end, test_start, test_end, params, "
    "oos_net_profit, oos_drawdown_pct, oos_profit_factor, oos_trades, "
    "is_net_profit, is_drawdown_pct, is_oos_ratio, passed_cycle, created_at"
)

_WFA_SUMMARY_COLUMNS = (
    "id, group_id, strategy, symbol, timeframe, total_cycles, "
    "profitable_cycles, win_cycle_ratio, total_oos_profit, "
    "average_oos_profit, worst_cycle_profit, max_oos_drawdown_pct, "
    "stability_score, overfit_penalty, final_wfa_score, passed_wfa, "
    "created_at"
)


class WFARepository:
    """WFA per-cycle results and per-strategy summaries."""

    @staticmethod
    def insert_wfa_result(record: dict[str, Any]) -> int:
        required = {"job_id", "group_id", "strategy", "cycle"}
        missing = required - record.keys()
        if missing:
            raise DatabaseError(
                f"insert_wfa_result: missing fields {sorted(missing)}"
            )
        params = (
            int(record["job_id"]),
            record["group_id"],
            record["strategy"],
            record.get("symbol"),
            record.get("timeframe"),
            int(record["cycle"]),
            record.get("train_start"),
            record.get("train_end"),
            record.get("test_start"),
            record.get("test_end"),
            _to_json(record.get("params")),
            record.get("oos_net_profit"),
            record.get("oos_drawdown_pct"),
            record.get("oos_profit_factor"),
            record.get("oos_trades"),
            record.get("is_net_profit"),
            record.get("is_drawdown_pct"),
            record.get("is_oos_ratio"),
            int(record["passed_cycle"])
                if record.get("passed_cycle") is not None else None,
            _now_iso(),
        )
        cur = execute(
            """
            INSERT INTO wfa_results (
                job_id, group_id, strategy, symbol, timeframe, cycle,
                train_start, train_end, test_start, test_end, params,
                oos_net_profit, oos_drawdown_pct, oos_profit_factor,
                oos_trades, is_net_profit, is_drawdown_pct, is_oos_ratio,
                passed_cycle, created_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            params,
        )
        return int(cur.lastrowid)

    @staticmethod
    def get_results_by_group(group_id: str) -> list[dict]:
        rows = fetch_all(
            f"SELECT {_WFA_RESULT_COLUMNS} FROM wfa_results "
            "WHERE group_id=? ORDER BY cycle ASC, id ASC",
            (group_id,),
        )
        return _rows_to_dicts(rows, json_fields=("params",))

    @staticmethod
    def insert_summary(summary: dict[str, Any]) -> int:
        required = {"group_id", "strategy"}
        missing = required - summary.keys()
        if missing:
            raise DatabaseError(
                f"insert_summary: missing fields {sorted(missing)}"
            )
        params = (
            summary["group_id"],
            summary["strategy"],
            summary.get("symbol"),
            summary.get("timeframe"),
            summary.get("total_cycles"),
            summary.get("profitable_cycles"),
            summary.get("win_cycle_ratio"),
            summary.get("total_oos_profit"),
            summary.get("average_oos_profit"),
            summary.get("worst_cycle_profit"),
            summary.get("max_oos_drawdown_pct"),
            summary.get("stability_score"),
            summary.get("overfit_penalty"),
            summary.get("final_wfa_score"),
            int(summary["passed_wfa"])
                if summary.get("passed_wfa") is not None else None,
            _now_iso(),
        )
        cur = execute(
            """
            INSERT INTO wfa_summary (
                group_id, strategy, symbol, timeframe, total_cycles,
                profitable_cycles, win_cycle_ratio, total_oos_profit,
                average_oos_profit, worst_cycle_profit, max_oos_drawdown_pct,
                stability_score, overfit_penalty, final_wfa_score, passed_wfa,
                created_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            params,
        )
        return int(cur.lastrowid)

    @staticmethod
    def get_summary_by_group(group_id: str) -> dict | None:
        row = fetch_one(
            f"SELECT {_WFA_SUMMARY_COLUMNS} FROM wfa_summary "
            "WHERE group_id=? ORDER BY id DESC LIMIT 1",
            (group_id,),
        )
        return _row_to_dict(row)


# --- System events ----------------------------------------------------------


class EventRepository:
    """Lightweight event log for the dashboard and post-mortems."""

    @staticmethod
    def log_event(
        level: str,
        source: str,
        message: str,
        context: Any = None,
    ) -> int:
        cur = execute(
            "INSERT INTO system_events (level, source, message, context, "
            "created_at) VALUES (?,?,?,?,?)",
            (level, source, message, _to_json(context), _now_iso()),
        )
        return int(cur.lastrowid)

    @staticmethod
    def list_recent(limit: int = 200) -> list[dict]:
        rows = fetch_all(
            "SELECT id, level, source, message, context, created_at "
            "FROM system_events ORDER BY id DESC LIMIT ?",
            (int(limit),),
        )
        return _rows_to_dicts(rows, json_fields=("context",))
