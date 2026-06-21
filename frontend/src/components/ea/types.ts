export type EaDiagnostic = {
  code: string;
  level: string;
  message: string;
  detail?: unknown;
};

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
  diagnostics?: EaDiagnostic[];
  diagnostic_codes?: string[];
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

export type FolderImportRow = {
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
};

export type FolderImportResult = {
  folder_path: string;
  recursive: boolean;
  total_ex5: number;
  imported: number;
  updated: number;
  failed: number;
  results: FolderImportRow[];
};

export function confidenceBadgeClass(confidence?: string): string {
  if (confidence === "error") return "badge badge-failed";
  if (confidence === "warning") return "badge badge-pending";
  if (confidence === "ok") return "badge badge-completed";
  return "badge";
}

export function confidenceLabel(confidence?: string): string {
  if (confidence === "error") return "Erreur";
  if (confidence === "warning") return "Attention";
  if (confidence === "ok") return "OK";
  return "—";
}
