"""FastAPI application entry point."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from autobacktests.scheduler import scheduler_controller
from autobacktests_api.realtime import router as realtime_router
from autobacktests_api.routes import data, pairs_universe, runner, strategies, tests, user_prefs
from utils.config_loader import REPO_ROOT


@asynccontextmanager
async def lifespan(app: FastAPI):
    await scheduler_controller.start()
    yield
    await scheduler_controller.stop()


app = FastAPI(title="MT5 Autobacktests", version="2.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:8804",
        "http://127.0.0.1:8804",
    ],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.get("/api/health")
def health() -> dict[str, str | int]:
    params_py = Path(__file__).resolve().parents[1] / "autobacktests" / "params.py"
    return {
        "status": "ok",
        "repo_root": str(REPO_ROOT),
        "params_mtime": int(params_py.stat().st_mtime) if params_py.is_file() else 0,
        "save_verification": True,
    }


app.include_router(strategies.router, prefix="/api")
app.include_router(data.router, prefix="/api")
app.include_router(tests.router, prefix="/api")
app.include_router(user_prefs.router, prefix="/api")
app.include_router(pairs_universe.router, prefix="/api")
app.include_router(runner.router, prefix="/api")
app.include_router(realtime_router, prefix="/api")

_frontend_dist = REPO_ROOT / "frontend" / "dist"
if _frontend_dist.is_dir():
    app.mount("/", StaticFiles(directory=str(_frontend_dist), html=True), name="frontend")
