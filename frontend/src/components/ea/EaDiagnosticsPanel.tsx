import type { EaDiagnostic, FolderPreviewItem } from "./types";
import { confidenceBadgeClass, confidenceLabel } from "./types";

type Props = {
  item: FolderPreviewItem | null;
  onClose: () => void;
  onUseForIndividualImport?: (item: FolderPreviewItem) => void;
  onParseMq5?: (mq5Path: string) => void;
};

function diagnosticLevelClass(level: string): string {
  if (level === "error") return "badge badge-failed";
  if (level === "warning") return "badge badge-pending";
  return "badge";
}

function suggestedActions(item: FolderPreviewItem): string[] {
  const actions: string[] = [];
  if (!item.mq5_path) {
    actions.push("MQ5 introuvable — indiquez manuellement le chemin .mq5 ou placez-le à côté du .ex5.");
  } else {
    actions.push(`MQ5 trouvé : ${item.mq5_path}`);
  }
  if (item.param_count === 0) {
    if (!item.mq5_path) {
      actions.push("0 paramètre — cause probable : pas de .mq5 ni de .set détecté.");
    } else if ((item.includes_missing_count ?? 0) > 0) {
      actions.push(
        "0 paramètre — cause probable : includes .mqh manquants dans l'arborescence MQL5."
      );
    } else {
      actions.push("0 paramètre — essayez « Parser ce MQ5 » ou « Réparer depuis .mq5 » après import.");
    }
  }
  if (item.parse_warning) {
    actions.push(`Avertissement parsing : ${item.parse_warning}`);
  }
  if (item.confidence === "error") {
    actions.push("Qualité erreur — vérifiez le diagnostic ci-dessous avant d'importer.");
  }
  return actions;
}

export default function EaDiagnosticsPanel({
  item,
  onClose,
  onUseForIndividualImport,
  onParseMq5,
}: Props) {
  if (!item) return null;
  const diagnostics = item.diagnostics ?? [];
  const suggestions = suggestedActions(item);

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
        {" · "}
        {item.param_count === 0 ? (
          <span className="badge badge-failed">0 param</span>
        ) : (
          <span>{item.param_count} param(s)</span>
        )}
      </p>
      <p className="muted" style={{ wordBreak: "break-all" }}>
        {item.ea_path}
      </p>
      <ul className="muted" style={{ fontSize: "0.9rem" }}>
        <li>
          MQ5 :{" "}
          {item.mq5_path ? (
            <span title={item.mq5_path}>{item.mq5_path}</span>
          ) : (
            <span className="badge badge-failed">introuvable</span>
          )}
        </li>
        <li>SET : {item.set_path ?? "—"}</li>
        <li>Source params : {item.param_source}</li>
        <li>Parser : {item.parser_mode ?? "—"}</li>
        <li>Includes manquants : {item.includes_missing_count ?? 0}</li>
      </ul>
      {suggestions.length > 0 && (
        <div style={{ marginBottom: "1rem" }}>
          <strong>Actions suggérées</strong>
          <ul className="muted" style={{ fontSize: "0.9rem", marginTop: "0.35rem" }}>
            {suggestions.map((s, i) => (
              <li key={i}>{s}</li>
            ))}
          </ul>
        </div>
      )}
      <div className="btn-row" style={{ marginBottom: "1rem" }}>
        {onUseForIndividualImport ? (
          <button type="button" onClick={() => onUseForIndividualImport(item)}>
            Utiliser en import individuel
          </button>
        ) : null}
        {onParseMq5 && item.mq5_path ? (
          <button type="button" className="secondary" onClick={() => onParseMq5(item.mq5_path!)}>
            Parser ce MQ5
          </button>
        ) : null}
      </div>
      {diagnostics.length === 0 ? (
        <p className="muted">Aucun diagnostic détaillé — parsing considéré sain.</p>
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
