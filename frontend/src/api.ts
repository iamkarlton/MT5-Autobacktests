const API = "/api";

export type Strategy = {
  id: string;
  ea_name?: string | null;
  ea_path?: string | null;
  source?: string | null;
  param_count?: number;
  config_path?: string | null;
  archived?: boolean;
  archived_at?: string | null;
  parse_warning?: string | null;
  param_source?: string | null;
};
export type ParamOption = { value: string; label: string };

export type ParamRow = {
  name: string;
  type: string;
  value: unknown;
  start?: unknown;
  step?: unknown;
  stop?: unknown;
  optimize: boolean;
  options?: ParamOption[];
  source_type?: "numeric" | "text" | "enum" | "bool";
};
export type TestSummary = {
  run_id: string;
  created_at?: string;
  phase?: string;
  progress_pct?: number;
  error?: string;
  outcome?: string;
  degraded?: boolean;
  warnings?: string[];
  config: Record<string, unknown>;
};

export type TestStatus = {
  phase?: string;
  progress_pct?: number;
  error?: string;
  phase_detail?: string;
  outcome?: string;
  degraded?: boolean;
  warnings?: string[];
};

export type TestDetail = {
  run_id: string;
  config: Record<string, unknown>;
  status: TestStatus;
  selection_summary?: Record<string, unknown> | null;
  log_tail?: string;
};

export type TestStreamPayload = {
  status?: TestStatus;
  log_tail?: string;
};

function parseApiError(text: string, status: number): string {
  if (!text) return `HTTP ${status}`;
  try {
    const data = JSON.parse(text) as { detail?: unknown };
    const d = data.detail;
    if (typeof d === "string") return d;
    if (Array.isArray(d)) {
      return d
        .map((x) => (typeof x === "object" && x && "msg" in x ? String((x as { msg: string }).msg) : String(x)))
        .join("; ");
    }
  } catch {
    /* not JSON */
  }
  return text;
}

function apiFailureHint(status: number, body: string): string | null {
  const looksLikeStreamlit =
    body.includes("Streamlit") || body.trimStart().startsWith("<!DOCTYPE") || body.trimStart().startsWith("<html");
  if (status === 405 || (status === 404 && looksLikeStreamlit) || looksLikeStreamlit) {
    return (
      "L'API FastAPI ne répond pas (le port est peut‑être occupé par l'ancien dashboard Streamlit sur 8803). " +
      "Fermez ce dashboard, puis lancez start.bat depuis le dossier « MT5 autobacktests » et ouvrez http://localhost:5173."
    );
  }
  if (status === 405) {
    return "Méthode HTTP refusée — redémarrez l'API avec start.bat (uvicorn sur le port 8804).";
  }
  return null;
}

export async function checkApiHealth(): Promise<{ ok: boolean; error?: string }> {
  try {
    const r = await fetch(`${API}/health`);
    if (!r.ok) {
      const body = await r.text();
      const hint = apiFailureHint(r.status, body);
      return { ok: false, error: hint ?? `HTTP ${r.status}` };
    }
    const data = (await r.json()) as {
      status?: string;
      save_verification?: boolean | number;
      repo_root?: string;
    };
    if (data.status !== "ok") {
      return { ok: false, error: "Réponse API inattendue." };
    }
    if (!data.save_verification) {
      return {
        ok: false,
        error:
          "API obsolète sur le port 8804 (la sauvegarde des paramètres ne fonctionnera pas). " +
          "Fermez toutes les fenêtres « autobacktests-api », puis relancez start.bat depuis « MT5 autobacktests ».",
      };
    }
    return { ok: true };
  } catch {
    return {
      ok: false,
      error:
        "API indisponible sur le port 8804. Lancez start_api.bat ou start.bat depuis le dossier « MT5 autobacktests ».",
    };
  }
}

export async function fetchJson<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(`${API}${path}`, init);
  if (!r.ok) {
    const err = await r.text();
    const hint = apiFailureHint(r.status, err);
    throw new Error(hint ?? parseApiError(err, r.status));
  }
  return r.json() as Promise<T>;
}

export const listStrategies = (includeArchived = false) =>
  fetchJson<Strategy[]>(
    `/strategies${includeArchived ? "?include_archived=true" : ""}`
  );
export const archiveStrategy = (eaId: string) =>
  fetchJson<{ id: string; archived: boolean; archived_at?: string | null }>(
    `/strategies/${encodeURIComponent(eaId)}/archive`,
    { method: "POST" }
  );
export const restoreStrategy = (eaId: string) =>
  fetchJson<{ id: string; archived: boolean; archived_at?: string | null }>(
    `/strategies/${encodeURIComponent(eaId)}/restore`,
    { method: "POST" }
  );
export const archiveAllActiveStrategies = () =>
  fetchJson<{
    archived_count: number;
    skipped_count: number;
    failed: number;
    results: Array<{ id: string; status: string; archived_at?: string; error?: string }>;
  }>("/strategies/archive-all-active", { method: "POST" });
export const getStrategy = (ea: string) =>
  fetchJson<Record<string, unknown>>(`/strategies/${encodeURIComponent(ea)}`);
export const getParams = (ea: string) => fetchJson<ParamRow[]>(`/strategies/${ea}/params`);
export const saveParams = (ea: string, params: ParamRow[]) =>
  fetchJson<{ status: string; config_path?: string; param_count?: number }>(
    `/strategies/${ea}/params`,
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(params),
    }
  );
export type FolderPreviewItem = {
  ea_path: string;
  ea_name: string;
  strategy_id: string;
  mq5_path: string | null;
  set_path: string | null;
  param_count: number;
  param_source: string;
  parse_warning: string | null;
  confidence?: "ok" | "warning" | "error";
  parser_mode?: string;
  includes_missing_count?: number;
  diagnostics?: Array<{ code: string; level: string; message: string }>;
  diagnostic_codes?: string[];
};

export type FolderImportResult = {
  folder_path: string;
  recursive: boolean;
  total_ex5: number;
  imported: number;
  updated: number;
  failed: number;
  results: Array<{
    strategy_id: string;
    ea_path: string;
    ea_name: string;
    status: string;
    param_source?: string | null;
    param_count?: number;
    parse_warning?: string | null;
    confidence?: "ok" | "warning" | "error";
    error?: string;
    catalog_path?: string;
  }>;
};

export type FolderPreviewResult = {
  folder_path: string;
  folder_exists: boolean;
  recursive: boolean;
  total_ex5: number;
  sample_ex5: string[];
  items?: FolderPreviewItem[];
  zero_param_count?: number;
};

export const previewStrategyFolder = (folderPath: string, recursive = true) =>
  fetchJson<FolderPreviewResult>("/strategies/preview-folder", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ folder_path: folderPath, recursive }),
  });

export const importStrategyFolder = (
  folderPath: string,
  recursive = true,
  selection?: { strategyIds?: string[]; eaPaths?: string[] }
) =>
  fetchJson<FolderImportResult>("/strategies/import-folder", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      folder_path: folderPath,
      recursive,
      strategy_ids: selection?.strategyIds,
      ea_paths: selection?.eaPaths,
    }),
  });

export const importStrategy = (body: Record<string, unknown>) =>
  fetchJson<{
    strategy_id: string;
    ea_name: string;
    ea_path: string;
    param_count: number;
    parameters: ParamRow[];
  }>("/strategies/import", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
export const parseSetFile = (path: string) =>
  fetchJson<{ parameters: ParamRow[]; count: number }>("/strategies/parse-set", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ path }),
  });
export const parseMq5File = (path: string) =>
  fetchJson<{ parameters: ParamRow[]; count: number }>("/strategies/parse-mq5", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ path }),
  });

export type RefreshMq5Result = {
  strategy_id: string;
  mq5_path: string;
  param_count: number;
  enum_count: number;
  unmatched: string[];
  parameters: ParamRow[];
};

export const refreshParamsFromMq5 = (eaId: string, mq5Path?: string) =>
  fetchJson<RefreshMq5Result>(`/strategies/${eaId}/params/refresh-mq5`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(mq5Path ? { mq5_path: mq5Path } : {}),
  });

export type RefreshAllMq5Result = {
  search_roots: string[];
  mq5_files_indexed: number;
  total_strategies: number;
  refreshed: number;
  skipped: number;
  failed: number;
  results: Array<{
    strategy_id: string;
    ea_name?: string;
    status: string;
    mq5_path?: string;
    param_count?: number;
    reason?: string;
    error?: string;
  }>;
};

export const refreshAllParamsFromMq5 = () =>
  fetchJson<RefreshAllMq5Result>("/strategies/params/refresh-all-mq5", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({}),
  });
export type WfaPreviewWindow = {
  cycle: number;
  train_start: string;
  train_end: string;
  test_start: string;
  test_end: string;
  train_days: number;
  test_days: number;
};

export type WfaPreview = {
  start_date: string;
  end_date: string;
  total_days: number;
  wfa_mode: string;
  train_days: number;
  test_days: number;
  step_days: number;
  fits: boolean;
  cycle_count: number;
  oos_coverage_days: number;
  oos_coverage_pct: number;
  windows: WfaPreviewWindow[];
  error?: string | null;
  notice_fr: string;
};

export const previewWfaTimeline = (body: Record<string, unknown>) =>
  fetchJson<WfaPreview>("/tests/wfa-preview", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });

export const listTests = () => fetchJson<TestSummary[]>("/tests");

export type SchedulerState = {
  enabled: boolean;
  running: boolean;
  poll_interval_seconds: number;
  last_dispatch: string[];
  last_error: string | null;
};

export type RunnerInstancesResponse = {
  scheduler: SchedulerState;
  queued: number;
  instances: Array<{
    id: string;
    enabled: boolean;
    locked: boolean;
    pid: number | null;
    active_run?: string | null;
    active_phase?: string | null;
  }>;
};

export type QueueItem = {
  run_id: string;
  created_at?: string | null;
  ea?: string | null;
  symbol?: string | null;
  timeframe?: string | null;
  batch_id?: string | null;
  batch_index?: number | null;
  batch_total?: number | null;
  batch_label?: string | null;
};

export type BatchSummary = {
  batch_id: string;
  batch_label?: string | null;
  created_at?: string | null;
  total: number;
  done_count: number;
  active_run?: string | null;
  next_queued?: string | null;
};

export const getQueue = () =>
  fetchJson<{ queued: QueueItem[]; summary: unknown; scheduler?: SchedulerState }>("/queue");
export const listBatches = () => fetchJson<{ batches: BatchSummary[] }>("/batches");
export const getBatch = (batchId: string) =>
  fetchJson<{
    batch_id: string;
    batch_label?: string | null;
    total: number;
    done_count: number;
    active_run?: string | null;
    next_queued?: string | null;
    runs: Array<{
      run_id: string;
      symbol?: string;
      timeframe?: string;
      batch_index?: number;
      phase?: string;
      progress_pct?: number;
    }>;
  }>(`/batches/${encodeURIComponent(batchId)}`);
export const getScheduler = () => fetchJson<SchedulerState>("/scheduler");
export const stopScheduler = () =>
  fetchJson<SchedulerState & { status: string }>("/scheduler/stop", { method: "POST" });
export const startScheduler = () =>
  fetchJson<SchedulerState & { status: string }>("/scheduler/start", { method: "POST" });
export const getRunnerInstances = () => fetchJson<RunnerInstancesResponse>("/runner/instances");
export const dispatchQueue = () =>
  fetchJson<{ started: string[] }>("/queue/dispatch", { method: "POST" });

export type CreateTestBody = {
  ea: string;
  symbol: string;
  timeframe: string;
  start_date: string;
  end_date: string;
  top_pct?: number;
  wfa_pct?: number;
  wfa_train_days?: number;
  wfa_test_days?: number;
  max_tick_candidates?: number;
  max_wfa_candidates?: number;
  param_overrides?: ParamRow[];
  mt5_timeout_seconds?: number;
  dispatch?: boolean;
  pipeline_mode?: "fast_ohlc" | "tick_real_direct";
  screening_model?: string;
  validation_model?: string;
  skip_tick_validation?: boolean;
};

export const createTest = (body: CreateTestBody) =>
  fetchJson<TestSummary>("/tests", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });

export type BatchTarget = { symbol: string; timeframe: string };

export type CreateBatchTestBody = Omit<CreateTestBody, "symbol" | "timeframe"> & {
  targets: BatchTarget[];
  batch_label?: string;
};

export type BatchTestResponse = {
  batch_id: string;
  batch_label?: string | null;
  total: number;
  runs: TestSummary[];
};

export const createBatchTest = (body: CreateBatchTestBody) =>
  fetchJson<BatchTestResponse>("/tests/batch", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });

export const getTest = (runId: string) => fetchJson<TestDetail>(`/tests/${runId}`);

export type TestReportSection = {
  id: string;
  title_fr: string;
  title_en: string;
  body_fr: string;
  body_en: string;
};

export type TestReportCopyParams = {
  audit_only?: boolean;
  recommended_label_fr?: string;
  recommended_label_en?: string;
  base_label_fr?: string;
  base_label_en?: string;
  recommended?: Record<string, unknown>;
  candidate_base?: Record<string, unknown>;
  recommended_set_text?: string;
  base_set_text?: string;
};

export type TestReport = {
  run_id: string;
  status: "ready" | "pending";
  verdict?: string | null;
  decision_fr?: string | null;
  decision_en?: string | null;
  action_recommended_fr?: string | null;
  action_recommended_en?: string | null;
  best_candidate_id?: number | null;
  generated_at?: string | null;
  sections?: TestReportSection[];
  conclusion_fr?: string | null;
  conclusion_en?: string | null;
  reasons?: string[];
  reasons_translated_fr?: string[];
  copy_params?: TestReportCopyParams | null;
  message?: string | null;
  warnings?: string[];
  outcome?: string;
  degraded?: boolean;
  error?: string | null;
};

export const getTestReport = (runId: string) => fetchJson<TestReport>(`/tests/${runId}/report`);
export const cancelTest = (runId: string) =>
  fetchJson<{ status: string }>(`/tests/${runId}/cancel`, { method: "POST" });

export type CriteriaItem = {
  id: string;
  label_fr: string;
  explanation_fr: string;
  ok: boolean | null;
  value: string;
  threshold: string;
};

export type PipelineStage = {
  id: string;
  label_fr: string;
  help_fr: string;
  count_in: number;
  count_out: number;
};

export type GuidedSummary = {
  headline_fr: string;
  verdict_plain_fr: string;
  next_step_fr: string;
  criteria_checklist: CriteriaItem[];
  criteria_passed: number;
  criteria_failed: number;
  criteria_total: number;
  pipeline_stages: PipelineStage[];
  funnel_sentence_fr: string;
  reasons_human_fr: string[];
  best_robust_candidate_id?: number | null;
  best_research_candidate_id?: number | null;
  robust_vs_research_help_fr?: string;
};

export type RunAnalytics = {
  guided_summary?: GuidedSummary;
  meta: {
    run_id: string;
    ea?: string;
    symbol?: string;
    timeframe?: string;
    start_date?: string;
    end_date?: string;
    phase?: string;
    outcome?: string;
    degraded?: boolean;
    warnings?: string[];
    wfa_mode?: string;
    generated_at?: string;
    pipeline_counts?: Record<string, number>;
    data_coverage?: Record<string, number>;
  };
  summary: {
    verdict?: string | null;
    decision_fr?: string | null;
    action_fr?: string | null;
    outcome?: string;
    degraded?: boolean;
    warnings?: string[];
    error?: string | null;
    best_robust_candidate_id?: number | null;
    best_research_candidate_id?: number | null;
    kpis?: Record<string, unknown>;
    reasons?: string[];
    acceptance_criteria_fr?: string[];
  };
  pipeline_funnel?: Record<string, unknown>;
  rankings?: Array<Record<string, unknown>>;
  wfa?: {
    timeline?: Record<string, unknown>;
    cycles?: Array<Record<string, unknown>>;
    candidate_summaries?: Array<Record<string, unknown>>;
  };
  tick_validation?: Array<Record<string, unknown>>;
  equity?: {
    series?: Array<{
      label: string;
      candidate_id?: number;
      points?: Array<Record<string, unknown>>;
      metrics?: Record<string, unknown>;
      monthly_returns?: Array<{ month: string; return_pct: number }>;
      return_distribution?: { bins: number[]; counts: number[] };
      source?: string;
    }>;
  };
  ohlc_scatter?: Array<Record<string, unknown>>;
  param_sensitivity?: Array<{ param: string; values: Array<Record<string, unknown>> }>;
  optimized_param_names?: string[];
  copy_params?: TestReportCopyParams | null;
  notice?: { fr?: string[] };
};

export type PaginatedResponse<T> = {
  total: number;
  offset: number;
  limit: number;
  items: T[];
};

export type DealsPage = {
  total: number;
  offset: number;
  limit: number;
  headers: string[];
  rows: string[][];
  source?: string;
};

export type ParamHeatmap = {
  param_x: string;
  param_y: string;
  metric: string;
  x_values: string[];
  y_values: string[];
  matrix: Array<Array<number | null>>;
  sample_size: number;
};

export const getRunAnalytics = (runId: string) => fetchJson<RunAnalytics>(`/tests/${runId}/analytics`);

export const getAnalyticsOhlcPasses = (
  runId: string,
  params?: { offset?: number; limit?: number; min_score?: number; passed_only?: boolean },
) => {
  const q = new URLSearchParams();
  if (params?.offset != null) q.set("offset", String(params.offset));
  if (params?.limit != null) q.set("limit", String(params.limit));
  if (params?.min_score != null) q.set("min_score", String(params.min_score));
  if (params?.passed_only) q.set("passed_only", "true");
  const qs = q.toString();
  return fetchJson<PaginatedResponse<Record<string, unknown>>>(
    `/tests/${runId}/analytics/ohlc-passes${qs ? `?${qs}` : ""}`,
  );
};

export const getAnalyticsDeals = (
  runId: string,
  source: string,
  params?: { offset?: number; limit?: number },
) => {
  const q = new URLSearchParams({ source });
  if (params?.offset != null) q.set("offset", String(params.offset));
  if (params?.limit != null) q.set("limit", String(params.limit));
  return fetchJson<DealsPage>(`/tests/${runId}/analytics/deals?${q}`);
};

export const getAnalyticsParamHeatmap = (
  runId: string,
  paramX: string,
  paramY: string,
  metric = "final_score",
) =>
  fetchJson<ParamHeatmap>(
    `/tests/${runId}/analytics/param-heatmap?param_x=${encodeURIComponent(paramX)}&param_y=${encodeURIComponent(paramY)}&metric=${encodeURIComponent(metric)}`,
  );

export const analyticsExportUrl = (runId: string, section: string) =>
  `/api/tests/${runId}/analytics/export/${section}.csv`;

export type TestLibraryItem = TestSummary & {
  ea?: string | null;
  symbol?: string | null;
  timeframe?: string | null;
  verdict?: string | null;
  decision_plain_fr?: string | null;
  final_wfa_score?: number | null;
  started_at?: string | null;
  finished_at?: string | null;
  favorite?: boolean;
  note?: string;
  outcome?: string;
  degraded?: boolean;
};

export type TargetPreset = {
  id: string;
  name: string;
  ea?: string | null;
  targets: BatchTarget[];
};

export type LastTargetSelection = {
  selected_symbols: string[];
  selected_timeframes: string[];
  excluded_keys: string[];
  custom_targets: BatchTarget[];
};

export type UserPrefs = {
  favorites: string[];
  notes: Record<string, string>;
  target_presets?: TargetPreset[];
  last_target_selection?: Record<string, LastTargetSelection>;
};

export type PairsUniverse = {
  symbols: string[];
  timeframes: string[];
  date_range: { start: string; end: string };
  yaml: string;
  path: string;
};

export const getPairsUniverse = () => fetchJson<PairsUniverse>("/pairs-universe");

export const savePairsUniverseYaml = (yaml: string) =>
  fetchJson<PairsUniverse>("/pairs-universe/yaml", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ yaml }),
  });

export type ArtifactItem = {
  id: string;
  label: string;
  path: string;
  kind: "download" | "html";
  size?: number | null;
};

export const listTestsLibrary = (params?: {
  favorites_only?: boolean;
  phase?: string;
  ea?: string;
  symbol?: string;
  q?: string;
  verdict?: string;
  sort?: string;
}) => {
  const q = new URLSearchParams();
  if (params?.favorites_only) q.set("favorites_only", "true");
  if (params?.phase) q.set("phase", params.phase);
  if (params?.ea) q.set("ea", params.ea);
  if (params?.symbol) q.set("symbol", params.symbol);
  if (params?.q) q.set("q", params.q);
  if (params?.verdict) q.set("verdict", params.verdict);
  if (params?.sort) q.set("sort", params.sort);
  const qs = q.toString();
  return fetchJson<TestLibraryItem[]>(`/tests/library${qs ? `?${qs}` : ""}`);
};

export const getUserPrefs = () => fetchJson<UserPrefs>("/user-prefs");

export const toggleFavorite = (runId: string) =>
  fetchJson<{ run_id: string; favorite: boolean; favorites: string[] }>(
    `/user-prefs/favorites/${encodeURIComponent(runId)}`,
    { method: "POST" },
  );

export const setRunNote = (runId: string, note: string) =>
  fetchJson<{ run_id: string; note: string }>(`/user-prefs/notes/${encodeURIComponent(runId)}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ note }),
  });

export const createTargetPreset = (body: {
  name: string;
  targets: BatchTarget[];
  ea?: string | null;
}) =>
  fetchJson<TargetPreset>("/user-prefs/target-presets", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });

export const deleteTargetPreset = (presetId: string) =>
  fetchJson<{ id: string; deleted: boolean }>(
    `/user-prefs/target-presets/${encodeURIComponent(presetId)}`,
    { method: "DELETE" },
  );

export const saveLastTargetSelection = (eaId: string, selection: LastTargetSelection) =>
  fetchJson<{ ea: string; selection: LastTargetSelection }>(
    `/user-prefs/last-target-selection/${encodeURIComponent(eaId)}`,
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(selection),
    },
  );

export const getRunArtifacts = (runId: string) =>
  fetchJson<{ run_id: string; items: ArtifactItem[] }>(`/tests/${runId}/artifacts`);

export const artifactFileUrl = (runId: string, path: string) =>
  `/api/tests/${runId}/artifacts/file/${path.split("/").map(encodeURIComponent).join("/")}`;
