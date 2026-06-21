"""Read/write helpers for the `ai_analyses` table.

Idempotent by design: the same group + same prompt + same model produces
the same SHA-256, and the analyzer checks for an existing row before
calling out to the LLM. Pass `force=True` in the analyzer to bypass.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any, Mapping

from db.database import execute, fetch_all, fetch_one


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# --- Hashing ---------------------------------------------------------------


def prompt_hash(system: str, user: str, *, model: str) -> str:
    """Stable hash of (model, system, user). 16 hex chars is plenty for cache lookup."""
    h = hashlib.sha256()
    h.update(model.encode("utf-8"))
    h.update(b"\x00")
    h.update(system.encode("utf-8"))
    h.update(b"\x00")
    h.update(user.encode("utf-8"))
    return h.hexdigest()[:16]


# --- Insert / fetch --------------------------------------------------------


def insert_analysis(row: Mapping[str, Any]) -> int:
    """Persist a finished analysis. Required keys: group_id, provider, model,
    prompt_hash, response_text. Others (tokens, cost, error_message) are
    optional and default to NULL."""
    required = {"group_id", "provider", "model", "prompt_hash", "response_text"}
    missing = required - set(row)
    if missing:
        raise ValueError(f"insert_analysis: missing fields {sorted(missing)}")
    cur = execute(
        """
        INSERT INTO ai_analyses (
            group_id, provider, model, prompt_hash, response_text,
            input_tokens, output_tokens, cost_usd, error_message, created_at
        ) VALUES (?,?,?,?,?,?,?,?,?,?)
        """,
        (
            row["group_id"],
            row["provider"],
            row["model"],
            row["prompt_hash"],
            row["response_text"],
            row.get("input_tokens"),
            row.get("output_tokens"),
            row.get("cost_usd"),
            row.get("error_message"),
            _now_iso(),
        ),
    )
    return int(cur.lastrowid)


def find_cached(group_id: str, prompt_hash_value: str) -> dict | None:
    """Most recent SUCCESSFUL row for this group+hash, or None."""
    row = fetch_one(
        """
        SELECT id, group_id, provider, model, prompt_hash, response_text,
               input_tokens, output_tokens, cost_usd, error_message, created_at
        FROM ai_analyses
        WHERE group_id=? AND prompt_hash=? AND error_message IS NULL
        ORDER BY id DESC LIMIT 1
        """,
        (group_id, prompt_hash_value),
    )
    return dict(row) if row else None


def latest_for_group(group_id: str) -> dict | None:
    """Most recent row (success OR failure) for a group — for the UI to show."""
    row = fetch_one(
        """
        SELECT id, group_id, provider, model, prompt_hash, response_text,
               input_tokens, output_tokens, cost_usd, error_message, created_at
        FROM ai_analyses
        WHERE group_id=?
        ORDER BY id DESC LIMIT 1
        """,
        (group_id,),
    )
    return dict(row) if row else None


def list_for_group(group_id: str, limit: int = 20) -> list[dict]:
    """History of analyses for a group, newest first."""
    rows = fetch_all(
        """
        SELECT id, provider, model, input_tokens, output_tokens, cost_usd,
               error_message, created_at
        FROM ai_analyses
        WHERE group_id=?
        ORDER BY id DESC LIMIT ?
        """,
        (group_id, int(limit)),
    )
    return [dict(r) for r in rows]
