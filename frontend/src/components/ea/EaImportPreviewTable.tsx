import type { FolderPreviewItem } from "./types";
import { confidenceBadgeClass, confidenceLabel } from "./types";

type Props = {
  items: FolderPreviewItem[];
  selectedEaPaths: Set<string>;
  onToggle: (eaPath: string) => void;
  onSelectAll: () => void;
  onSelectOkOnly: () => void;
  onImportSelected: () => void;
  importPending?: boolean;
  onSelectDiagnostics?: (item: FolderPreviewItem) => void;
  onUseForIndividualImport?: (item: FolderPreviewItem) => void;
};

function isOkItem(item: FolderPreviewItem): boolean {
  return item.confidence === "ok" && item.param_count > 0;
}

export default function EaImportPreviewTable({
  items,
  selectedEaPaths,
  onToggle,
  onSelectAll,
  onSelectOkOnly,
  onImportSelected,
  importPending = false,
  onSelectDiagnostics,
  onUseForIndividualImport,
}: Props) {
  const selectedCount = items.filter((i) => selectedEaPaths.has(i.ea_path)).length;

  return (
    <div>
      <div className="btn-row" style={{ marginBottom: "0.75rem" }}>
        <button type="button" className="secondary" onClick={onSelectAll}>
          Tout sélectionner
        </button>
        <button type="button" className="secondary" onClick={onSelectOkOnly}>
          Sélectionner seulement OK
        </button>
        <button
          type="button"
          onClick={onImportSelected}
          disabled={selectedCount === 0 || importPending}
        >
          {importPending
            ? "Import en cours…"
            : `Importer sélection (${selectedCount})`}
        </button>
      </div>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th style={{ width: "2.5rem" }} />
              <th>EA</th>
              <th>Params</th>
              <th>Source</th>
              <th>Qualité</th>
              <th>Includes manquants</th>
              <th>Avertissement</th>
              <th>Actions</th>
            </tr>
          </thead>
          <tbody>
            {items.map((item) => (
              <tr key={item.ea_path}>
                <td>
                  <input
                    type="checkbox"
                    checked={selectedEaPaths.has(item.ea_path)}
                    onChange={() => onToggle(item.ea_path)}
                    aria-label={`Sélectionner ${item.ea_name}`}
                  />
                </td>
                <td title={item.ea_path}>{item.ea_name}</td>
                <td>
                  {item.param_count === 0 ? (
                    <span className="badge badge-failed">0 param</span>
                  ) : (
                    item.param_count
                  )}
                </td>
                <td>
                  {item.param_source}
                  {item.parser_mode ? (
                    <span className="muted" style={{ display: "block", fontSize: "0.75rem" }}>
                      {item.parser_mode}
                    </span>
                  ) : null}
                </td>
                <td>
                  <span className={confidenceBadgeClass(item.confidence)}>
                    {confidenceLabel(item.confidence)}
                  </span>
                </td>
                <td>
                  {(item.includes_missing_count ?? 0) > 0 ? (
                    <span className="badge badge-pending">{item.includes_missing_count}</span>
                  ) : (
                    "—"
                  )}
                </td>
                <td className="muted" style={{ fontSize: "0.85rem" }}>
                  {item.parse_warning ?? "—"}
                </td>
                <td>
                  <div className="btn-row" style={{ margin: 0, flexWrap: "wrap" }}>
                    {onSelectDiagnostics ? (
                      <button
                        type="button"
                        className="secondary"
                        onClick={() => onSelectDiagnostics(item)}
                      >
                        Diagnostic
                      </button>
                    ) : null}
                    {onUseForIndividualImport ? (
                      <button
                        type="button"
                        className="secondary"
                        onClick={() => onUseForIndividualImport(item)}
                      >
                        Import individuel
                      </button>
                    ) : null}
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="muted" style={{ fontSize: "0.85rem", marginTop: "0.5rem" }}>
        {items.filter(isOkItem).length} EA avec qualité OK sur {items.length} affichés.
      </p>
    </div>
  );
}
