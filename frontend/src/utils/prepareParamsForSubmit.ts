import type { ParamRow } from "../api";
import { isNumericParam } from "./paramHelpers";

function toNumber(raw: unknown): number | undefined {
  if (raw === null || raw === undefined || raw === "") return undefined;
  const n = typeof raw === "number" ? raw : Number(raw);
  return Number.isNaN(n) ? undefined : n;
}

/** Normalize param rows before POST /api/tests (numeric ranges, strip UI nulls). */
export function prepareParamsForSubmit(params: ParamRow[]): ParamRow[] {
  return params.map((p) => {
    const optimize = Boolean(p.optimize) && isNumericParam(p);
    const row: ParamRow = {
      name: p.name,
      type: p.type,
      value: p.value,
      optimize,
      source_type: p.source_type,
    };
    if (p.options?.length) {
      row.options = p.options;
    }
    if (optimize) {
      const start = toNumber(p.start);
      const step = toNumber(p.step);
      const stop = toNumber(p.stop);
      if (start !== undefined) row.start = start;
      if (step !== undefined) row.step = step;
      if (stop !== undefined) row.stop = stop;
    }
    return row;
  });
}
