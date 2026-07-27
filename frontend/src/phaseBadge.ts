/** CSS badge class for pipeline phase labels. */
export function phaseBadgeClass(phase: string | null | undefined): string {
  const p = (phase ?? "").toLowerCase().replace(/\s+/g, "_");
  if (!p) return "badge";
  if (p === "queued") return "badge badge-queued";
  if (p === "dispatching") return "badge badge-queued";
  if (p === "failed" || p === "cancelled") return "badge badge-failed";
  if (p === "done" || p === "excel" || p === "completed") return "badge badge-completed";
  if (p === "baseline") return "badge badge-tick_validation";
  if (p.includes("tick")) return "badge badge-tick_validation";
  if (p.includes("wfa")) return "badge badge-wfa";
  if (p.includes("ohlc") || p === "selection") return "badge badge-ohlc_opti";
  return "badge";
}

/** Badge for degraded runs that still reached phase done. */
export function outcomeBadgeClass(outcome: string | null | undefined): string {
  const o = (outcome ?? "").toLowerCase();
  if (!o || o === "completed") return "badge badge-completed";
  return "badge badge-verdict-inconclusive";
}

export function outcomeLabel(outcome: string | null | undefined): string {
  const o = (outcome ?? "").toLowerCase();
  if (!o || o === "completed") return "Terminé";
  if (o === "no_data") return "Terminé (sans données)";
  if (o === "error") return "Terminé (dégradé)";
  return `Terminé (${outcome})`;
}

/** User-facing label for pipeline phases. */
export function phaseLabel(phase: string | null | undefined): string {
  const p = (phase ?? "").toLowerCase();
  const map: Record<string, string> = {
    queued: "En file",
    dispatching: "Lancement…",
    baseline: "Baseline ticks réels",
    ohlc_opti: "Optimisation OHLC",
    selection: "Sélection",
    tick_validation: "Validation tick",
    wfa: "WFA",
    excel: "Export Excel",
    done: "Terminé",
    failed: "Échec",
    cancelled: "Annulé",
  };
  return map[p] ?? phase ?? "—";
}

export function verdictBadgeClass(verdict: string | null | undefined): string {
  const v = (verdict ?? "").toUpperCase();
  if (v === "PASS") return "badge badge-verdict-pass";
  if (v === "FAIL") return "badge badge-verdict-fail";
  return "badge badge-verdict-inconclusive";
}
