import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { listTestsLibrary, type TestLibraryItem } from "../api";
import { queryKeys } from "../queryKeys";
import { useFavorites } from "../hooks/useFavorites";
import HelpTooltip from "../components/guided/HelpTooltip";
import { outcomeBadgeClass, outcomeLabel, phaseBadgeClass, phaseLabel, verdictBadgeClass } from "../phaseBadge";

export default function RunsLibraryPage() {
  const [q, setQ] = useState("");
  const [debouncedQ, setDebouncedQ] = useState("");
  const [favoritesOnly, setFavoritesOnly] = useState(false);
  const [verdictFilter, setVerdictFilter] = useState("");
  const [editingNote, setEditingNote] = useState<string | null>(null);
  const [noteDraft, setNoteDraft] = useState("");
  const { saveNote, toggleFavorite } = useFavorites();

  useEffect(() => {
    const id = window.setTimeout(() => setDebouncedQ(q), 300);
    return () => window.clearTimeout(id);
  }, [q]);

  const { data: runs = [], isLoading } = useQuery({
    queryKey: queryKeys.testsLibrary(favoritesOnly, verdictFilter, debouncedQ),
    queryFn: () =>
      listTestsLibrary({
        favorites_only: favoritesOnly,
        verdict: verdictFilter || undefined,
        q: debouncedQ || undefined,
      }),
    refetchInterval: 5000,
  });

  const fmtScore = (v: unknown) => {
    const n = Number(v);
    if (!Number.isFinite(n)) return "—";
    return n.toLocaleString("fr-FR", { maximumFractionDigits: 2 });
  };

  return (
    <div>
      <header className="page-header">
        <h2 className="page-title">Bibliothèque de runs</h2>
        <p className="page-lead">
          Retrouvez vos tests, marquez les favoris et ouvrez le détail complet en un clic.
        </p>
      </header>

      <div className="card library-filters">
        <input
          type="search"
          placeholder="Rechercher (run, EA, symbole, note…)"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          className="library-search"
        />
        <label className="analytics-checkbox">
          <input
            type="checkbox"
            checked={favoritesOnly}
            onChange={(e) => setFavoritesOnly(e.target.checked)}
          />
          Favoris seulement
        </label>
        <select value={verdictFilter} onChange={(e) => setVerdictFilter(e.target.value)}>
          <option value="">Tous les verdicts</option>
          <option value="PASS">Validés démo</option>
          <option value="FAIL">Non retenus</option>
          <option value="INCONCLUSIVE">Incomplets</option>
        </select>
      </div>

      <div className="card">
        {isLoading ? (
          <p className="muted">Chargement…</p>
        ) : runs.length === 0 ? (
          <p className="empty-state">Aucun run ne correspond aux filtres.</p>
        ) : (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th aria-label="Favori" />
                  <th>Run</th>
                  <th>EA / Marché</th>
                  <th>Décision</th>
                  <th>
                    Score WFA <HelpTooltip term="wfa_score" />
                  </th>
                  <th>Phase</th>
                  <th>Note</th>
                </tr>
              </thead>
              <tbody>
                {runs.map((t: TestLibraryItem) => (
                  <tr key={t.run_id}>
                    <td>
                      <button
                        type="button"
                        className={`favorite-btn${t.favorite ? " active" : ""}`}
                        onClick={() => toggleFavorite(t.run_id)}
                        aria-label="Favori"
                      >
                        ★
                      </button>
                    </td>
                    <td>
                      <Link to={`/tests/${t.run_id}`}>{t.run_id}</Link>
                    </td>
                    <td>
                      {String(t.ea ?? "—")}
                      <br />
                      <span className="muted">
                        {String(t.symbol ?? "")} {String(t.timeframe ?? "")}
                      </span>
                    </td>
                    <td>
                      {t.verdict ? (
                        <span className={verdictBadgeClass(String(t.verdict))} title={String(t.verdict)}>
                          {t.decision_plain_fr ?? t.verdict}
                        </span>
                      ) : (
                        "—"
                      )}
                    </td>
                    <td>{fmtScore(t.final_wfa_score)}</td>
                    <td>
                      <span className={phaseBadgeClass(t.phase)}>{phaseLabel(t.phase)}</span>
                      {t.phase === "done" && t.degraded ? (
                        <span
                          className={outcomeBadgeClass(t.outcome)}
                          style={{ marginLeft: "0.35rem" }}
                          title="Run dégradé"
                        >
                          {outcomeLabel(t.outcome)}
                        </span>
                      ) : null}
                    </td>
                    <td>
                      {editingNote === t.run_id ? (
                        <input
                          value={noteDraft}
                          onChange={(e) => setNoteDraft(e.target.value)}
                          onBlur={() => {
                            saveNote(t.run_id, noteDraft);
                            setEditingNote(null);
                          }}
                          onKeyDown={(e) => {
                            if (e.key === "Enter") {
                              saveNote(t.run_id, noteDraft);
                              setEditingNote(null);
                            }
                          }}
                          autoFocus
                          className="note-input"
                        />
                      ) : (
                        <button
                          type="button"
                          className="note-btn"
                          onClick={() => {
                            setEditingNote(t.run_id);
                            setNoteDraft(t.note ?? "");
                          }}
                        >
                          {t.note || "Ajouter une note…"}
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
