"""Pre-flight checks before launching MT5 and post-run report validation."""

from __future__ import annotations

from pathlib import Path

from mt5.ini_generator import normalize_ea_ex5_name
from utils.exceptions import MT5ExecutionError


def resolve_expert_ex5(instance: str | Path, ea_name: str) -> Path:
    """Return the path to the compiled expert under the MT5 instance.

    Raises `MT5ExecutionError` when the `.ex5` file is missing.
    """
    instance_path = Path(instance)
    filename = normalize_ea_ex5_name(ea_name)
    expert_path = instance_path / "MQL5" / "Experts" / filename
    if not expert_path.is_file():
        mq5_stem = filename[:-4] if filename.lower().endswith(".ex5") else filename
        raise MT5ExecutionError(
            f"Expert not found: {expert_path}. "
            f"Compile {mq5_stem}.mq5 in MetaEditor or copy {filename} into "
            f"{expert_path.parent}."
        )
    return expert_path


def require_optimization_report(
    report_path: str | Path,
    *,
    duration_seconds: float | None = None,
    log_path: str | Path | None = None,
) -> None:
    """Raise `MT5ExecutionError` when MT5 did not produce an optimization report."""
    path = Path(report_path)
    if path.is_file():
        return

    msg = (
        f"MT5 finished but no optimization report was produced at {path}. "
        "Common causes: Expert .ex5 missing under MQL5/Experts, compile errors, "
        "or tester aborted immediately."
    )
    if duration_seconds is not None and duration_seconds < 5:
        msg += f" MT5 exited suspiciously fast ({duration_seconds:.1f}s)."
    if log_path is not None:
        msg += f" See {log_path} and the terminal Journal."
    raise MT5ExecutionError(msg)
