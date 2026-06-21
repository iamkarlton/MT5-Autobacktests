import { useMemo } from "react";
import type { ParamRow } from "../api";

function paramsToSetText(params: ParamRow[]): string {
  return params
    .filter((p) => p.value !== undefined && p.value !== null && p.value !== "")
    .map((p) => `${p.name}=${p.value}`)
    .join("\n");
}

function countBySource(params: ParamRow[]) {
  let numeric = 0;
  let text = 0;
  let enums = 0;
  let bools = 0;
  let optimized = 0;
  for (const p of params) {
    const st =
      p.source_type ??
      (p.options?.length || p.type === "enum"
        ? "enum"
        : p.type === "bool"
          ? "bool"
          : p.type === "string"
            ? "text"
            : "numeric");
    if (st === "enum") enums += 1;
    else if (st === "bool") bools += 1;
    else if (st === "text") text += 1;
    else numeric += 1;
    if (p.optimize) optimized += 1;
  }
  return { numeric, text, enums, bools, optimized, total: params.length };
}

type Props = {
  params: ParamRow[];
  hasMq5Hint?: boolean;
};

export default function ParamPreviewPanel({ params, hasMq5Hint = true }: Props) {
  const counts = useMemo(() => countBySource(params), [params]);
  const setText = useMemo(() => paramsToSetText(params), [params]);
  const enumCount = counts.enums;

  const copyAll = async () => {
    if (!setText) return;
    await navigator.clipboard.writeText(setText);
  };

  return (
    <details className="param-preview" open>
      <summary>Paramètres EA pré-enregistrés / EA preset parameters</summary>
      {params.length === 0 ? (
        <p className="hint">
          Aucun paramètre chargé. Importez l’EA avec un fichier <code>.mq5</code> pour voir les listes déroulantes (
          <code>enum</code>).
        </p>
      ) : (
        <>
          <p className="hint param-preview-stats">
            Total {counts.total} · numériques {counts.numeric} · texte {counts.text} · listes {counts.enums} · bool{" "}
            {counts.bools} · optimisés {counts.optimized}
          </p>
          {enumCount === 0 && hasMq5Hint && (
            <p className="hint">
              Aucune liste déroulante (<code>enum</code>) détectée. Si l’EA n’a été importé que depuis un{" "}
              <code>.ex5</code> ou <code>.set</code>, les choix MT5 internes ne sont pas toujours visibles.
            </p>
          )}
          <div className="btn-row">
            <button type="button" className="secondary" onClick={() => void copyAll()} disabled={!setText}>
              Copier les paramètres
            </button>
          </div>
          <pre className="param-set-preview">{setText || "—"}</pre>
        </>
      )}
    </details>
  );
}
