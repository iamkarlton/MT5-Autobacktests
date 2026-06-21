import type { EaDiagnostic, FolderPreviewItem } from "./types";
import { confidenceBadgeClass, confidenceLabel } from "./types";

type Props = {
  item: FolderPreviewItem | null;
  onClose: () => void;
};

function diagnosticLevelClass(level: string): string {
  if (level === "error") return "badge badge-failed";
  if (level === "warning") return "badge badge-pending";
  return "badge";
}

export default function EaDiagnosticsPanel({ item, onClose }: Props) {
  if (!item) return null;
  const diagnostics = item.diagnostics ?? [];

  return (
    <div className="card">
      <div className="btn-row" style={{ justifyContent: "space-between", marginBottom: "0.75rem" }}>
        <h3 style={{ margin: 0 }}>Diagnostic — {item.ea_name}</h3>
        <button type="button" className="secondary" onClick={onClose}>
          Fermer
        </button>
      </div>
      <p>
        Qualité :{" "}
        <span className={confidenceBadgeClass(item.confidence)}>
          {confidenceLabel(item.confidence)}
        </span>
      </p>
      <p className="muted" style={{ wordBreak: "break-all" }}>
        {item.ea_path}
      </p>
      <ul className="muted" style={{ fontSize: "0.9rem" }}>
        <li>MQ5 : {item.mq5_path ?? "—"}</li>
        <li>SET : {item.set_path ?? "—"}</li>
        <li>Source params : {item.param_source}</li>
        <li>Parser : {item.parser_mode ?? "—"}</li>
      </ul>
      {diagnostics.length === 0 ? (
        <p className="muted">Aucun diagnostic — parsing considéré sain.</p>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Code</th>
                <th>Niveau</th>
                <th>Message</th>
              </tr>
            </thead>
            <tbody>
              {diagnostics.map((d: EaDiagnostic, i) => (
                <tr key={`${d.code}-${i}`}>
                  <td>
                    <code>{d.code}</code>
                  </td>
                  <td>
                    <span className={diagnosticLevelClass(d.level)}>{d.level}</span>
                  </td>
                  <td>{d.message}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
