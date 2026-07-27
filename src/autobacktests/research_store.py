"""Canonical research data bundle per test run (JSONL + manifest)."""

from __future__ import annotations

import io
import json
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from autobacktests import folder as ab_folder
from autobacktests.pipeline.selection import pick_best_overall, pick_best_robust
from autobacktests.run_report import (
    _verdict,
    gather_run_report_data,
)
from utils.config_loader import load_scoring_config
from utils.exceptions import ConfigError

BUNDLE_VERSION = 1
DATA_DIR_NAME = "data"
MANIFEST_FILENAME = "manifest.json"
_INDEX_DIR = "_index"
_INDEX_FILE = "runs.jsonl"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _read_json(path: Path) -> Any:
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def data_dir_for_run(folder: Path) -> Path:
    return Path(folder) / DATA_DIR_NAME


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, indent=2, default=str, ensure_ascii=False),
        encoding="utf-8",
    )


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, default=str, ensure_ascii=False) + "\n")


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    out: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        out.append(json.loads(line))
    return out


def _params_long(
    candidate_id: int | str,
    params: dict[str, Any],
    *,
    phase: str,
    optimized_names: set[str] | None = None,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    opt = optimized_names or set()
    for name, value in (params or {}).items():
        rows.append({
            "candidate_id": candidate_id,
            "phase": phase,
            "param_name": name,
            "value": value,
            "type": type(value).__name__,
            "optimized": name in opt,
        })
    return rows


def _ohlc_pass_rows(folder: Path, optimized_names: set[str]) -> list[dict[str, Any]]:
    passes = _read_json(folder / "ohlc" / "passes.json") or []
    if not isinstance(passes, list):
        return []
    rows: list[dict[str, Any]] = []
    for idx, p in enumerate(passes):
        rows.append({
            "pass_index": idx,
            "params": p.get("params") or {},
            "metrics": p.get("metrics") or {},
            "final_score": p.get("final_score"),
            "passed_filters": bool(p.get("passed_filters")),
            "filter_reasons": p.get("filter_reasons") or [],
        })
    return rows


def _tick_candidate_rows(folder: Path) -> list[dict[str, Any]]:
    tick_dir = folder / "tick"
    if not tick_dir.is_dir():
        return []
    direct_path = tick_dir / "direct_from_screening.json"
    if direct_path.is_file():
        rows = _read_json(direct_path) or []
        if isinstance(rows, list):
            return [
                {
                    "candidate_id": r.get("candidate_id"),
                    "source": "screening_optimization",
                    "folder": "tick/direct_from_screening.json",
                    "summary": r.get("tick_metrics") or {},
                    "report_path": None,
                    "passed_filters": r.get("passed_filters"),
                    "final_score": r.get("final_score_tick"),
                }
                for r in rows
                if isinstance(r, dict)
            ]
    rows: list[dict[str, Any]] = []
    for cand_dir in sorted(tick_dir.glob("candidate_*")):
        if not cand_dir.is_dir():
            continue
        cid = cand_dir.name.replace("candidate_", "")
        summary_path = cand_dir / "summary.json"
        summary = _read_json(summary_path) if summary_path.is_file() else {}
        report = cand_dir / "report.html"
        rows.append({
            "candidate_id": int(cid) if str(cid).isdigit() else cid,
            "source": "tick",
            "folder": str(cand_dir.relative_to(folder)),
            "summary": summary or {},
            "report_path": str(report) if report.is_file() else None,
            "passed_filters": (summary or {}).get("passed_filters"),
            "final_score": (summary or {}).get("final_score"),
        })
    return rows


def _wfa_cycle_rows(wfa_dicts: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    candidates: list[dict[str, Any]] = []
    cycles: list[dict[str, Any]] = []
    for cand in wfa_dicts:
        if not isinstance(cand, Mapping):
            continue
        cid = cand.get("candidate_id")
        summary = cand.get("summary") or {}
        candidates.append({
            "candidate_id": cid,
            "source": "wfa",
            "summary": summary,
            "passed_wfa": summary.get("passed_wfa"),
            "final_wfa_score": summary.get("final_wfa_score"),
            "total_oos_profit": summary.get("total_oos_profit"),
            "max_oos_drawdown_pct": summary.get("max_oos_drawdown_pct"),
            "win_cycle_ratio": summary.get("win_cycle_ratio"),
            "summary_reasons": cand.get("summary_reasons") or [],
        })
        for cycle in cand.get("cycles") or []:
            cycles.append({
                "candidate_id": cid,
                "cycle_index": cycle.get("cycle_index"),
                "is_start": cycle.get("is_start"),
                "is_end": cycle.get("is_end"),
                "oos_start": cycle.get("oos_start"),
                "oos_end": cycle.get("oos_end"),
                "is_profit": cycle.get("is_profit"),
                "oos_profit": cycle.get("oos_profit"),
                "oos_drawdown_pct": cycle.get("oos_drawdown_pct"),
                "oos_trades": cycle.get("oos_trades"),
                "passed": cycle.get("passed"),
            })
    return candidates, cycles


def _candidate_rows(
    folder: Path,
    rankings: list[dict[str, Any]],
    tick_rows: list[dict[str, Any]],
    wfa_cands: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    by_id: dict[Any, dict[str, Any]] = {}
    for r in rankings:
        cid = r.get("candidate_id")
        by_id[cid] = {
            "candidate_id": cid,
            "ohlc_score": r.get("composite_score"),
            "status": r.get("status"),
            "sources": ["ohlc"],
        }
    for t in tick_rows:
        cid = t["candidate_id"]
        row = by_id.setdefault(cid, {"candidate_id": cid, "sources": []})
        row.setdefault("sources", []).append("tick")
        row["tick_score"] = t.get("final_score")
        row["tick_passed"] = t.get("passed_filters")
    for w in wfa_cands:
        cid = w["candidate_id"]
        row = by_id.setdefault(cid, {"candidate_id": cid, "sources": []})
        row.setdefault("sources", []).append("wfa")
        row["wfa_score"] = w.get("final_wfa_score")
        row["passed_wfa"] = w.get("passed_wfa")
    return list(by_id.values())


def _build_diagnostics(folder: Path, report_data: dict[str, Any]) -> dict[str, Any]:
    status = report_data.get("status") or {}
    sel = report_data.get("selection_summary") or {}
    issues: list[dict[str, Any]] = []
    if status.get("error"):
        issues.append({
            "code": "run_error",
            "level": "error",
            "message": str(status["error"]),
        })
    phase = str(status.get("phase") or "")
    if phase and phase not in ("done", "cancelled"):
        issues.append({
            "code": "incomplete_run",
            "level": "warning",
            "message": f"Run phase: {phase}",
        })
    if not (folder / "wfa_results.json").is_file():
        issues.append({
            "code": "missing_wfa",
            "level": "warning",
            "message": "wfa_results.json absent",
        })
    if sel.get("failed_filters", 0):
        issues.append({
            "code": "ohlc_filter_rejections",
            "level": "info",
            "message": f"{sel.get('failed_filters')} passes OHLC rejetés par filtres",
            "detail": sel.get("top_rejection_reasons"),
        })
    return {
        "generated_at": _now_iso(),
        "issues": issues,
        "artifact_checks": {
            "ohlc_passes": (folder / "ohlc" / "passes.json").is_file(),
            "selection_summary": (folder / "ohlc" / "selection_summary.json").is_file(),
            "wfa_results": (folder / "wfa_results.json").is_file(),
            "candidate_rankings": (folder / "candidate_rankings.json").is_file(),
            "tick_dir": (folder / "tick").is_dir(),
        },
    }


def _optimized_param_names(cfg: dict[str, Any]) -> set[str]:
    names: set[str] = set()
    for p in cfg.get("param_overrides") or []:
        if isinstance(p, dict) and p.get("optimize"):
            names.add(str(p.get("name")))
    return names


def build_research_bundle(folder: Path) -> Path:
    """Materialise test_runs/<run_id>/data/* from raw run artefacts."""
    folder = Path(folder).resolve()
    data_dir = data_dir_for_run(folder)
    data_dir.mkdir(parents=True, exist_ok=True)

    report_data = gather_run_report_data(folder)
    cfg = report_data["config"]
    run_id = cfg.get("run_id", folder.name)
    status = report_data.get("status") or {}
    sel = report_data.get("selection_summary") or {}
    wfa_dicts = report_data.get("wfa_results") or []

    try:
        scoring_cfg = load_scoring_config()
    except ConfigError:
        scoring_cfg = {}

    best = pick_best_overall(wfa_dicts, scoring_cfg) if wfa_dicts else None
    best_robust = pick_best_robust(wfa_dicts, scoring_cfg) if wfa_dicts else None
    verdict_source = best_robust or best
    verdict = _verdict(verdict_source)

    rankings = _read_json(folder / "candidate_rankings.json") or []
    if not isinstance(rankings, list):
        rankings = []

    opt_names = _optimized_param_names(cfg)
    ohlc_rows = _ohlc_pass_rows(folder, opt_names)
    tick_rows = _tick_candidate_rows(folder)
    wfa_cands, wfa_cycles = _wfa_cycle_rows(wfa_dicts)
    candidate_rows = _candidate_rows(folder, rankings, tick_rows, wfa_cands)

    params_rows: list[dict[str, Any]] = []
    for r in rankings:
        cid = r.get("candidate_id")
        params = r.get("params") or {}
        params_rows.extend(_params_long(cid, params, phase="ohlc", optimized_names=opt_names))
    for w in wfa_dicts:
        if not isinstance(w, Mapping):
            continue
        cid = w.get("candidate_id")
        params = w.get("params") or {}
        params_rows.extend(_params_long(cid, params, phase="wfa", optimized_names=opt_names))

    diagnostics = _build_diagnostics(folder, report_data)
    provenance = _read_json(folder / "provenance.json") or {}

    run_summary = {
        "run_id": run_id,
        "ea": cfg.get("ea"),
        "symbol": cfg.get("symbol"),
        "timeframe": cfg.get("timeframe"),
        "start_date": cfg.get("start_date"),
        "end_date": cfg.get("end_date"),
        "phase": status.get("phase"),
        "verdict": verdict,
        "best_candidate_id": (best or {}).get("candidate_id"),
        "best_robust_candidate_id": (best_robust or {}).get("candidate_id"),
        "counts": {
            "ohlc_passes": len(ohlc_rows),
            "tick_candidates": len(tick_rows),
            "wfa_candidates": len(wfa_cands),
            "wfa_cycles": len(wfa_cycles),
            "candidates": len(candidate_rows),
        },
        "selection_summary": sel,
        "pipeline_mode": sel.get("pipeline_mode"),
        "screening_model": sel.get("screening_model"),
        "tick_validation_skipped": sel.get("tick_validation_skipped"),
        "wfa_source": sel.get("wfa_source"),
        "generated_at": _now_iso(),
    }

    files_written = {
        "run_summary.json": run_summary,
        "diagnostics.json": diagnostics,
    }
    _write_json(data_dir / "run_summary.json", run_summary)
    _write_json(data_dir / "diagnostics.json", diagnostics)
    _write_json(data_dir / "provenance.json", provenance)
    _write_jsonl(data_dir / "ohlc_passes.jsonl", ohlc_rows)
    _write_jsonl(data_dir / "tick_candidates.jsonl", tick_rows)
    _write_jsonl(data_dir / "wfa_cycles.jsonl", wfa_cycles)
    _write_jsonl(data_dir / "candidates.jsonl", candidate_rows)
    _write_jsonl(data_dir / "params.jsonl", params_rows)
    files_written["ohlc_passes.jsonl"] = len(ohlc_rows)
    files_written["tick_candidates.jsonl"] = len(tick_rows)
    files_written["wfa_cycles.jsonl"] = len(wfa_cycles)
    files_written["candidates.jsonl"] = len(candidate_rows)
    files_written["params.jsonl"] = len(params_rows)
    files_written["provenance.json"] = provenance

    manifest = {
        "version": BUNDLE_VERSION,
        "run_id": run_id,
        "generated_at": _now_iso(),
        "files": {
            "run_summary.json": {"format": "json", "records": 1},
            "diagnostics.json": {"format": "json", "records": 1},
            "provenance.json": {"format": "json", "records": 1},
            "ohlc_passes.jsonl": {"format": "jsonl", "records": len(ohlc_rows)},
            "tick_candidates.jsonl": {"format": "jsonl", "records": len(tick_rows)},
            "wfa_cycles.jsonl": {"format": "jsonl", "records": len(wfa_cycles)},
            "candidates.jsonl": {"format": "jsonl", "records": len(candidate_rows)},
            "params.jsonl": {"format": "jsonl", "records": len(params_rows)},
        },
    }
    manifest_path = data_dir / MANIFEST_FILENAME
    _write_json(manifest_path, manifest)
    _append_global_index(run_summary)
    return manifest_path


def _append_global_index(run_summary: dict[str, Any]) -> None:
    index_dir = ab_folder.TESTS_ROOT / _INDEX_DIR
    index_dir.mkdir(parents=True, exist_ok=True)
    index_path = index_dir / _INDEX_FILE
    row = {
        "run_id": run_summary.get("run_id"),
        "ea": run_summary.get("ea"),
        "symbol": run_summary.get("symbol"),
        "timeframe": run_summary.get("timeframe"),
        "start_date": run_summary.get("start_date"),
        "end_date": run_summary.get("end_date"),
        "verdict": run_summary.get("verdict"),
        "phase": run_summary.get("phase"),
        "best_robust_candidate_id": run_summary.get("best_robust_candidate_id"),
        "counts": run_summary.get("counts"),
        "indexed_at": _now_iso(),
    }
    with index_path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, default=str, ensure_ascii=False) + "\n")


def load_manifest(folder: Path) -> dict[str, Any] | None:
    path = data_dir_for_run(folder) / MANIFEST_FILENAME
    return _read_json(path)


def ensure_research_bundle(folder: Path) -> Path | None:
    manifest = load_manifest(folder)
    if manifest is not None:
        return data_dir_for_run(folder) / MANIFEST_FILENAME
    try:
        return build_research_bundle(folder)
    except (OSError, json.JSONDecodeError, TypeError, KeyError):
        return None


def load_run_summary(folder: Path) -> dict[str, Any] | None:
    return _read_json(data_dir_for_run(folder) / "run_summary.json")


def load_diagnostics(folder: Path) -> dict[str, Any] | None:
    return _read_json(data_dir_for_run(folder) / "diagnostics.json")


def load_candidates(folder: Path) -> list[dict[str, Any]]:
    return read_jsonl(data_dir_for_run(folder) / "candidates.jsonl")


def load_params(
    folder: Path,
    *,
    candidate_id: int | str | None = None,
) -> list[dict[str, Any]]:
    rows = read_jsonl(data_dir_for_run(folder) / "params.jsonl")
    if candidate_id is None:
        return rows
    return [r for r in rows if str(r.get("candidate_id")) == str(candidate_id)]


def load_wfa_cycles(folder: Path) -> list[dict[str, Any]]:
    return read_jsonl(data_dir_for_run(folder) / "wfa_cycles.jsonl")


def load_ohlc_passes_bundle(folder: Path) -> list[dict[str, Any]]:
    return read_jsonl(data_dir_for_run(folder) / "ohlc_passes.jsonl")


def build_export_zip(folder: Path) -> bytes:
    data_dir = data_dir_for_run(folder)
    if not data_dir.is_dir():
        build_research_bundle(folder)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(data_dir.rglob("*")):
            if path.is_file():
                zf.write(path, arcname=f"data/{path.relative_to(data_dir).as_posix()}")
    return buf.getvalue()


def list_global_runs_index(limit: int = 500) -> list[dict[str, Any]]:
    index_path = ab_folder.TESTS_ROOT / _INDEX_DIR / _INDEX_FILE
    if not index_path.is_file():
        return []
    rows = read_jsonl(index_path)
    return rows[-limit:]
