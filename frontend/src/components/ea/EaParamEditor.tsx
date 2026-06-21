import type { ParamRow } from "../../api";
import ParamPreviewPanel from "../ParamPreviewPanel";
import ParamValueEditor from "../ParamValueEditor";
import { isNumericParam } from "../../utils/paramHelpers";

type Props = {
  params: ParamRow[];
  activeId: string;
  mq5Path: string;
  message: string;
  messageIsError: boolean;
  savePending: boolean;
  refreshPending: boolean;
  onUpdateParam: (index: number, field: keyof ParamRow, value: unknown) => void;
  onSave: () => void;
  onRefreshMq5: () => void;
  onAddParam: () => void;
};

export default function EaParamEditor({
  params,
  activeId,
  mq5Path,
  message,
  messageIsError,
  savePending,
  refreshPending,
  onUpdateParam,
  onSave,
  onRefreshMq5,
  onAddParam,
}: Props) {
  if (params.length === 0) return null;

  return (
    <div className="card">
      <h3>Paramètres ({params.length})</h3>
      {activeId && (
        <p>
          Stratégie active : <strong>{activeId}</strong>
        </p>
      )}
      {message ? (
        <p className={messageIsError ? "error" : "success-msg"} style={{ marginBottom: "0.75rem" }}>
          {message}
        </p>
      ) : null}
      <ParamPreviewPanel params={params} hasMq5Hint={!!mq5Path} />
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Optimiser</th>
              <th>Nom</th>
              <th>Type</th>
              <th>Valeur</th>
              <th>Start</th>
              <th>Step</th>
              <th>Stop</th>
            </tr>
          </thead>
          <tbody>
            {params.map((p, i) => (
              <tr key={`${p.name}-${i}`}>
                <td>
                  <input
                    type="checkbox"
                    checked={p.optimize}
                    disabled={!isNumericParam(p)}
                    onChange={(e) => onUpdateParam(i, "optimize", e.target.checked)}
                  />
                </td>
                <td>
                  <input
                    value={p.name}
                    onChange={(e) => onUpdateParam(i, "name", e.target.value)}
                  />
                </td>
                <td>
                  <select
                    value={p.type}
                    onChange={(e) => onUpdateParam(i, "type", e.target.value)}
                  >
                    <option value="int">int</option>
                    <option value="float">float</option>
                    <option value="bool">bool</option>
                    <option value="string">string</option>
                    <option value="enum">enum</option>
                  </select>
                </td>
                <td>
                  <ParamValueEditor param={p} onChange={(v) => onUpdateParam(i, "value", v)} />
                </td>
                <td>
                  {isNumericParam(p) ? (
                    <input
                      value={String(p.start ?? "")}
                      onChange={(e) => onUpdateParam(i, "start", e.target.value)}
                    />
                  ) : (
                    "—"
                  )}
                </td>
                <td>
                  {isNumericParam(p) ? (
                    <input
                      value={String(p.step ?? "")}
                      onChange={(e) => onUpdateParam(i, "step", e.target.value)}
                    />
                  ) : (
                    "—"
                  )}
                </td>
                <td>
                  {isNumericParam(p) ? (
                    <input
                      value={String(p.stop ?? "")}
                      onChange={(e) => onUpdateParam(i, "stop", e.target.value)}
                    />
                  ) : (
                    "—"
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {activeId && (
        <div className="btn-row">
          <button type="button" onClick={onSave} disabled={savePending}>
            {savePending ? "Enregistrement…" : "Sauvegarder paramètres"}
          </button>
          <button
            type="button"
            className="secondary"
            onClick={onRefreshMq5}
            disabled={!mq5Path || refreshPending}
          >
            {refreshPending ? "Rechargement…" : "Recharger depuis .mq5"}
          </button>
          <button type="button" className="secondary" onClick={onAddParam}>
            + paramètre
          </button>
        </div>
      )}
    </div>
  );
}
