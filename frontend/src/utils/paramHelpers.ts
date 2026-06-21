import type { ParamRow } from "../api";

export function paramSourceType(p: ParamRow): string {
  if (p.source_type) return p.source_type;
  if ((p.options?.length ?? 0) > 0 || p.type === "enum") return "enum";
  if (p.type === "bool") return "bool";
  if (p.type === "string") return "text";
  return "numeric";
}

export function isBoolLikeValue(value: unknown): boolean {
  if (typeof value === "boolean") return true;
  if (typeof value === "string") {
    const s = value.trim().toLowerCase();
    return s === "true" || s === "false";
  }
  return false;
}

export function isNumericParam(p: ParamRow): boolean {
  if (p.type === "bool" || paramSourceType(p) === "bool") return false;
  if (isBoolLikeValue(p.value)) return false;
  return paramSourceType(p) === "numeric";
}

function isRangeEmpty(p: ParamRow): boolean {
  return (
    p.start == null ||
    p.start === "" ||
    p.step == null ||
    p.step === "" ||
    p.stop == null ||
    p.stop === ""
  );
}

export function suggestOptimizationRanges(
  param: ParamRow,
): Pick<ParamRow, "start" | "step" | "stop"> {
  const raw = Number(param.value);
  const num = Number.isFinite(raw) ? raw : 1;
  if (param.type === "int") {
    const v = Math.round(num);
    const span = Math.max(10, Math.abs(v), Math.round(Math.abs(v) * 0.5) || 1);
    const step = Math.max(1, Math.floor(span / 10) || 1);
    return { start: Math.max(0, v - span), step, stop: v + span };
  }
  const span = Math.max(Math.abs(num) * 0.5, 0.1);
  const step = Math.round((span / 10) * 10000) / 10000 || 0.01;
  return {
    start: Math.round(Math.max(0, num - span) * 10000) / 10000,
    step,
    stop: Math.round((num + span) * 10000) / 10000,
  };
}

export function withSuggestedRanges(param: ParamRow): ParamRow {
  if (!isNumericParam(param) || !isRangeEmpty(param)) return param;
  return { ...param, ...suggestOptimizationRanges(param) };
}

export function applyParamFieldUpdate(
  param: ParamRow,
  field: keyof ParamRow,
  value: unknown,
): ParamRow {
  const next = { ...param, [field]: value } as ParamRow;
  if (field === "optimize" && value === true) {
    return withSuggestedRanges(next);
  }
  return next;
}
