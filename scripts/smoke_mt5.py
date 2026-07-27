"""Run a short, non-optimization MT5 smoke test on a portable instance."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_ROOT = REPO_ROOT / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

from autobacktests.status import acquire_lock, release_lock  # noqa: E402
from mt5 import ini_generator, launcher, preflight  # noqa: E402
from parsing import html_parser  # noqa: E402
from utils.config_loader import load_mt5_instances_config  # noqa: E402
from utils.exceptions import MT5ResearchError  # noqa: E402


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--instance-id", default="mt5_01")
    parser.add_argument("--expert", default="BasicHarmonicPatternEA.ex5")
    parser.add_argument("--symbol", default="USDJPY")
    parser.add_argument("--timeframe", default="H1")
    parser.add_argument("--from-date", default="2026-05-20")
    parser.add_argument("--to-date", default="2026-05-22")
    parser.add_argument(
        "--model",
        choices=("every_tick", "1_min_ohlc", "open_prices", "every_tick_real"),
        default="every_tick_real",
    )
    parser.add_argument("--timeout", type=int, default=180)
    parser.add_argument("--set-file", type=Path)
    parser.add_argument("--inputs-ini", type=Path)
    return parser.parse_args()


def _instance_path(instance_id: str) -> Path:
    cfg = load_mt5_instances_config()
    matches = [
        inst
        for inst in cfg.get("instances") or []
        if isinstance(inst, dict)
        and inst.get("enabled")
        and inst.get("id") == instance_id
    ]
    if not matches:
        raise MT5ResearchError(
            f"MT5 instance {instance_id!r} is not declared and enabled"
        )
    raw_path = Path(str(matches[0].get("path") or ""))
    path = raw_path if raw_path.is_absolute() else REPO_ROOT / raw_path
    if not path.is_dir():
        raise MT5ResearchError(f"MT5 instance path does not exist: {path}")
    return path.resolve()


def _read_text(path: Path) -> str:
    for encoding in ("utf-16", "utf-8-sig", "utf-8"):
        try:
            return path.read_text(encoding=encoding)
        except UnicodeError:
            continue
    raise MT5ResearchError(f"could not decode tester inputs: {path}")


def _tester_inputs(path: Path) -> list[str]:
    text = _read_text(path)
    marker = "[TesterInputs]"
    if marker not in text:
        raise MT5ResearchError(f"{path} has no {marker} section")
    return [
        line
        for line in text.split(marker, 1)[1].splitlines()
        if line.strip()
    ]


def _latest_matching_ini(profile_dir: Path, expert_stem: str) -> Path:
    candidates = [
        path
        for path in profile_dir.glob(f"{expert_stem}*.ini")
        if "[TesterInputs]" in _read_text(path)
    ]
    if not candidates:
        raise MT5ResearchError(
            f"no tester-input template found for {expert_stem!r} in {profile_dir}"
        )
    return max(candidates, key=lambda path: path.stat().st_mtime)


def _json_safe_metrics(report_path: Path) -> dict[str, Any]:
    try:
        return html_parser.parse_mt5_html_report(report_path)
    except Exception as exc:  # noqa: BLE001
        return {"parse_error": str(exc)}


def main() -> int:
    args = _parse_args()
    instance = _instance_path(args.instance_id)
    preflight.resolve_expert_ex5(instance, args.expert)
    if launcher.is_mt5_process_running(instance):
        raise MT5ResearchError(
            f"portable instance {args.instance_id!r} already has a running terminal"
        )

    profile_dir = instance / "MQL5" / "Profiles" / "Tester"
    expert_stem = Path(args.expert).stem
    set_path = (
        args.set_file.resolve()
        if args.set_file
        else profile_dir / f"{expert_stem}.set"
    )
    if not set_path.is_file():
        raise MT5ResearchError(f"tester parameter file not found: {set_path}")
    inputs_ini = (
        args.inputs_ini.resolve()
        if args.inputs_ini
        else _latest_matching_ini(profile_dir, expert_stem)
    )

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    run_dir = REPO_ROOT / "test_runs" / f"smoke_{args.instance_id}_{stamp}"
    run_dir.mkdir(parents=True, exist_ok=False)
    ini_path = run_dir / "smoke.ini"
    report_path = run_dir / "report.html"
    log_path = run_dir / "launcher.log"

    job = {
        "id": 0,
        "type": "smoke",
        "strategy": expert_stem,
        "symbol": args.symbol,
        "timeframe": args.timeframe,
        "payload": {
            "start_date": args.from_date,
            "end_date": args.to_date,
            "optimization": False,
            "test_model": args.model,
        },
    }
    ini_generator.generate_ini(
        job,
        ini_path,
        set_path,
        report_path,
        mt5_config={
            "ea_name": args.expert,
            "default_test_model": args.model,
            "deposit": 10_000,
            "currency": "USD",
            "leverage": 100,
        },
        tester_inputs=_tester_inputs(inputs_ini),
    )

    acquire_lock(args.instance_id)
    try:
        result = launcher.run_mt5_batch(
            instance,
            ini_path,
            args.timeout,
            log_path=log_path,
        )
    finally:
        release_lock(args.instance_id)

    if result.success:
        preflight.require_optimization_report(
            report_path,
            duration_seconds=result.duration_seconds,
            log_path=log_path,
        )

    summary = {
        "instance_id": args.instance_id,
        "instance_path": str(instance),
        "expert": args.expert,
        "symbol": args.symbol,
        "timeframe": args.timeframe,
        "model": args.model,
        "from_date": args.from_date,
        "to_date": args.to_date,
        "inputs_ini": str(inputs_ini),
        "set_file": str(set_path),
        "run_dir": str(run_dir),
        "report_path": str(report_path),
        "report_exists": report_path.is_file(),
        "report_size": report_path.stat().st_size if report_path.is_file() else 0,
        "report_sha256": (
            hashlib.sha256(report_path.read_bytes()).hexdigest()
            if report_path.is_file()
            else None
        ),
        "metrics": _json_safe_metrics(report_path) if report_path.is_file() else {},
        "launcher": {
            "success": result.success,
            "return_code": result.return_code,
            "timed_out": result.timed_out,
            "duration_seconds": result.duration_seconds,
            "error_message": result.error_message,
        },
    }
    summary_path = run_dir / "smoke_result.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, ensure_ascii=False, default=str),
        encoding="utf-8",
    )
    print(json.dumps(summary, indent=2, ensure_ascii=False, default=str))
    return 0 if result.success and report_path.is_file() else 1


if __name__ == "__main__":
    raise SystemExit(main())
