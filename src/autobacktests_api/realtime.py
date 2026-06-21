"""Server-Sent Events for run progress."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import StreamingResponse

from autobacktests.folder import resolve_test_folder
from autobacktests.status import read_status, tail_log

router = APIRouter(tags=["realtime"])

_TERMINAL = frozenset({"done", "failed", "cancelled"})


async def _event_stream(run_id: str):
    try:
        folder = resolve_test_folder(run_id)
    except ValueError as e:
        yield f"event: error\ndata: {json.dumps({'error': str(e)})}\n\n"
        return
    if not folder.is_dir():
        yield f"event: error\ndata: {json.dumps({'error': 'run not found'})}\n\n"
        return

    last_status = ""
    last_log_len = 0
    while True:
        st = read_status(folder) or {}
        phase = st.get("phase")
        payload = {
            "status": st,
            "log_tail": tail_log(folder, lines=80),
        }
        blob = json.dumps(payload, default=str)
        if blob != last_status:
            last_status = blob
            yield f"event: update\ndata: {blob}\n\n"

        if phase in _TERMINAL:
            yield f"event: terminal\ndata: {json.dumps({'phase': phase})}\n\n"
            break

        await asyncio.sleep(1.5)


@router.get("/tests/{run_id}/stream")
async def stream_test(run_id: str) -> StreamingResponse:
    return StreamingResponse(
        _event_stream(run_id),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
