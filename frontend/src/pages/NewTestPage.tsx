import { useMutation, useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import {
  createBatchTest,
  getPairsUniverse,
  getParams,
  getRunnerInstances,
  listStrategies,
  savePairsUniverseYaml,
  type BatchTarget,
  type ParamRow,
} from "../api";
import ParamPreviewPanel from "../components/ParamPreviewPanel";
import ParamValueEditor from "../components/ParamValueEditor";
import WfaTimelinePreview from "../components/WfaTimelinePreview";
import { useTargetPresets } from "../hooks/useTargetPresets";
import { phaseLabel } from "../phaseBadge";
import { applyParamFieldUpdate, isNumericParam, withSuggestedRanges } from "../utils/paramHelpers";
import { prepareParamsForSubmit } from "../utils/prepareParamsForSubmit";
import {
  defaultSelection,
  selectionFromStored,
  selectionFromTargets,
  selectionToStored,
  targetKey,
  type TargetSelectionState,
} from "../utils/targetSelection";

export default function NewTestPage() {
  const nav = useNavigate();
  const { data: strategies = [] } = useQuery({
    queryKey: ["strategies"],
    queryFn: () => listStrategies(),
  });
  const [ea, setEa] = useState("");
  const [startDate, setStartDate] = useState("2024-01-01");
  const [endDate, setEndDate] = useState("2025-01-01");
  const [topPct, setTopPct] = useState(1);
  const [wfaPct, setWfaPct] = useState(30);
  const [wfaTrainDays, setWfaTrainDays] = useState(30);
  const [wfaTestDays, setWfaTestDays] = useState(30);
  const [pipelineMode, setPipelineMode] = useState<"fast_ohlc" | "tick_real_direct">("fast_ohlc");
  const [mt5TimeoutHours, setMt5TimeoutHours] = useState(2);
  const [batchLabel, setBatchLabel] = useState("");
  const [params, setParams] = useState<ParamRow[]>([]);
  const [paramsDirty, setParamsDirty] = useState(false);
  const hydratedEa = useRef<string | null>(null);
  const selectionHydratedEa = useRef<string | null>(null);
  const skipSaveSelection = useRef(false);

  const [universeSymbols, setUniverseSymbols] = useState<string[]>(["EURUSD"]);
  const [universeTimeframes, setUniverseTimeframes] = useState<string[]>(["H1"]);
  const [selectedSymbols, setSelectedSymbols] = useState<Set<string>>(() => new Set(["EURUSD"]));
  const [selectedTimeframes, setSelectedTimeframes] = useState<Set<string>>(() => new Set(["H1"]));
  const [excludedKeys, setExcludedKeys] = useState<Set<string>>(() => new Set());
  const [customTargets, setCustomTargets] = useState<BatchTarget[]>([]);
  const [customSymbol, setCustomSymbol] = useState("");
  const [customTimeframe, setCustomTimeframe] = useState("");
  const [symbolFilter, setSymbolFilter] = useState("");
  const [yamlDraft, setYamlDraft] = useState("");
  const [yamlDirty, setYamlDirty] = useState(false);
  const universeHydrated = useRef(false);

  const pairsUniverseQuery = useQuery({
    queryKey: ["pairs-universe"],
    queryFn: getPairsUniverse,
    staleTime: 30_000,
  });

  const paramsQuery = useQuery({
    queryKey: ["params", ea],
    queryFn: () => getParams(ea),
    enabled: !!ea,
    staleTime: 0,
    refetchOnMount: "always",
    refetchOnWindowFocus: false,
  });
  const { data: runnerState } = useQuery({
    queryKey: ["runner-instances"],
    queryFn: getRunnerInstances,
    refetchInterval: 5000,
  });
  const busyInstances = (runnerState?.instances ?? []).filter((i) => i.locked);

  const {
    presets,
    lastSelection,
    savePreset,
    deletePreset,
    scheduleLastSelectionSave,
    isSavingPreset,
    prefsLoading,
  } = useTargetPresets(ea);

  const applySelectionState = (state: TargetSelectionState) => {
    skipSaveSelection.current = true;
    setSelectedSymbols(new Set(state.selectedSymbols));
    setSelectedTimeframes(new Set(state.selectedTimeframes));
    setExcludedKeys(new Set(state.excludedKeys));
    setCustomTargets([...state.customTargets]);
    window.setTimeout(() => {
      skipSaveSelection.current = false;
    }, 0);
  };

  useEffect(() => {
    selectionHydratedEa.current = null;
  }, [ea]);

  useEffect(() => {
    if (!ea) {
      setParams([]);
      setParamsDirty(false);
      hydratedEa.current = null;
      return;
    }
    if (paramsQuery.data && hydratedEa.current !== ea) {
      setParams(paramsQuery.data.map(withSuggestedRanges));
      setParamsDirty(false);
      hydratedEa.current = ea;
    }
  }, [ea, paramsQuery.data]);

  useEffect(() => {
    const data = pairsUniverseQuery.data;
    if (!data) return;

    setUniverseSymbols(data.symbols);
    setUniverseTimeframes(data.timeframes);
    if (!universeHydrated.current) {
      setStartDate(data.date_range.start);
      setEndDate(data.date_range.end);
      universeHydrated.current = true;
    }
    if (!yamlDirty) {
      setYamlDraft(data.yaml);
    }
  }, [pairsUniverseQuery.data, yamlDirty]);

  useEffect(() => {
    if (!ea || prefsLoading) return;
    if (selectionHydratedEa.current === ea) return;
    if (!pairsUniverseQuery.data) return;

    const symbols = pairsUniverseQuery.data.symbols;
    const timeframes = pairsUniverseQuery.data.timeframes;
    setSymbolFilter("");

    if (lastSelection) {
      applySelectionState(selectionFromStored(lastSelection));
    } else {
      applySelectionState(defaultSelection(symbols, timeframes));
    }
    selectionHydratedEa.current = ea;
  }, [ea, lastSelection, prefsLoading, pairsUniverseQuery.data]);

  const saveYamlMutation = useMutation({
    mutationFn: () => savePairsUniverseYaml(yamlDraft),
    onSuccess: (data) => {
      setYamlDirty(false);
      setYamlDraft(data.yaml);
      setUniverseSymbols(data.symbols);
      setUniverseTimeframes(data.timeframes);
      setStartDate(data.date_range.start);
      setEndDate(data.date_range.end);
      void pairsUniverseQuery.refetch();
    },
  });

  const selectionForSave = useMemo(
    () =>
      selectionToStored({
        selectedSymbols,
        selectedTimeframes,
        excludedKeys,
        customTargets,
      }),
    [
      [...selectedSymbols].sort().join(","),
      [...selectedTimeframes].sort().join(","),
      [...excludedKeys].sort().join(","),
      JSON.stringify(customTargets),
    ],
  );

  useEffect(() => {
    if (!ea || skipSaveSelection.current) return;
    if (selectionHydratedEa.current !== ea) return;
    scheduleLastSelectionSave(selectionForSave);
  }, [ea, selectionForSave, scheduleLastSelectionSave]);

  const tickRealDirect = pipelineMode === "tick_real_direct";

  const selectedTargets = useMemo(() => {
    const out: BatchTarget[] = [];
    const seen = new Set<string>();
    for (const sym of universeSymbols) {
      if (!selectedSymbols.has(sym)) continue;
      for (const tf of universeTimeframes) {
        if (!selectedTimeframes.has(tf)) continue;
        const key = targetKey(sym, tf);
        if (excludedKeys.has(key) || seen.has(key)) continue;
        seen.add(key);
        out.push({ symbol: sym, timeframe: tf });
      }
    }
    for (const t of customTargets) {
      const key = targetKey(t.symbol, t.timeframe);
      if (excludedKeys.has(key) || seen.has(key)) continue;
      seen.add(key);
      out.push(t);
    }
    return out;
  }, [universeSymbols, universeTimeframes, selectedSymbols, selectedTimeframes, excludedKeys, customTargets]);

  const filteredSymbols = useMemo(() => {
    const q = symbolFilter.trim().toUpperCase();
    if (!q) return universeSymbols;
    return universeSymbols.filter((s) => s.toUpperCase().includes(q));
  }, [universeSymbols, symbolFilter]);

  const toggleSymbol = (symbol: string) => {
    setSelectedSymbols((prev) => {
      const next = new Set(prev);
      if (next.has(symbol)) next.delete(symbol);
      else next.add(symbol);
      return next;
    });
  };

  const toggleTimeframe = (timeframe: string) => {
    setSelectedTimeframes((prev) => {
      const next = new Set(prev);
      if (next.has(timeframe)) next.delete(timeframe);
      else next.add(timeframe);
      return next;
    });
  };

  const selectAllSymbols = () => setSelectedSymbols(new Set(universeSymbols));
  const selectNoSymbols = () => setSelectedSymbols(new Set());
  const selectAllTimeframes = () => setSelectedTimeframes(new Set(universeTimeframes));
  const selectNoTimeframes = () => setSelectedTimeframes(new Set());

  const removeTarget = (symbol: string, timeframe: string) => {
    const key = targetKey(symbol, timeframe);
    setCustomTargets((prev) => prev.filter((t) => targetKey(t.symbol, t.timeframe) !== key));
    setExcludedKeys((prev) => new Set(prev).add(key));
  };

  const addCustomPair = () => {
    const symbol = customSymbol.trim();
    const timeframe = customTimeframe.trim();
    if (!symbol || !timeframe) return;
    const key = targetKey(symbol, timeframe);
    setCustomTargets((prev) => {
      if (prev.some((t) => targetKey(t.symbol, t.timeframe) === key)) return prev;
      return [...prev, { symbol, timeframe }];
    });
    setExcludedKeys((prev) => {
      const next = new Set(prev);
      next.delete(key);
      return next;
    });
    setCustomSymbol("");
    setCustomTimeframe("");
  };

  const handleSavePreset = () => {
    if (!selectedTargets.length) return;
    const name = window.prompt("Nom du preset (ex. FX H1)");
    if (!name?.trim()) return;
    savePreset(name, selectedTargets);
  };

  const handleApplyPreset = (presetId: string) => {
    const preset = presets.find((p) => p.id === presetId);
    if (!preset) return;
    applySelectionState(
      selectionFromTargets(preset.targets, universeSymbols, universeTimeframes),
    );
  };

  const buildSharedBody = () => ({
    ea,
    start_date: startDate,
    end_date: endDate,
    top_pct: topPct,
    wfa_pct: wfaPct,
    wfa_train_days: wfaTrainDays,
    wfa_test_days: wfaTestDays,
    max_tick_candidates: 10,
    max_wfa_candidates: 10,
    mt5_timeout_seconds: Math.max(1, Math.round(mt5TimeoutHours * 3600)),
    pipeline_mode: pipelineMode,
    ...(tickRealDirect
      ? {
          screening_model: "every_tick_real",
          skip_tick_validation: true,
        }
      : {}),
    param_overrides: params.length ? prepareParamsForSubmit(params) : undefined,
    dispatch: true,
    batch_label: batchLabel.trim() || undefined,
  });

  const mutation = useMutation({
    mutationFn: () =>
      createBatchTest({
        ...buildSharedBody(),
        targets: selectedTargets,
      }),
    onSuccess: (batch) => nav(`/queue?batch=${encodeURIComponent(batch.batch_id)}`),
  });

  const updateParam = (idx: number, field: keyof ParamRow, value: unknown) => {
    setParamsDirty(true);
    setParams((prev) =>
      prev.map((p, i) => (i === idx ? applyParamFieldUpdate(p, field, value) : p))
    );
  };

  const reloadParamsFromYaml = () => {
    if (paramsQuery.data) {
      setParams(paramsQuery.data);
      setParamsDirty(false);
    } else {
      void paramsQuery.refetch();
    }
  };

  const optimizedCount = params.filter((p) => p.optimize && isNumericParam(p)).length;
  const paramsReady = !ea || (!paramsQuery.isLoading && !paramsQuery.isFetching);
  const targetCount = selectedTargets.length;
  const canLaunch = Boolean(ea) && paramsReady && !mutation.isPending && targetCount > 0;

  return (
    <div>
      <header className="page-header">
        <h2 className="page-title">Nouveau test</h2>
        <p className="page-lead">
          Configurez la stratégie, sélectionnez une ou plusieurs paires symbole × timeframe, puis
          lancez une série exécutée strictement à la suite
          {tickRealDirect
            ? " (optimisation ticks réels → WFA direct)."
            : " (tri rapide OHLC → validation tick → test temporel)."}
        </p>
        <p className="hint">
          <Link to="/runs">Comment lire les résultats ?</Link> — consultez la bibliothèque après un
          test terminé pour le résumé « En bref ».
        </p>
      </header>

      <div className="card">
        {strategies.length === 0 && (
          <p className="hint" style={{ marginTop: 0 }}>
            Aucun EA enregistré.{" "}
            <Link to="/ea">Importer un EA depuis un dossier MQL5\Experts</Link>
          </p>
        )}

        <div className="card-section">
          <p className="card-section-title">Stratégie</p>
          <div className="grid">
            <div className="span2">
              <label>EA ({strategies.length})</label>
              <select value={ea} onChange={(e) => setEa(e.target.value)}>
                <option value="">— Choisir un EA —</option>
                {strategies.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.id}
                    {s.ea_name ? ` — ${s.ea_name}` : ""}
                    {s.param_count != null ? ` (${s.param_count} params)` : ""}
                  </option>
                ))}
              </select>
            </div>
            <div className="span2">
              <label>Libellé de série (optionnel)</label>
              <input
                value={batchLabel}
                onChange={(e) => setBatchLabel(e.target.value)}
                placeholder="ex. sweep multi-paires"
                maxLength={80}
              />
            </div>
          </div>
        </div>

        <div className="card-section">
          <p className="card-section-title">Paires symbole × timeframe</p>
          <p className="hint" style={{ marginTop: 0 }}>
            Univers global partagé par tous les EA — fichier{" "}
            <code>config/pairs_universe.yaml</code>.
          </p>
          {pairsUniverseQuery.isLoading ? (
            <p className="hint">Chargement de l&apos;univers…</p>
          ) : (
            <>
              <details className="universe-yaml-panel" open>
                <summary className="universe-yaml-summary">
                  Éditer le YAML univers (symboles, timeframes, dates)
                </summary>
                <textarea
                  className="universe-yaml-editor"
                  value={yamlDraft}
                  onChange={(e) => {
                    setYamlDraft(e.target.value);
                    setYamlDirty(true);
                  }}
                  spellCheck={false}
                  rows={14}
                />
                <div className="btn-row" style={{ marginTop: "0.5rem" }}>
                  <button
                    type="button"
                    onClick={() => saveYamlMutation.mutate()}
                    disabled={!yamlDirty || saveYamlMutation.isPending}
                  >
                    {saveYamlMutation.isPending ? "Sauvegarde…" : "Sauvegarder le YAML"}
                  </button>
                  <button
                    type="button"
                    className="secondary"
                    onClick={() => {
                      if (pairsUniverseQuery.data) {
                        setYamlDraft(pairsUniverseQuery.data.yaml);
                        setYamlDirty(false);
                      }
                    }}
                    disabled={!yamlDirty}
                  >
                    Annuler
                  </button>
                </div>
                {saveYamlMutation.isError && (
                  <p className="error">{(saveYamlMutation.error as Error).message}</p>
                )}
              </details>

              <div className="target-picker-grid">
                <div className="target-picker-panel">
                  <div className="target-picker-header">
                    <span className="target-picker-title">Symboles</span>
                    <div className="btn-row target-picker-actions">
                      <button type="button" className="secondary compact" onClick={selectAllSymbols}>
                        Tout
                      </button>
                      <button type="button" className="secondary compact" onClick={selectNoSymbols}>
                        Aucun
                      </button>
                    </div>
                  </div>
                  <input
                    className="target-picker-search"
                    value={symbolFilter}
                    onChange={(e) => setSymbolFilter(e.target.value)}
                    placeholder="Filtrer…"
                  />
                  <div className="check-list">
                    {filteredSymbols.map((sym) => (
                      <label key={sym} className="check-list-item">
                        <input
                          type="checkbox"
                          checked={selectedSymbols.has(sym)}
                          onChange={() => toggleSymbol(sym)}
                        />
                        <span>{sym}</span>
                      </label>
                    ))}
                  </div>
                </div>

                <div className="target-picker-panel">
                  <div className="target-picker-header">
                    <span className="target-picker-title">Timeframes</span>
                    <div className="btn-row target-picker-actions">
                      <button type="button" className="secondary compact" onClick={selectAllTimeframes}>
                        Tout
                      </button>
                      <button type="button" className="secondary compact" onClick={selectNoTimeframes}>
                        Aucun
                      </button>
                    </div>
                  </div>
                  <div className="check-list">
                    {universeTimeframes.map((tf) => (
                      <label key={tf} className="check-list-item">
                        <input
                          type="checkbox"
                          checked={selectedTimeframes.has(tf)}
                          onChange={() => toggleTimeframe(tf)}
                        />
                        <span>{tf}</span>
                      </label>
                    ))}
                  </div>
                </div>
              </div>

              <div className="grid" style={{ marginTop: "0.75rem" }}>
                <div>
                  <label>Symbole custom</label>
                  <input
                    value={customSymbol}
                    onChange={(e) => setCustomSymbol(e.target.value)}
                    placeholder="US500"
                  />
                </div>
                <div>
                  <label>Timeframe custom</label>
                  <input
                    value={customTimeframe}
                    onChange={(e) => setCustomTimeframe(e.target.value)}
                    placeholder="M5"
                  />
                </div>
                <div style={{ display: "flex", alignItems: "flex-end" }}>
                  <button type="button" className="secondary" onClick={addCustomPair}>
                    Ajouter paire custom
                  </button>
                </div>
              </div>

              <div className="preset-toolbar">
                <div className="preset-toolbar-head">
                  <span className="target-picker-title">Presets enregistrés</span>
                  <button
                    type="button"
                    className="secondary compact"
                    onClick={handleSavePreset}
                    disabled={!selectedTargets.length || isSavingPreset}
                  >
                    {isSavingPreset ? "Enregistrement…" : "Enregistrer cette sélection"}
                  </button>
                </div>
                {presets.length === 0 ? (
                  <p className="hint" style={{ margin: 0 }}>
                    Aucun preset — enregistrez une sélection pour la réutiliser plus tard.
                  </p>
                ) : (
                  <div className="chip-row">
                    {presets.map((preset) => (
                      <span key={preset.id} className="preset-chip-wrap">
                        <button
                          type="button"
                          className="chip"
                          onClick={() => handleApplyPreset(preset.id)}
                          title={`Appliquer : ${preset.targets.length} paire(s)`}
                        >
                          {preset.name}
                          <span className="muted" style={{ fontSize: "0.75rem" }}>
                            ({preset.targets.length})
                          </span>
                        </button>
                        <button
                          type="button"
                          className="preset-chip-delete"
                          onClick={() => deletePreset(preset.id)}
                          title="Supprimer le preset"
                          aria-label={`Supprimer ${preset.name}`}
                        >
                          ×
                        </button>
                      </span>
                    ))}
                  </div>
                )}
              </div>

              <div className="target-preview-card">
                <p className="target-preview-title">Série à créer</p>
                {selectedTargets.length === 0 ? (
                  <p className="hint" style={{ margin: 0 }}>
                    Sélectionnez au moins un symbole et un timeframe.
                  </p>
                ) : (
                  <div className="chip-row">
                    {selectedTargets.map((t) => (
                      <button
                        key={targetKey(t.symbol, t.timeframe)}
                        type="button"
                        className="chip chip-removable"
                        onClick={() => removeTarget(t.symbol, t.timeframe)}
                        title="Retirer cette paire"
                      >
                        {t.symbol} {t.timeframe}
                        <span className="chip-remove" aria-hidden>×</span>
                      </button>
                    ))}
                  </div>
                )}
                <p className="hint" style={{ marginBottom: 0, marginTop: "0.75rem" }}>
                  <strong>
                    {targetCount} test{targetCount !== 1 ? "s" : ""} seront lancé
                    {targetCount !== 1 ? "s" : ""} en série
                  </strong>{" "}
                  (un seul run actif à la fois par lot).
                </p>
              </div>
            </>
          )}
        </div>

        <div className="card-section">
          <p className="card-section-title">Période</p>
          <div className="grid">
            <div>
              <label>Début</label>
              <input type="date" value={startDate} onChange={(e) => setStartDate(e.target.value)} />
            </div>
            <div>
              <label>Fin</label>
              <input type="date" value={endDate} onChange={(e) => setEndDate(e.target.value)} />
            </div>
          </div>
        </div>

        <div className="card-section">
          <p className="card-section-title">Mode d&apos;optimisation</p>
          <div className="grid">
            <div className="span2">
              <label>Pipeline</label>
              <select
                value={pipelineMode}
                onChange={(e) => {
                  const nextMode = e.target.value as "fast_ohlc" | "tick_real_direct";
                  setPipelineMode(nextMode);
                  setMt5TimeoutHours(nextMode === "tick_real_direct" ? 8 : 2);
                }}
              >
                <option value="fast_ohlc">
                  Rapide — OHLC 1 min → validation ticks réels → WFA
                </option>
                <option value="tick_real_direct">
                  Précis — optimisation ticks réels → WFA direct (sans étape tick)
                </option>
              </select>
              <p className="hint field-hint">
                {tickRealDirect
                  ? "L'optimisation génétique MT5 utilise every_tick_real. Plus lent mais plus réaliste ; les meilleurs passes vont directement en WFA."
                  : "Écranage rapide en barres 1 minute, puis re-test tick des candidats retenus avant WFA."}
              </p>
            </div>
            <div>
              <label>Timeout MT5 (heures)</label>
              <input
                type="number"
                min={1}
                step={1}
                value={mt5TimeoutHours}
                onChange={(e) => setMt5TimeoutHours(Number(e.target.value))}
              />
              <p className="hint field-hint">
                {tickRealDirect
                  ? "Ticks réels : prévoyez large sur une machine lente (8h par défaut)."
                  : "Mode rapide : 2h par défaut."}
              </p>
            </div>
          </div>
        </div>

        <div className="card-section">
          <p className="card-section-title">Sélection & WFA</p>
          <div className="grid">
            <div>
              <label>
                {tickRealDirect
                  ? "Part retenue après optimisation tick (%)"
                  : "Part retenue après tri rapide (%)"}
              </label>
              <p className="hint field-hint">
                {tickRealDirect
                  ? "Parmi les passes d'optimisation tick réel, combien sont gardés avant WFA."
                  : "Plus bas = moins de candidats tick = test plus rapide."}
              </p>
              <input
                type="number"
                min={1}
                max={100}
                value={topPct}
                onChange={(e) => setTopPct(Number(e.target.value))}
              />
            </div>
            <div>
              <label>Part validée en profondeur (%)</label>
              <p className="hint field-hint">
                {tickRealDirect
                  ? "Parmi les candidats retenus, combien passent au test temporel (WFA)."
                  : "Parmi les candidats tick, combien passent au test temporel (WFA)."}
              </p>
              <input
                type="number"
                min={1}
                max={100}
                value={wfaPct}
                onChange={(e) => setWfaPct(Number(e.target.value))}
              />
            </div>
            <div>
              <label>Fenêtre apprentissage (jours)</label>
              <p className="hint field-hint">Période utilisée pour calibrer — non comptée dans le verdict final.</p>
              <input
                type="number"
                min={1}
                value={wfaTrainDays}
                onChange={(e) => setWfaTrainDays(Number(e.target.value))}
              />
            </div>
            <div>
              <label>Fenêtre test « future » (jours)</label>
              <p className="hint field-hint">Période simulée comme dans le futur — base du verdict.</p>
              <input
                type="number"
                min={1}
                value={wfaTestDays}
                onChange={(e) => setWfaTestDays(Number(e.target.value))}
              />
            </div>
          </div>
          <p className="hint" style={{ marginBottom: 0 }}>
            Fenêtre WFA : jours requis = train + test ({wfaTrainDays + wfaTestDays}). Le pas suit la
            période de test.
          </p>
          <WfaTimelinePreview
            startDate={startDate}
            endDate={endDate}
            wfaTrainDays={wfaTrainDays}
            wfaTestDays={wfaTestDays}
          />
        </div>
      </div>

      {ea && paramsQuery.isLoading && (
        <p className="hint">Chargement des paramètres EA…</p>
      )}

      {params.length > 0 && (
        <div className="card">
          <h3>Paramètres EA ({params.length})</h3>
          <p className="hint" style={{ marginTop: 0 }}>
            Ces valeurs sont envoyées à MT5 via{" "}
            <code>{tickRealDirect ? "ohlc/params.set (every_tick_real)" : "ohlc/params.set"}</code> et{" "}
            <code>[TesterInputs]</code>. Cochez <strong>Optimiser</strong> pour inclure un paramètre
            dans l&apos;opti génétique ({optimizedCount} coché{optimizedCount !== 1 ? "s" : ""}).
            {paramsDirty ? (
              <>
                {" "}
                <strong>Modifications locales</strong> — elles seront envoyées à MT5 pour ce run
                (pas encore sauvegardées dans le YAML).
              </>
            ) : null}
          </p>
          <div className="btn-row" style={{ marginTop: 0, marginBottom: "0.75rem" }}>
            <button type="button" className="secondary" onClick={reloadParamsFromYaml}>
              Recharger depuis le YAML
            </button>
          </div>
          <ParamPreviewPanel params={params} />
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Optimiser</th>
                  <th>Nom</th>
                  <th>Valeur</th>
                  <th>Start</th>
                  <th>Step</th>
                  <th>Stop</th>
                </tr>
              </thead>
              <tbody>
                {params.map((p, i) => (
                  <tr key={p.name}>
                    <td>
                      <input
                        type="checkbox"
                        checked={p.optimize}
                        disabled={!isNumericParam(p)}
                        onChange={(e) => updateParam(i, "optimize", e.target.checked)}
                      />
                    </td>
                    <td>
                      {p.name}
                      {p.options?.length ? (
                        <span className="muted" style={{ display: "block", fontSize: "0.75rem" }}>
                          liste ({p.options.length})
                        </span>
                      ) : null}
                    </td>
                    <td>
                      <ParamValueEditor param={p} onChange={(v) => updateParam(i, "value", v)} />
                    </td>
                    <td>
                      {isNumericParam(p) ? (
                        <input
                          value={String(p.start ?? "")}
                          onChange={(e) => updateParam(i, "start", e.target.value)}
                        />
                      ) : (
                        "—"
                      )}
                    </td>
                    <td>
                      {isNumericParam(p) ? (
                        <input
                          value={String(p.step ?? "")}
                          onChange={(e) => updateParam(i, "step", e.target.value)}
                        />
                      ) : (
                        "—"
                      )}
                    </td>
                    <td>
                      {isNumericParam(p) ? (
                        <input
                          value={String(p.stop ?? "")}
                          onChange={(e) => updateParam(i, "stop", e.target.value)}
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
        </div>
      )}

      <div className="card">
        <div className="page-actions" style={{ marginTop: 0 }}>
          {busyInstances.length > 0 && (
            <p className="hint" style={{ marginTop: 0, marginBottom: "0.75rem" }}>
              {busyInstances.length === 1 ? (
                <>
                  L&apos;instance <strong>{busyInstances[0].id}</strong> exécute déjà une
                  optimisation
                  {busyInstances[0].active_phase ? (
                    <> ({phaseLabel(busyInstances[0].active_phase)})</>
                  ) : null}
                  . Votre série sera mise en <strong>file d&apos;attente</strong> jusqu&apos;à
                  libération.
                </>
              ) : (
                <>
                  Toutes les instances MT5 sont occupées. Votre série sera mise en{" "}
                  <strong>file d&apos;attente</strong>.
                </>
              )}
            </p>
          )}
          <button disabled={!canLaunch} onClick={() => mutation.mutate()}>
            {mutation.isPending
              ? "Lancement…"
              : paramsQuery.isLoading
                ? "Chargement des paramètres…"
                : targetCount === 0
                  ? "Sélectionnez au moins une paire"
                  : `Lancer la série (${targetCount})`}
          </button>
          {mutation.isError && (
            <p className="error">{(mutation.error as Error).message}</p>
          )}
        </div>
      </div>
    </div>
  );
}
