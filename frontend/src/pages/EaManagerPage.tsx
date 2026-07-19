import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import {
  archiveAllActiveStrategies,
  archiveStrategy,
  getParams,
  importStrategy,
  importStrategyFolder,
  listStrategies,
  parseMq5File,
  parseSetFile,
  previewStrategyFolder,
  refreshAllParamsFromMq5,
  refreshParamsFromMq5,
  restoreStrategy,
  saveParams,
  type FolderImportResult,
  type FolderPreviewResult,
  type ParamRow,
  type Strategy,
} from "../api";
import EaDiagnosticsPanel from "../components/ea/EaDiagnosticsPanel";
import EaFolderImportPanel from "../components/ea/EaFolderImportPanel";
import EaImportPreviewTable from "../components/ea/EaImportPreviewTable";
import EaParamEditor from "../components/ea/EaParamEditor";
import EaRegisteredList from "../components/ea/EaRegisteredList";
import type { FolderPreviewItem } from "../components/ea/types";
import { confidenceBadgeClass, confidenceLabel } from "../components/ea/types";
import { applyParamFieldUpdate, withSuggestedRanges } from "../utils/paramHelpers";

export default function EaManagerPage() {
  const qc = useQueryClient();
  const [showArchived, setShowArchived] = useState(false);
  const { data: allStrategies = [] } = useQuery({
    queryKey: ["strategies"],
    queryFn: () => listStrategies(true),
  });
  const displayedStrategies = showArchived
    ? allStrategies.filter((s) => s.archived)
    : allStrategies.filter((s) => !s.archived);
  const archivedCount = allStrategies.filter((s) => s.archived).length;

  const [folderPath, setFolderPath] = useState("");
  const [folderPreview, setFolderPreview] = useState<FolderPreviewResult | null>(null);
  const [folderResult, setFolderResult] = useState<FolderImportResult | null>(null);
  const [selectedEaPaths, setSelectedEaPaths] = useState<Set<string>>(new Set());
  const [diagnosticItem, setDiagnosticItem] = useState<FolderPreviewItem | null>(null);
  const [eaPath, setEaPath] = useState("");
  const [setPath, setSetPath] = useState("");
  const [mq5Path, setMq5Path] = useState("");
  const [strategyId, setStrategyId] = useState("");
  const [params, setParams] = useState<ParamRow[]>([]);
  const [activeId, setActiveId] = useState("");
  const [message, setMessage] = useState("");
  const [messageIsError, setMessageIsError] = useState(false);
  const [listMessage, setListMessage] = useState("");
  const [listMessageIsError, setListMessageIsError] = useState(false);

  const setOk = (text: string) => {
    setMessage(text);
    setMessageIsError(false);
  };
  const setErr = (text: string) => {
    setMessage(text);
    setMessageIsError(true);
  };

  const applyFolderImportSuccess = (res: FolderImportResult) => {
    setFolderResult(res);
    setFolderPreview((prev) => ({
      folder_path: res.folder_path,
      folder_exists: true,
      recursive: res.recursive,
      total_ex5: res.total_ex5,
      sample_ex5: prev?.sample_ex5 ?? res.results.slice(0, 10).map((r) => r.ea_path),
      items: res.results.map((r) => ({
        ea_path: r.ea_path,
        ea_name: r.ea_name,
        strategy_id: r.strategy_id,
        mq5_path: null,
        set_path: null,
        param_count: r.param_count ?? 0,
        param_source: r.param_source ?? "manual",
        parse_warning: r.parse_warning ?? null,
        confidence: r.confidence,
      })),
      zero_param_count: res.results.filter((r) => (r.param_count ?? 0) === 0).length,
    }));
    if (res.total_ex5 === 0) {
      setErr(
        `Import terminé : 0 .ex5 dans ${res.folder_path}. ` +
          "Testez d'abord le dossier ou choisissez MQL5\\Experts."
      );
    } else {
      const zeroCount = res.results.filter((r) => (r.param_count ?? 0) === 0).length;
      const zeroHint =
        zeroCount > 0
          ? ` — ${zeroCount} EA sans paramètre : utilisez « Rafraîchir tous depuis .mq5 »`
          : "";
      setOk(
        `Import terminé : ${res.results.length} EA traité(s) — ${res.imported} importés, ` +
          `${res.updated} mis à jour, ${res.failed} échec(s)${zeroHint}`
      );
    }
    qc.invalidateQueries({ queryKey: ["strategies"] });
  };

  const prefillIndividualImport = (item: FolderPreviewItem) => {
    setEaPath(item.ea_path);
    setMq5Path(item.mq5_path ?? "");
    setSetPath(item.set_path ?? "");
    setStrategyId(item.strategy_id);
    setDiagnosticItem(null);
    setOk(
      `Champs préremplis pour ${item.ea_name} — vérifiez les chemins puis importez ou parsez le .mq5.`
    );
    window.scrollTo({ top: document.body.scrollHeight, behavior: "smooth" });
  };

  const toggleEaSelection = (eaPath: string) => {
    setSelectedEaPaths((prev) => {
      const next = new Set(prev);
      if (next.has(eaPath)) next.delete(eaPath);
      else next.add(eaPath);
      return next;
    });
  };

  const selectAllPreview = () => {
    if (!folderPreview?.items) return;
    setSelectedEaPaths(new Set(folderPreview.items.map((i) => i.ea_path)));
  };

  const selectOkPreviewOnly = () => {
    if (!folderPreview?.items) return;
    setSelectedEaPaths(
      new Set(
        folderPreview.items
          .filter((i) => i.confidence === "ok" && i.param_count > 0)
          .map((i) => i.ea_path)
      )
    );
  };

  const previewMut = useMutation({
    mutationFn: () => previewStrategyFolder(folderPath, true),
    onMutate: () => setOk("Test du dossier en cours…"),
    onSuccess: (res) => {
      setFolderPreview(res);
      setSelectedEaPaths(new Set((res.items ?? []).map((i) => i.ea_path)));
      if (res.total_ex5 === 0) {
        setErr(
          `Dossier trouvé : ${res.folder_path} — mais 0 fichier .ex5 détecté. ` +
            "Vérifiez que vous pointez vers MQL5\\Experts (pas seulement Terminal)."
        );
      } else {
        const zero = res.zero_param_count ?? 0;
        const zeroHint =
          zero > 0
            ? ` — ${zero} EA sans paramètre détecté (voir aperçu ci-dessous)`
            : "";
        setOk(
          `${res.total_ex5} fichier(s) .ex5 trouvé(s) dans ${res.folder_path}${zeroHint}`
        );
      }
    },
    onError: (e) => setErr((e as Error).message),
  });

  const folderMut = useMutation({
    mutationFn: (selection?: { eaPaths?: string[] }) =>
      importStrategyFolder(folderPath, true, {
        eaPaths: selection?.eaPaths,
      }),
    onMutate: () => setOk("Scan et import en cours… cela peut prendre une minute."),
    onSuccess: applyFolderImportSuccess,
    onError: (e) => setErr((e as Error).message),
  });

  const archiveMut = useMutation({
    mutationFn: (id: string) => archiveStrategy(id),
    onSuccess: (res) => {
      setListMessage(`EA « ${res.id} » archivé.`);
      setListMessageIsError(false);
      setOk(`EA « ${res.id} » retiré de la liste active (archivé).`);
      if (activeId === res.id) setActiveId("");
      qc.invalidateQueries({ queryKey: ["strategies"] });
    },
    onError: (e) => {
      setListMessage((e as Error).message);
      setListMessageIsError(true);
      setErr((e as Error).message);
    },
  });

  const archiveAllMut = useMutation({
    mutationFn: () => archiveAllActiveStrategies(),
    onSuccess: (res) => {
      const failHint = res.failed > 0 ? ` — ${res.failed} échec(s)` : "";
      setListMessage(`${res.archived_count} EA archivé(s) — liste active vide.${failHint}`);
      setListMessageIsError(false);
      setOk(`${res.archived_count} EA archivés — vous pouvez réimporter un dossier.`);
      setActiveId("");
      qc.invalidateQueries({ queryKey: ["strategies"] });
    },
    onError: (e) => {
      setListMessage((e as Error).message);
      setListMessageIsError(true);
      setErr((e as Error).message);
    },
  });

  const restoreMut = useMutation({
    mutationFn: (id: string) => restoreStrategy(id),
    onSuccess: (res) => {
      setListMessage(`EA « ${res.id} » restauré.`);
      setListMessageIsError(false);
      setOk(`EA « ${res.id} » restauré dans la liste active.`);
      qc.invalidateQueries({ queryKey: ["strategies"] });
    },
    onError: (e) => {
      setListMessage((e as Error).message);
      setListMessageIsError(true);
      setErr((e as Error).message);
    },
  });

  const refreshAllMq5Mut = useMutation({
    mutationFn: () => refreshAllParamsFromMq5(),
    onMutate: () => setOk("Rafraîchissement global depuis .mq5 en cours…"),
    onSuccess: (res) => {
      setOk(
        `Rafraîchissement terminé : ${res.refreshed} mis à jour, ` +
          `${res.skipped} ignorés, ${res.failed} échec(s) ` +
          `(${res.mq5_files_indexed} .mq5 indexés)`
      );
      qc.invalidateQueries({ queryKey: ["strategies"] });
    },
    onError: (e) => setErr((e as Error).message),
  });

  const importMut = useMutation({
    mutationFn: () =>
      importStrategy({
        ea_path: eaPath || undefined,
        set_path: setPath || undefined,
        mq5_path: mq5Path || undefined,
        strategy_id: strategyId || undefined,
        parameters: params.length ? params : undefined,
      }),
    onSuccess: (res) => {
      setActiveId(res.strategy_id);
      setParams(res.parameters || []);
      setOk(`Importé : ${res.strategy_id} (${res.param_count} paramètres)`);
      qc.invalidateQueries({ queryKey: ["strategies"] });
    },
    onError: (e) => setErr((e as Error).message),
  });

  const parseSetMut = useMutation({
    mutationFn: () => parseSetFile(setPath),
    onSuccess: (res) => {
      setParams(res.parameters);
      setOk(`Fichier .set : ${res.count} paramètres chargés`);
    },
    onError: (e) => setErr((e as Error).message),
  });

  const parseMq5Mut = useMutation({
    mutationFn: (path?: string) => parseMq5File(path ?? mq5Path),
    onSuccess: (res) => {
      setParams(res.parameters);
      setOk(`Fichier .mq5 : ${res.count} inputs détectés`);
    },
    onError: (e) => setErr((e as Error).message),
  });

  const refreshMq5Mut = useMutation({
    mutationFn: (args?: { id?: string; mq5?: string }) =>
      refreshParamsFromMq5(
        args?.id ?? activeId,
        (args?.mq5 ?? mq5Path) || undefined
      ),
    onSuccess: (res) => {
      setParams(res.parameters);
      const extra =
        res.unmatched.length > 0
          ? ` — ${res.unmatched.length} paramètre(s) YAML absent(s) du .mq5`
          : "";
      setOk(
        `${res.param_count} paramètres rechargés depuis .mq5` +
          ` (${res.enum_count} enum${res.enum_count !== 1 ? "s" : ""})${extra}`
      );
      qc.invalidateQueries({ queryKey: ["strategies"] });
    },
    onError: (e) => setErr((e as Error).message),
  });

  const loadStrategy = async (s: Strategy) => {
    setActiveId(s.id);
    if (s.ea_path) {
      setEaPath(s.ea_path);
      const mq5Guess = s.ea_path.replace(/\.ex5$/i, ".mq5");
      if (mq5Guess !== s.ea_path) {
        setMq5Path(mq5Guess);
      }
    }
    try {
      const loaded = await getParams(s.id);
      setParams(loaded.map(withSuggestedRanges));
      setOk(`Paramètres chargés pour ${s.id} (${loaded.length})`);
    } catch (e) {
      setErr((e as Error).message);
    }
  };

  const saveMut = useMutation({
    mutationFn: ({ id, list }: { id: string; list: ParamRow[] }) => saveParams(id, list),
    onSuccess: async (data, { id }) => {
      const reloaded = await getParams(id);
      setParams(reloaded);
      const cfgPath =
        data && typeof data === "object" && "config_path" in data
          ? String((data as { config_path?: string }).config_path)
          : "";
      setOk(
        `Paramètres sauvegardés pour ${id} (${reloaded.length} entrées)` +
          (cfgPath ? ` → ${cfgPath}` : "")
      );
      qc.invalidateQueries({ queryKey: ["strategies"] });
      qc.invalidateQueries({ queryKey: ["params", id] });
    },
    onError: (e) => setErr((e as Error).message),
  });

  const handleSaveParams = () => {
    if (!activeId) {
      setErr("Sélectionnez d'abord une stratégie à enregistrer.");
      return;
    }
    if (!params.length) {
      setErr("Aucun paramètre à enregistrer.");
      return;
    }
    saveMut.mutate({ id: activeId, list: params });
  };

  const updateParam = (idx: number, field: keyof ParamRow, value: unknown) => {
    setParams((prev) =>
      prev.map((p, i) => {
        if (i !== idx) return p;
        const next = applyParamFieldUpdate(p, field, value);
        if (field === "type" && value === "enum" && !(next.options?.length ?? 0)) {
          next.source_type = "enum";
          setErr(
            `« ${next.name} » : type enum sans liste — utilisez « Recharger depuis .mq5 ».`
          );
        }
        return next;
      })
    );
  };

  const addParam = () => {
    setParams((prev) => [
      ...prev,
      {
        name: `Param${prev.length + 1}`,
        type: "float",
        value: 1,
        start: 0,
        step: 1,
        stop: 10,
        optimize: true,
      },
    ]);
  };

  const busy =
    previewMut.isPending || folderMut.isPending || refreshAllMq5Mut.isPending;

  return (
    <div>
      <header className="page-header">
        <h2 className="page-title">Gestion EA</h2>
        <p className="page-lead">
          Importez des Expert Advisors depuis un dossier MT5 ou fichier individuel, puis gérez les
          paramètres avec diagnostics de parsing.
        </p>
      </header>

      <EaFolderImportPanel
        folderPath={folderPath}
        busy={busy}
        message={message}
        messageIsError={messageIsError}
        onFolderPathChange={setFolderPath}
        onPreview={() => previewMut.mutate()}
        onImport={() => folderMut.mutate(undefined)}
        onRefreshAllMq5={() => refreshAllMq5Mut.mutate()}
        refreshAllPending={refreshAllMq5Mut.isPending}
      />

      {folderPreview && (
        <div className="card">
          <h3>Aperçu du dossier</h3>
          <p>
            <strong>{folderPreview.total_ex5}</strong> fichier(s) <code>.ex5</code>
            {(folderPreview.zero_param_count ?? 0) > 0 && (
              <span className="badge badge-failed" style={{ marginLeft: "0.5rem" }}>
                {folderPreview.zero_param_count} sans param
              </span>
            )}
          </p>
          <p className="muted" style={{ wordBreak: "break-all" }}>
            {folderPreview.folder_path}
          </p>
          {folderPreview.items && folderPreview.items.length > 0 ? (
            <EaImportPreviewTable
              items={folderPreview.items}
              selectedEaPaths={selectedEaPaths}
              onToggle={toggleEaSelection}
              onSelectAll={selectAllPreview}
              onSelectOkOnly={selectOkPreviewOnly}
              onImportSelected={() =>
                folderMut.mutate({ eaPaths: Array.from(selectedEaPaths) })
              }
              importPending={folderMut.isPending}
              onSelectDiagnostics={setDiagnosticItem}
              onUseForIndividualImport={prefillIndividualImport}
            />
          ) : (
            folderPreview.sample_ex5.length > 0 && (
              <>
                <p className="muted">Exemples :</p>
                <ul className="sample-list">
                  {folderPreview.sample_ex5.map((p) => (
                    <li key={p} title={p}>
                      {p}
                    </li>
                  ))}
                </ul>
              </>
            )
          )}
        </div>
      )}

      <EaDiagnosticsPanel
        item={diagnosticItem}
        onClose={() => setDiagnosticItem(null)}
        onUseForIndividualImport={prefillIndividualImport}
        onParseMq5={(path) => {
          setMq5Path(path);
          parseMq5Mut.mutate(path);
        }}
      />

      {folderResult && (
        <div className="card">
          <h3>Résultat import ({folderResult.total_ex5} EA)</h3>
          {folderResult.results.length === 0 ? (
            <p className="muted">Aucun EA importé — le dossier ne contient pas de .ex5.</p>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>EA</th>
                    <th>ID stratégie</th>
                    <th>Params</th>
                    <th>Source</th>
                    <th>Qualité</th>
                    <th>Statut</th>
                  </tr>
                </thead>
                <tbody>
                  {folderResult.results.map((r) => (
                    <tr key={r.ea_path}>
                      <td title={r.ea_path}>{r.ea_name}</td>
                      <td>{r.strategy_id}</td>
                      <td>
                        {(r.param_count ?? 0) === 0 ? (
                          <span className="badge badge-failed">0 param</span>
                        ) : (
                          r.param_count
                        )}
                      </td>
                      <td>{r.param_source ?? "—"}</td>
                      <td>
                        <span className={confidenceBadgeClass(r.confidence)}>
                          {confidenceLabel(r.confidence)}
                        </span>
                      </td>
                      <td>
                        <span
                          className={
                            r.status === "failed" ? "badge badge-failed" : "badge badge-completed"
                          }
                        >
                          {r.status}
                        </span>
                        {r.error ? (
                          <span
                            className="error"
                            style={{
                              display: "block",
                              marginTop: 4,
                              padding: 0,
                              border: 0,
                              background: "none",
                            }}
                          >
                            {r.error}
                          </span>
                        ) : null}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      <div className="card">
        <h2>Import EA individuel</h2>
        <p className="muted">
          Ou collez le chemin d&apos;un fichier <code>.ex5</code> seul.
        </p>
        <div className="grid">
          <div className="span2">
            <label>Chemin EA (.ex5)</label>
            <input
              value={eaPath}
              onChange={(e) => setEaPath(e.target.value)}
              placeholder="C:\...\MQL5\Experts\MonEA.ex5"
            />
          </div>
          <div>
            <label>ID stratégie (optionnel)</label>
            <input
              value={strategyId}
              onChange={(e) => setStrategyId(e.target.value)}
              placeholder="mon_ea"
            />
          </div>
          <div className="span2">
            <label>Chemin .set (optionnel)</label>
            <input
              value={setPath}
              onChange={(e) => setSetPath(e.target.value)}
              placeholder="C:\...\MonEA.set"
            />
          </div>
          <div className="span2">
            <label>Chemin .mq5 (optionnel)</label>
            <input
              value={mq5Path}
              onChange={(e) => setMq5Path(e.target.value)}
              placeholder="C:\...\MonEA.mq5"
            />
          </div>
        </div>
        <div className="btn-row">
          <button type="button" onClick={() => parseSetMut.mutate()} disabled={!setPath}>
            Importer .set
          </button>
          <button type="button" onClick={() => parseMq5Mut.mutate(undefined)} disabled={!mq5Path}>
            Parser .mq5
          </button>
          <button
            type="button"
            className="secondary"
            onClick={() => refreshMq5Mut.mutate({})}
            disabled={!activeId || refreshMq5Mut.isPending}
            title="Met à jour config.yaml depuis le .mq5 (enums + options)"
          >
            {refreshMq5Mut.isPending ? "Rechargement…" : "Réparer depuis .mq5"}
          </button>
          <button type="button" onClick={() => importMut.mutate()} disabled={!eaPath && !mq5Path}>
            Importer / mettre à jour EA
          </button>
        </div>
      </div>

      <EaParamEditor
        params={params}
        activeId={activeId}
        mq5Path={mq5Path}
        message={message}
        messageIsError={messageIsError}
        savePending={saveMut.isPending}
        refreshPending={refreshMq5Mut.isPending}
        onUpdateParam={updateParam}
        onSave={handleSaveParams}
        onRefreshMq5={() => refreshMq5Mut.mutate({})}
        onAddParam={addParam}
      />

      <EaRegisteredList
        strategies={displayedStrategies}
        archivedCount={archivedCount}
        showArchived={showArchived}
        onToggleShowArchived={() => setShowArchived((v) => !v)}
        activeId={activeId}
        onSelect={(id) => {
          const s = allStrategies.find((x) => x.id === id);
          if (s) void loadStrategy(s);
        }}
        onRefreshMq5={(id) => refreshMq5Mut.mutate({ id })}
        onArchive={(id) => archiveMut.mutate(id)}
        onRestore={(id) => restoreMut.mutate(id)}
        onArchiveAll={() => archiveAllMut.mutate()}
        refreshPending={refreshMq5Mut.isPending}
        archivePending={archiveMut.isPending || restoreMut.isPending}
        archiveAllPending={archiveAllMut.isPending}
        listMessage={listMessage}
        listMessageIsError={listMessageIsError}
      />
    </div>
  );
}
