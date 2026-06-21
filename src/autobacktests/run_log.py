"""Structured log lines appended to test_runs/<id>/log.txt."""

from __future__ import annotations

import json
from typing import Any

from autobacktests.status import append_log


def log_event(folder, event: str, **fields: Any) -> None:
    payload = {"event": event, **fields}
    append_log(folder, json.dumps(payload, default=str, ensure_ascii=False))
