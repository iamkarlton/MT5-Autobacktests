"""Typed artefacts passed between pipeline phases."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class BaselineResult:
    metrics: dict[str, Any]
    report_path: Path
    mt5_log: Path
    model: str
    params: dict[str, Any]
    evidence: dict[str, Any]


@dataclass
class ScoredPass:
    params: dict[str, Any]
    metrics: dict[str, Any]
    final_score: float | None
    passed_filters: int
    filter_reasons: list[str] = field(default_factory=list)
    rank_ohlc: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "params": self.params,
            "metrics": self.metrics,
            "final_score": self.final_score,
            "passed_filters": self.passed_filters,
            "filter_reasons": self.filter_reasons,
            "rank_ohlc": self.rank_ohlc,
        }


@dataclass
class OhlcResult:
    passes: list[ScoredPass]
    report_path: Path
    mt5_log: Path


@dataclass
class TickResult:
    candidate_id: int
    params: dict[str, Any]
    metrics: dict[str, Any]
    final_score_ohlc: float | None
    final_score_tick: float | None
    passed_filters: int
    error: str | None = None
    rank_ohlc: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "candidate_id": self.candidate_id,
            "rank_ohlc": self.rank_ohlc,
            "params": self.params,
            "final_score_ohlc": self.final_score_ohlc,
            "final_score_tick": self.final_score_tick,
            "tick_metrics": self.metrics,
            "passed_filters": self.passed_filters,
            "error": self.error or "",
        }


@dataclass
class WfaCycleResult:
    cycle: int
    train_start: str
    train_end: str
    test_start: str
    test_end: str
    is_metrics: dict[str, Any]
    oos_metrics: dict[str, Any]
    selected_params: dict[str, Any]
    passed: bool
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        oos = self.oos_metrics
        is_m = self.is_metrics
        is_np = is_m.get("net_profit")
        oos_np = oos.get("net_profit")
        is_oos_ratio: float | None = None
        if is_np is not None and oos_np is not None and oos_np != 0:
            try:
                is_oos_ratio = float(is_np) / float(oos_np)
            except (TypeError, ValueError, ZeroDivisionError):
                is_oos_ratio = None
        return {
            "cycle": self.cycle,
            "train_start": self.train_start,
            "train_end": self.train_end,
            "test_start": self.test_start,
            "test_end": self.test_end,
            "params": self.selected_params,
            "oos_net_profit": oos_np,
            "oos_profit_factor": oos.get("profit_factor"),
            "oos_drawdown_pct": oos.get("drawdown_pct"),
            "oos_trades": oos.get("trades") or 0,
            "is_net_profit": is_np,
            "is_drawdown_pct": is_m.get("drawdown_pct"),
            "is_oos_ratio": is_oos_ratio,
            "passed_cycle": int(self.passed),
            "error": self.error or "",
        }


@dataclass
class WfaCandidateResult:
    candidate_id: int
    params: dict[str, Any]
    final_score_tick: float | None
    final_score_ohlc: float | None
    cycles: list[WfaCycleResult]
    summary: dict[str, Any]
    summary_reasons: list[str]
    wfa_mode: str = "fixed_params"

    def to_dict(self) -> dict[str, Any]:
        return {
            "candidate_id": self.candidate_id,
            "params": self.params,
            "final_score_tick": self.final_score_tick,
            "final_score_ohlc": self.final_score_ohlc,
            "wfa_mode": self.wfa_mode,
            "cycles": [c.to_dict() for c in self.cycles],
            "summary": self.summary,
            "summary_reasons": self.summary_reasons,
        }
