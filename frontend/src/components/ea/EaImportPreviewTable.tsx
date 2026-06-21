import type { FolderPreviewItem } from "./types";
import { confidenceBadgeClass, confidenceLabel } from "./types";

type Props = {
  items: FolderPreviewItem[];
  onSelectDiagnostics?: (item: FolderPreviewItem) => void;
};

export default function EaImportPreviewTable({ items, onSelectDiagnostics }: Props) {
  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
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
                {onSelectDiagnostics ? (
                  <button
                    type="button"
                    className="secondary"
                    onClick={() => onSelectDiagnostics(item)}
                  >
                    Voir diagnostic
                  </button>
                ) : null}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
