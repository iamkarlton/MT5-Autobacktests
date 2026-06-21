import { Link } from "react-router-dom";
import type { Strategy } from "../../api";

type Props = {
  strategies: Strategy[];
  activeId: string;
  onSelect: (id: string) => void;
  onRefreshMq5: (id: string) => void;
  refreshPending: boolean;
};

export default function EaRegisteredList({
  strategies,
  activeId,
  onSelect,
  onRefreshMq5,
  refreshPending,
}: Props) {
  if (strategies.length === 0) {
    return (
      <div className="card">
        <h3>Stratégies enregistrées</h3>
        <p className="muted">Aucune stratégie importée pour le moment.</p>
      </div>
    );
  }

  return (
    <div className="card">
      <h3>Stratégies enregistrées ({strategies.length})</h3>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>ID</th>
              <th>EA</th>
              <th>Params</th>
              <th>Actions</th>
            </tr>
          </thead>
          <tbody>
            {strategies.map((s) => (
              <tr key={s.id} className={activeId === s.id ? "row-active" : undefined}>
                <td>{s.id}</td>
                <td title={s.ea_path ?? undefined}>{s.ea_name ?? "—"}</td>
                <td>{s.param_count}</td>
                <td>
                  <div className="btn-row" style={{ margin: 0 }}>
                    <button type="button" className="secondary" onClick={() => onSelect(s.id)}>
                      Ouvrir paramètres
                    </button>
                    <button
                      type="button"
                      className="secondary"
                      onClick={() => onRefreshMq5(s.id)}
                      disabled={refreshPending}
                    >
                      Réparer depuis .mq5
                    </button>
                    <Link to={`/tests/new?ea=${encodeURIComponent(s.id)}`}>Nouveau test</Link>
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
