"""Preview WFA windows and coverage for a test configuration."""

from __future__ import annotations

from datetime import date
from typing import Any, Mapping

from wfa.window_generator import generate_wfa_windows

from autobacktests.pipeline.wfa import check_wfa_window_fits, effective_wfa_config


def _parse_date(value: str) -> date:
    return date.fromisoformat(str(value)[:10])


def build_wfa_preview(config: Mapping[str, Any]) -> dict[str, Any]:
    """Return timeline metadata for dashboard / API preview."""
    start = str(config["start_date"])
    end = str(config["end_date"])
    wfa_cfg = effective_wfa_config(config)
    wfa_mode = str(wfa_cfg.get("wfa_mode") or "fixed_params")
    window_cfg = wfa_cfg.get("window") or {}
    train_days = int(window_cfg.get("in_sample_days") or window_cfg.get("train_days") or 180)
    test_days = int(window_cfg.get("out_of_sample_days") or window_cfg.get("test_days") or 60)
    step_days = int(window_cfg.get("step_days") or test_days)

    fits, fit_info = check_wfa_window_fits(start, end, wfa_cfg=wfa_cfg)
    sd = _parse_date(start)
    ed = _parse_date(end)
    total_days = (ed - sd).days

    windows: list[dict[str, Any]] = []
    error: str | None = None
    if fits:
        try:
            raw = generate_wfa_windows(
                start,
                end,
                train_days=train_days,
                test_days=test_days,
                step_days=step_days,
                min_cycles=int(wfa_cfg.get("min_cycles", 1)),
                max_cycles=(int(wfa_cfg["max_windows"]) if wfa_cfg.get("max_windows") else None),
            )
            windows = [
                {
                    **w,
                    "train_days": train_days,
                    "test_days": test_days,
                }
                for w in raw
            ]
        except Exception as exc:  # noqa: BLE001
            error = str(exc)
    else:
        error = (
            f"Date range too short: need at least {fit_info.get('required_days')} days, "
            f"got {fit_info.get('available_days')}."
        )

    oos_ranges: list[tuple[date, date]] = []
    for w in windows:
        oos_ranges.append((_parse_date(w["test_start"]), _parse_date(w["test_end"])))

    oos_covered_days = 0
    if oos_ranges:
        merged_start = min(r[0] for r in oos_ranges)
        merged_end = max(r[1] for r in oos_ranges)
        oos_covered_days = max(0, (merged_end - merged_start).days)

    return {
        "start_date": start,
        "end_date": end,
        "total_days": total_days,
        "wfa_mode": wfa_mode,
        "train_days": train_days,
        "test_days": test_days,
        "step_days": step_days,
        "fits": fits and not error,
        "fit_info": fit_info,
        "cycle_count": len(windows),
        "windows": windows,
        "oos_coverage_days": oos_covered_days,
        "oos_coverage_pct": round(oos_covered_days / total_days * 100, 1) if total_days > 0 else 0.0,
        "error": error,
        "notice_fr": _notice_fr(wfa_mode),
    }


def _notice_fr(wfa_mode: str) -> str:
    if wfa_mode == "fixed_params":
        return (
            "Mode WFA strict : les paramètres validés en tick réel sont testés tels quels "
            "sur chaque fenêtre OOS. La zone train sert uniquement au contexte ; "
            "seule la zone test/OOS compte pour juger la robustesse."
        )
    return (
        "Mode WFA reoptimize : chaque fenêtre train relance une optimisation génétique. "
        "Résultat plus exploratoire, moins strict contre l'overfitting."
    )
