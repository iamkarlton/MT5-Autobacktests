import { useState } from "react";
import { Link } from "react-router-dom";
import type { Strategy } from "../../api";

type Props = {
  strategies: Strategy[];
  archivedCount: number;
  showArchived: boolean;
  onToggleShowArchived: () => void;
  activeId: string;
  onSelect: (id: string) => void;
  onRefreshMq5: (id: string) => void;
  onArchive: (id: string) => void;
  onRestore: (id: string) => void;
  onArchiveAll: () => void;
  refreshPending: boolean;
  archivePending: boolean;
  archiveAllPending: boolean;
  listMessage?: string;
  listMessageIsError?: boolean;
};

export default function EaRegisteredList({
  strategies,
  archivedCount,
  showArchived,
  onToggleShowArchived,
  activeId,
  onSelect,
  onRefreshMq5,
  onArchive,
  onRestore,
  onArchiveAll,
  refreshPending,
  archivePending,
  archiveAllPending,
  listMessage,
  listMessageIsError,
}: Props) {
  const activeCount = strategies.length;
  const [confirmArchiveAll, setConfirmArchiveAll] = useState(false);

  const handleArchive = (s: Strategy) => {
    if (
      window.confirm(
        `Archiver « ${s.id} » ?\n\n` +
          "L'EA disparaît de la liste active mais reste sur disque " +
          "(config + fichiers MT5). Vous pourrez le restaurer via « Voir archivés »."
      )
    ) {
      onArchive(s.id);
    }
  };

  const handleArchiveAll = () => {
    onArchiveAll();
    setConfirmArchiveAll(false);
  };

  return (
    <div className="card">
      <div className="ea-list-header">
        <h3>
          {showArchived ? "EA archivés" : "Stratégies actives"} ({activeCount})
        </h3>
        <div className="ea-list-header-actions">
          {!showArchived && activeCount > 0 ? (
            confirmArchiveAll ? (
              <>
                <span className="muted ea-archive-all-prompt">
                  Archiver les {activeCount} EA actifs ?
                </span>
                <button
                  type="button"
                  onClick={handleArchiveAll}
                  disabled={archiveAllPending || archivePending}
                >
                  {archiveAllPending ? "Archivage…" : "Confirmer"}
                </button>
                <button
                  type="button"
                  className="secondary"
                  onClick={() => setConfirmArchiveAll(false)}
                  disabled={archiveAllPending}
                >
                  Annuler
                </button>
              </>
            ) : (
              <button
                type="button"
                className="secondary"
                onClick={() => setConfirmArchiveAll(true)}
                disabled={archiveAllPending || archivePending}
              >
                Vider la liste active
              </button>
            )
          ) : null}
          <button type="button" className="secondary" onClick={onToggleShowArchived}>
            {showArchived ? "Masquer archivés" : `Voir archivés (${archivedCount})`}
          </button>
        </div>
      </div>

      {listMessage ? (
        <p className={listMessageIsError ? "error" : "success-msg"} style={{ marginTop: 0 }}>
          {listMessage}
        </p>
      ) : null}

      {!showArchived && (
        <p className="muted ea-archive-hint">
          Pour archiver un EA : bouton <strong>Archiver</strong> sur la ligne, ou{" "}
          <strong>Vider la liste active</strong> pour tout masquer d’un coup — réversible via «
          Voir archivés ».
        </p>
      )}

      {strategies.length === 0 ? (
        <p className="muted">
          {showArchived
            ? "Aucune stratégie archivée."
            : "Aucune stratégie active — importez un dossier EA pour recommencer."}
        </p>
      ) : (
        <div className="ea-strategy-list">
          {strategies.map((s) => (
            <article
              key={s.id}
              className={`ea-strategy-row${activeId === s.id ? " is-active" : ""}`}
            >
              <div className="ea-strategy-main">
                <div className="ea-strategy-id">{s.id}</div>
                <div className="ea-strategy-name" title={s.ea_path ?? undefined}>
                  {s.ea_name ?? "—"}
                </div>
              </div>

              <div className="ea-strategy-stats">
                <div className="ea-strategy-stat">
                  <span className="ea-strategy-stat-label">Params</span>
                  {(s.param_count ?? 0) === 0 ? (
                    <span className="badge badge-failed">0</span>
                  ) : (
                    <span>{s.param_count}</span>
                  )}
                </div>
                <div className="ea-strategy-stat">
                  <span className="ea-strategy-stat-label">Statut</span>
                  {s.archived ? (
                    <span className="badge badge-pending">archivé</span>
                  ) : (
                    <span className="badge badge-completed">actif</span>
                  )}
                </div>
              </div>

              <div className="ea-strategy-actions">
                {!s.archived ? (
                  <>
                    <button
                      type="button"
                      className="secondary"
                      onClick={() => onSelect(s.id)}
                    >
                      Paramètres
                    </button>
                    <button
                      type="button"
                      className="secondary"
                      onClick={() => onRefreshMq5(s.id)}
                      disabled={refreshPending}
                      title="Recharger les inputs depuis le fichier .mq5"
                    >
                      Réparer .mq5
                    </button>
                    <Link
                      className="ea-strategy-link"
                      to={`/tests/new?ea=${encodeURIComponent(s.id)}`}
                    >
                      Nouveau test
                    </Link>
                    <button
                      type="button"
                      className="secondary ea-strategy-archive-btn"
                      onClick={() => handleArchive(s)}
                      disabled={archivePending || archiveAllPending}
                      title="Masquer de la liste active sans supprimer les fichiers"
                    >
                      Archiver
                    </button>
                  </>
                ) : (
                  <button
                    type="button"
                    onClick={() => onRestore(s.id)}
                    disabled={archivePending || archiveAllPending}
                  >
                    Restaurer
                  </button>
                )}
              </div>
            </article>
          ))}
        </div>
      )}
    </div>
  );
}
