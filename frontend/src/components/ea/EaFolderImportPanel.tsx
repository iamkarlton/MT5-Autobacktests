type Props = {
  folderPath: string;
  busy: boolean;
  message: string;
  messageIsError: boolean;
  onFolderPathChange: (value: string) => void;
  onPreview: () => void;
  onImport: () => void;
  onRefreshAllMq5: () => void;
  refreshAllPending: boolean;
};

export default function EaFolderImportPanel({
  folderPath,
  busy,
  message,
  messageIsError,
  onFolderPathChange,
  onPreview,
  onImport,
  onRefreshAllMq5,
  refreshAllPending,
}: Props) {
  return (
    <div className="card">
      <h2>Importer un dossier EA</h2>
      <p className="muted">
        Collez le chemin du dossier <code>MQL5\Experts</code> de votre installation MT5.
        Le scan est récursif. Paramètres : <code>.mq5</code> (enums) puis fusion des
        valeurs <code>.set</code> si présent.
      </p>
      <label>Chemin du dossier</label>
      <input
        value={folderPath}
        onChange={(e) => onFolderPathChange(e.target.value)}
        placeholder="C:\Users\...\Terminal\...\MQL5\Experts"
      />
      <div className="btn-row">
        <button
          type="button"
          className="secondary"
          onClick={onPreview}
          disabled={!folderPath.trim() || busy}
        >
          Tester le dossier
        </button>
        <button type="button" onClick={onImport} disabled={!folderPath.trim() || busy}>
          Scanner et importer tous les EA
        </button>
        <button
          type="button"
          className="secondary"
          onClick={onRefreshAllMq5}
          disabled={refreshAllPending}
        >
          {refreshAllPending ? "Rafraîchissement…" : "Rafraîchir tous depuis .mq5"}
        </button>
      </div>
      {message ? (
        <p className={messageIsError ? "error" : "success-msg"} style={{ marginTop: "1rem" }}>
          {message}
        </p>
      ) : null}
    </div>
  );
}
