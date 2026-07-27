"""Pydantic models for API requests/responses."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class StrategySummary(BaseModel):
    id: str
    ea_name: str | None = None
    ea_path: str | None = None
    source: str | None = None
    param_count: int = 0
    config_path: str | None = None
    archived: bool = False
    archived_at: str | None = None
    parse_warning: str | None = None
    param_source: str | None = None


class PathRequest(BaseModel):
    path: str


class Mq5RefreshRequest(BaseModel):
    mq5_path: str | None = None


class ImportStrategyRequest(BaseModel):
    ea_path: str | None = None
    set_path: str | None = None
    mq5_path: str | None = None
    strategy_id: str | None = None
    parameters: list[dict[str, Any]] | None = None


class ImportFolderRequest(BaseModel):
    folder_path: str
    recursive: bool = True
    strategy_ids: list[str] | None = None
    ea_paths: list[str] | None = None


class CreateTestRequest(BaseModel):
    ea: str
    symbol: str
    timeframe: str
    start_date: str
    end_date: str
    top_pct: float = 1.0
    wfa_pct: float = 30.0
    wfa_train_days: int | None = Field(default=None, gt=0)
    wfa_test_days: int | None = Field(default=None, gt=0)
    max_tick_candidates: int = 10
    max_wfa_candidates: int = 10
    baseline_min_trades: int = Field(default=1, ge=1)
    param_overrides: list[dict[str, Any]] | None = None
    mt5_instance_id: str | None = None
    mt5_timeout_seconds: int | None = Field(default=None, gt=0)
    fallback_if_empty: bool = False
    dispatch: bool = True
    # fast_ohlc = 1_min_ohlc opti -> tick validation -> WFA (default)
    # tick_real_direct = every_tick_real opti -> WFA (skip tick validation)
    pipeline_mode: str = "fast_ohlc"
    screening_model: str | None = None
    validation_model: str | None = None
    skip_tick_validation: bool | None = None


class BatchTarget(BaseModel):
    symbol: str
    timeframe: str


class CreateBatchTestRequest(BaseModel):
    ea: str
    start_date: str
    end_date: str
    top_pct: float = 1.0
    wfa_pct: float = 30.0
    wfa_train_days: int | None = Field(default=None, gt=0)
    wfa_test_days: int | None = Field(default=None, gt=0)
    max_tick_candidates: int = 10
    max_wfa_candidates: int = 10
    baseline_min_trades: int = Field(default=1, ge=1)
    param_overrides: list[dict[str, Any]] | None = None
    mt5_instance_id: str | None = None
    mt5_timeout_seconds: int | None = Field(default=None, gt=0)
    fallback_if_empty: bool = False
    dispatch: bool = True
    pipeline_mode: str = "fast_ohlc"
    screening_model: str | None = None
    validation_model: str | None = None
    skip_tick_validation: bool | None = None
    targets: list[BatchTarget] = Field(min_length=1, max_length=50)
    batch_label: str | None = None


class BatchTestResponse(BaseModel):
    batch_id: str
    batch_label: str | None = None
    total: int
    runs: list["TestSummary"]


class WfaPreviewRequest(BaseModel):
    start_date: str
    end_date: str
    wfa_train_days: int | None = Field(default=None, gt=0)
    wfa_test_days: int | None = Field(default=None, gt=0)


class WfaPreviewWindow(BaseModel):
    cycle: int
    train_start: str
    train_end: str
    test_start: str
    test_end: str
    train_days: int
    test_days: int


class WfaPreviewResponse(BaseModel):
    start_date: str
    end_date: str
    total_days: int
    wfa_mode: str
    train_days: int
    test_days: int
    step_days: int
    fits: bool
    cycle_count: int
    oos_coverage_days: int
    oos_coverage_pct: float
    windows: list[WfaPreviewWindow] = Field(default_factory=list)
    error: str | None = None
    notice_fr: str = ""


class TestSummary(BaseModel):
    run_id: str
    created_at: str | None = None
    phase: str | None = None
    progress_pct: int | None = None
    error: str | None = None
    config: dict[str, Any] = Field(default_factory=dict)


class TestLibraryItem(TestSummary):
    ea: str | None = None
    symbol: str | None = None
    timeframe: str | None = None
    verdict: str | None = None
    decision_plain_fr: str | None = None
    final_wfa_score: float | None = None
    started_at: str | None = None
    finished_at: str | None = None
    favorite: bool = False
    note: str = ""


class TestReportSection(BaseModel):
    id: str
    title_fr: str
    title_en: str
    body_fr: str
    body_en: str


class TestReportCopyParams(BaseModel):
    audit_only: bool = False
    recommended_label_fr: str = ""
    recommended_label_en: str = ""
    base_label_fr: str = ""
    base_label_en: str = ""
    recommended: dict[str, Any] = Field(default_factory=dict)
    candidate_base: dict[str, Any] = Field(default_factory=dict)
    recommended_set_text: str = ""
    base_set_text: str = ""


class TestReportResponse(BaseModel):
    run_id: str
    status: str
    verdict: str | None = None
    decision_fr: str | None = None
    decision_en: str | None = None
    action_recommended_fr: str | None = None
    action_recommended_en: str | None = None
    best_candidate_id: int | None = None
    generated_at: str | None = None
    sections: list[TestReportSection] = Field(default_factory=list)
    conclusion_fr: str | None = None
    conclusion_en: str | None = None
    reasons: list[str] = Field(default_factory=list)
    reasons_translated_fr: list[str] = Field(default_factory=list)
    copy_params: TestReportCopyParams | None = None
    message: str | None = None
