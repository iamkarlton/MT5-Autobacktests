"""Per-test folder layout under test_runs/<run_id>/."""

from __future__ import annotations

import json
import re
import secrets
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from utils.config_loader import REPO_ROOT

TESTS_ROOT = REPO_ROOT / "test_runs"
_MAX_BATCH_TARGETS = 50
_SLUG_RE = re.compile(r"[^a-zA-Z0-9_]+")
_RUN_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,200}$")

_REQUIRED_KEYS = {
    "ea", "symbol", "timeframe", "start_date", "end_date",
    "top_pct", "max_tick_candidates", "max_wfa_candidates",
}


def _slug(value: str | None) -> str:
    if not value:
        return "any"
    s = _SLUG_RE.sub("_", str(value).lower()).strip("_")
    return s or "any"


def _ea_short(ea_id: str) -> str:
    s = _slug(ea_id)
    s = re.sub(r"^\d+_", "", s)
    s = re.sub(r"^ea_", "", s)
    return s[:24] or "ea"


def _now_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")


def build_run_id(
    ea: str,
    symbol: str,
    timeframe: str,
    *,
    stamp: str | None = None,
) -> str:
    return f"{stamp or _now_stamp()}_{_ea_short(ea)}_{_slug(symbol)}_{_slug(timeframe)}"


def validate_run_id(run_id: str) -> str:
    """Reject path traversal and malformed run identifiers."""
    if not run_id or not isinstance(run_id, str):
        raise ValueError("run_id is required")
    rid = run_id.strip()
    if not rid or not _RUN_ID_RE.match(rid):
        raise ValueError(f"invalid run_id: {run_id!r}")
    if ".." in rid or "/" in rid or "\\" in rid:
        raise ValueError(f"invalid run_id: {run_id!r}")
    return rid


def resolve_test_folder(run_id: str) -> Path:
    """Map run_id to folder under TESTS_ROOT; raises ValueError if unsafe."""
    rid = validate_run_id(run_id)
    folder = (TESTS_ROOT / rid).resolve()
    root = TESTS_ROOT.resolve()
    try:
        folder.relative_to(root)
    except ValueError as e:
        raise ValueError(f"invalid run_id: {run_id!r}") from e
    return folder


def _next_unique(base: Path) -> Path:
    if not base.exists():
        return base
    i = 2
    while True:
        cand = base.with_name(f"{base.name}_{i}")
        if not cand.exists():
            return cand
        i += 1


def new_test_folder(config: Mapping[str, Any]) -> Path:
    missing = _REQUIRED_KEYS - set(config)
    if missing:
        raise ValueError(f"new_test_folder: missing config keys {sorted(missing)}")
    overrides = config.get("param_overrides")
    if overrides is not None and not isinstance(overrides, list):
        raise ValueError("param_overrides must be a list of dicts when provided")

    TESTS_ROOT.mkdir(parents=True, exist_ok=True)
    run_id = build_run_id(config["ea"], config["symbol"], config["timeframe"])
    folder = _next_unique(resolve_test_folder(run_id))
    folder.mkdir(parents=True)
    for sub in ("baseline", "ohlc", "tick", "wfa"):
        (folder / sub).mkdir()

    full_config = dict(config)
    full_config.setdefault("top_pct", 1)
    full_config.setdefault("wfa_pct", 30)
    full_config.setdefault("max_tick_candidates", 10)
    full_config.setdefault("max_wfa_candidates", 10)
    full_config.setdefault("min_tick_survivors", 1)
    full_config.setdefault("baseline_min_trades", 1)
    full_config.setdefault("fallback_if_empty", False)
    full_config["run_id"] = folder.name
    full_config["created_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")

    (folder / "config.json").write_text(
        json.dumps(full_config, indent=2, default=str, ensure_ascii=False),
        encoding="utf-8",
    )
    from autobacktests.queue import enqueue_test

    enqueue_test(folder)
    return folder


def build_batch_id(ea: str) -> str:
    return f"batch_{_now_stamp()}_{_ea_short(ea)}_{secrets.token_hex(2)}"


def _dedupe_targets(targets: list[Mapping[str, Any]]) -> list[dict[str, str]]:
    seen: set[tuple[str, str]] = set()
    out: list[dict[str, str]] = []
    for t in targets:
        symbol = str(t.get("symbol") or "").strip()
        timeframe = str(t.get("timeframe") or "").strip()
        if not symbol or not timeframe:
            continue
        key = (symbol.upper(), timeframe.upper())
        if key in seen:
            continue
        seen.add(key)
        out.append({"symbol": symbol, "timeframe": timeframe})
    return out


def _batches_dir() -> Path:
    return TESTS_ROOT / "_batches"


def _batch_manifest_path(batch_id: str) -> Path:
    return _batches_dir() / f"{batch_id}.json"


def save_batch_manifest(manifest: Mapping[str, Any]) -> Path:
    _batches_dir().mkdir(parents=True, exist_ok=True)
    batch_id = str(manifest["batch_id"])
    path = _batch_manifest_path(batch_id)
    path.write_text(
        json.dumps(dict(manifest), indent=2, default=str, ensure_ascii=False),
        encoding="utf-8",
    )
    return path


def load_batch_manifest(batch_id: str) -> dict[str, Any] | None:
    path = _batch_manifest_path(batch_id)
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def create_batch_folders(
    shared_cfg: Mapping[str, Any],
    targets: list[Mapping[str, Any]],
    *,
    batch_label: str | None = None,
) -> tuple[str, list[Path]]:
    """Create N queued run folders sharing batch metadata and base parameters."""
    unique_targets = _dedupe_targets(targets)
    if not unique_targets:
        raise ValueError("create_batch_folders: no valid targets")
    if len(unique_targets) > _MAX_BATCH_TARGETS:
        raise ValueError(
            f"create_batch_folders: at most {_MAX_BATCH_TARGETS} targets, got {len(unique_targets)}"
        )

    batch_id = build_batch_id(str(shared_cfg["ea"]))
    label = (batch_label or "").strip()[:80] or None
    batch_total = len(unique_targets)
    created_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    folders: list[Path] = []
    run_ids: list[str] = []

    for index, target in enumerate(unique_targets):
        cfg = dict(shared_cfg)
        cfg["symbol"] = target["symbol"]
        cfg["timeframe"] = target["timeframe"]
        cfg["batch_id"] = batch_id
        cfg["batch_index"] = index
        cfg["batch_total"] = batch_total
        if label:
            cfg["batch_label"] = label
        folder = new_test_folder(cfg)
        folders.append(folder)
        run_ids.append(folder.name)

    save_batch_manifest({
        "batch_id": batch_id,
        "batch_label": label,
        "created_at": created_at,
        "ea": shared_cfg.get("ea"),
        "run_ids": run_ids,
        "targets": unique_targets,
        "batch_total": batch_total,
    })
    return batch_id, folders


def list_batch_manifests() -> list[dict[str, Any]]:
    batches = _batches_dir()
    if not batches.is_dir():
        return []
    out: list[dict[str, Any]] = []
    for path in batches.glob("batch_*.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(data, dict):
            out.append(data)
    out.sort(key=lambda d: str(d.get("created_at") or ""), reverse=True)
    return out


def batch_progress(batch_id: str) -> dict[str, Any]:
    """Aggregate phase counts for all runs in a batch."""
    from autobacktests.status import read_status

    manifest = load_batch_manifest(batch_id)
    run_ids = list((manifest or {}).get("run_ids") or [])
    if not run_ids:
        run_ids = [
            item["run_id"]
            for item in list_tests()
            if (item.get("config") or {}).get("batch_id") == batch_id
        ]

    terminal = frozenset({"done", "cancelled", "failed"})
    rows: list[dict[str, Any]] = []
    done_count = 0
    active_run: str | None = None
    next_queued: str | None = None

    for rid in run_ids:
        folder = resolve_test_folder(rid)
        cfg = read_config(folder)
        st = read_status(folder) or {}
        phase = str(st.get("phase") or "")
        row = {
            "run_id": rid,
            "symbol": cfg.get("symbol"),
            "timeframe": cfg.get("timeframe"),
            "batch_index": cfg.get("batch_index"),
            "phase": phase,
            "progress_pct": st.get("progress_pct"),
        }
        rows.append(row)
        if phase in terminal:
            done_count += 1
        elif phase != "queued" and active_run is None:
            active_run = rid

    rows.sort(key=lambda r: int(r.get("batch_index") or 0))
    queued_rows = [r for r in rows if r.get("phase") == "queued"]
    if queued_rows:
        next_queued = min(queued_rows, key=lambda r: int(r.get("batch_index") or 0))["run_id"]
    total = len(run_ids) or int((manifest or {}).get("batch_total") or 0)
    return {
        "batch_id": batch_id,
        "batch_label": (manifest or {}).get("batch_label"),
        "total": total,
        "done_count": done_count,
        "active_run": active_run,
        "next_queued": next_queued,
        "runs": rows,
    }


def read_config(folder: Path) -> dict[str, Any]:
    p = Path(folder) / "config.json"
    return json.loads(p.read_text(encoding="utf-8"))


def list_tests() -> list[dict[str, Any]]:
    if not TESTS_ROOT.is_dir():
        return []
    out: list[dict[str, Any]] = []
    for entry in TESTS_ROOT.iterdir():
        if not entry.is_dir() or entry.name.startswith("."):
            continue
        cfg_path = entry / "config.json"
        if not cfg_path.is_file():
            continue
        try:
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        out.append({
            "run_id": entry.name,
            "folder": entry,
            "created_at": cfg.get("created_at"),
            "config": cfg,
        })
    out.sort(key=lambda d: d["folder"].stat().st_mtime, reverse=True)
    return out
