import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import {
  dispatchQueue,
  getBatch,
  getQueue,
  getRunnerInstances,
  listBatches,
  listTests,
  startScheduler,
  stopScheduler,
  type BatchSummary,
  type QueueItem,
  type SchedulerState,
} from "../api";
import { phaseBadgeClass, phaseLabel } from "../phaseBadge";

function batchStatusLabel(batch: BatchSummary) {
  if (batch.done_count >= batch.total) return "Terminée";
  if (batch.active_run) return "En cours";
  if (batch.next_queued) return "En attente";
  return "Planifiée";
}

function BatchCard({
  batch,
  queuedInBatch,
  highlighted,
  defaultExpanded,
}: {
  batch: BatchSummary;
  queuedInBatch: QueueItem[];
  highlighted: boolean;
  defaultExpanded: boolean;
}) {
  const [expanded, setExpanded] = useState(defaultExpanded);
  const detailQuery = useQuery({
    queryKey: ["batch", batch.batch_id],
    queryFn: () => getBatch(batch.batch_id),
    enabled: expanded,
    refetchInterval: expanded ? 3000 : false,
  });

  useEffect(() => {
    if (defaultExpanded) setExpanded(true);
  }, [defaultExpanded]);

  const pct = batch.total > 0 ? Math.round((batch.done_count / batch.total) * 100) : 0;
  const runs = detailQuery.data?.runs ?? [];

  return (
    <article
      className={`batch-card${highlighted ? " batch-card-highlight" : ""}${expanded ? " batch-card-expanded" : ""}`}
    >
      <header className="batch-card-header">
        <div className="batch-card-main">
          <div className="batch-card-title-row">
            <h4 className="batch-card-title">
              {batch.batch_label?.trim() || "Série sans libellé"}
            </h4>
            <span className={`badge batch-status-badge batch-status-${batchStatusLabel(batch).toLowerCase().replace(/\s+/g, "-")}`}>
              {batchStatusLabel(batch)}
            </span>
          </div>
          <p className="batch-card-id muted">{batch.batch_id}</p>
          <div className="batch-progress-row">
            <div className="batch-progress-bar" aria-hidden>
              <div className="batch-progress-fill" style={{ width: `${pct}%` }} />
            </div>
            <span className="batch-progress-text">
              {batch.done_count}/{batch.total} terminés
            </span>
          </div>
          <div className="batch-card-meta">
            <span>
              En file : <strong>{queuedInBatch.length}</strong>
            </span>
            {batch.active_run ? (
              <span>
                Actif :{" "}
                <Link to={`/tests/${batch.active_run}`}>{batch.active_run}</Link>
              </span>
            ) : null}
            {batch.next_queued && batch.next_queued !== batch.active_run ? (
              <span>
                Prochain :{" "}
                <Link to={`/tests/${batch.next_queued}`}>{batch.next_queued}</Link>
              </span>
            ) : null}
          </div>
        </div>
        <button
          type="button"
          className="secondary compact batch-toggle"
          onClick={() => setExpanded((v) => !v)}
          aria-expanded={expanded}
        >
          {expanded ? "Masquer" : "Détail"}
        </button>
      </header>

      {expanded && (
        <div className="batch-card-detail">
          {detailQuery.isLoading && !runs.length ? (
            <p className="hint">Chargement des runs…</p>
          ) : runs.length === 0 ? (
            <p className="hint">Aucun run trouvé pour cette série.</p>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>#</th>
                    <th>Paire</th>
                    <th>TF</th>
                    <th>Phase</th>
                    <th>Progression</th>
                    <th>Run</th>
                  </tr>
                </thead>
                <tbody>
                  {runs.map((run) => (
                    <tr
                      key={run.run_id}
                      className={
                        run.run_id === batch.active_run ? "batch-run-active" : undefined
                      }
                    >
                      <td>{(run.batch_index ?? 0) + 1}</td>
                      <td>{run.symbol ?? "—"}</td>
                      <td>{run.timeframe ?? "—"}</td>
                      <td>
                        <span className={phaseBadgeClass(run.phase)}>
                          {phaseLabel(run.phase)}
                        </span>
                      </td>
                      <td>
                        {run.progress_pct != null ? `${run.progress_pct}%` : "—"}
                      </td>
                      <td>
                        <Link to={`/tests/${run.run_id}`}>{run.run_id}</Link>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </article>
  );
}

export default function QueuePage() {
  const qc = useQueryClient();
  const [searchParams] = useSearchParams();
  const highlightBatch = searchParams.get("batch");

  const { data: queue } = useQuery({ queryKey: ["queue"], queryFn: getQueue, refetchInterval: 3000 });
  const { data: batchesData } = useQuery({
    queryKey: ["batches"],
    queryFn: listBatches,
    refetchInterval: 3000,
  });
  const { data: instances } = useQuery({
    queryKey: ["runner-instances"],
    queryFn: getRunnerInstances,
    refetchInterval: 3000,
  });
  const { data: tests = [] } = useQuery({ queryKey: ["tests"], queryFn: listTests, refetchInterval: 3000 });

  const invalidate = () => {
    qc.invalidateQueries({ queryKey: ["queue"] });
    qc.invalidateQueries({ queryKey: ["batches"] });
    qc.invalidateQueries({ queryKey: ["tests"] });
    qc.invalidateQueries({ queryKey: ["runner-instances"] });
    qc.invalidateQueries({ queryKey: ["batch"] });
  };

  const dispatch = useMutation({
    mutationFn: dispatchQueue,
    onSuccess: invalidate,
  });

  const stopSched = useMutation({
    mutationFn: stopScheduler,
    onSuccess: invalidate,
  });

  const startSched = useMutation({
    mutationFn: startScheduler,
    onSuccess: invalidate,
  });

  const queued = queue?.queued ?? [];
  const sched = (queue?.scheduler ?? instances?.scheduler) as SchedulerState | undefined;
  const instList = (instances?.instances ?? (queue?.summary as { instances?: unknown[] })?.instances ?? []) as Array<{
    id: string;
    locked?: boolean;
    pid?: number;
    active_run?: string;
    active_phase?: string;
  }>;

  const queuedByBatch = useMemo(() => {
    const map = new Map<string, QueueItem[]>();
    for (const item of queued) {
      if (!item.batch_id) continue;
      const list = map.get(item.batch_id) ?? [];
      list.push(item);
      map.set(item.batch_id, list);
    }
    return map;
  }, [queued]);

  const isolatedQueued = useMemo(
    () => queued.filter((q) => !q.batch_id),
    [queued]
  );

  const batches = useMemo(() => {
    const list = [...(batchesData?.batches ?? [])];
    const seen = new Set(list.map((b) => b.batch_id));
    for (const [batchId] of queuedByBatch) {
      if (seen.has(batchId)) continue;
      const items = queuedByBatch.get(batchId) ?? [];
      list.push({
        batch_id: batchId,
        batch_label: items[0]?.batch_label,
        total: items[0]?.batch_total ?? items.length,
        done_count: 0,
        active_run: null,
        next_queued: items[0]?.run_id,
      });
    }
    list.sort((a, b) => {
      const aActive = a.done_count < a.total ? 0 : 1;
      const bActive = b.done_count < b.total ? 0 : 1;
      if (aActive !== bActive) return aActive - bActive;
      return String(b.created_at ?? "").localeCompare(String(a.created_at ?? "")) * -1;
    });
    return list;
  }, [batchesData, queuedByBatch]);

  const activeBatchCount = batches.filter((b) => b.done_count < b.total).length;
  const queuedCount = (queue?.summary as { queued?: number })?.queued ?? queued.length;

  return (
    <div>
      <header className="page-header">
        <h2 className="page-title">File de tâches</h2>
        <p className="page-lead">
          Suivez vos séries multi-paires, les runs en attente et les instances MT5.
        </p>
        {highlightBatch && (
          <p className="hint">
            Série créée : <code>{highlightBatch}</code>
          </p>
        )}
      </header>

      <div className="stat-row">
        <div className="stat-card">
          <span>En attente</span>
          <strong>{queuedCount}</strong>
        </div>
        <div className="stat-card">
          <span>Séries</span>
          <strong>{batches.length}</strong>
        </div>
        <div className="stat-card">
          <span>Séries actives</span>
          <strong>{activeBatchCount}</strong>
        </div>
        <div className="stat-card">
          <span>Scheduler</span>
          <strong>{sched?.enabled && sched?.running ? "Actif" : "Arrêté"}</strong>
        </div>
      </div>

      <div className="card">
        <h3>Séries</h3>
        {batches.length === 0 ? (
          <p className="empty-state" style={{ marginTop: "1rem" }}>
            Aucune série — lancez un lot depuis Nouveau test.
          </p>
        ) : (
          <div className="batch-card-list">
            {batches.map((batch) => (
              <BatchCard
                key={batch.batch_id}
                batch={batch}
                queuedInBatch={queuedByBatch.get(batch.batch_id) ?? []}
                highlighted={highlightBatch === batch.batch_id}
                defaultExpanded={highlightBatch === batch.batch_id}
              />
            ))}
          </div>
        )}
      </div>

      {isolatedQueued.length > 0 && (
        <div className="card">
          <h3>Runs isolés</h3>
          <p className="hint" style={{ marginTop: 0 }}>
            Runs en file hors lot (créés individuellement ou sans metadata batch).
          </p>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Paire</th>
                  <th>TF</th>
                  <th>EA</th>
                  <th>Run</th>
                </tr>
              </thead>
              <tbody>
                {isolatedQueued.map((q) => (
                  <tr key={q.run_id}>
                    <td>{q.symbol ?? "—"}</td>
                    <td>{q.timeframe ?? "—"}</td>
                    <td>{q.ea ?? "—"}</td>
                    <td>
                      <Link to={`/tests/${q.run_id}`}>{q.run_id}</Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      <div className="card">
        <h3>Scheduler & dispatch</h3>
        <p className="hint" style={{ marginTop: 0 }}>
          Arrêter le scheduler coupe le dispatch automatique (~5 s). Les séries exécutent un seul
          run à la fois par lot.
        </p>
        <div className="btn-row" style={{ marginTop: 0 }}>
          {sched?.enabled && sched?.running ? (
            <button
              type="button"
              className="secondary"
              onClick={() => stopSched.mutate()}
              disabled={stopSched.isPending}
            >
              {stopSched.isPending ? "Arrêt…" : "Arrêter le scheduler"}
            </button>
          ) : (
            <button
              type="button"
              onClick={() => startSched.mutate()}
              disabled={startSched.isPending}
            >
              {startSched.isPending ? "Démarrage…" : "Relancer le scheduler"}
            </button>
          )}
          <button
            type="button"
            className="secondary"
            onClick={() => dispatch.mutate()}
            disabled={dispatch.isPending}
          >
            {dispatch.isPending ? "Dispatch…" : "Dispatcher maintenant"}
          </button>
        </div>
      </div>

      {instList.length > 0 && (
        <div className="card">
          <h3>Instances MT5</h3>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Instance</th>
                  <th>État</th>
                  <th>Run actif</th>
                  <th>Phase</th>
                </tr>
              </thead>
              <tbody>
                {instList.map((inst) => (
                  <tr key={inst.id}>
                    <td>{inst.id}</td>
                    <td>{inst.locked ? `Occupée (pid ${inst.pid})` : "Libre"}</td>
                    <td>
                      {inst.active_run ? (
                        <Link to={`/tests/${inst.active_run}`}>{inst.active_run}</Link>
                      ) : (
                        "—"
                      )}
                    </td>
                    <td>
                      {inst.active_phase ? (
                        <span className={phaseBadgeClass(inst.active_phase)}>
                          {phaseLabel(inst.active_phase)}
                        </span>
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
        <h3>
          Historique{" "}
          <Link to="/runs" className="hint" style={{ fontSize: "0.85rem", fontWeight: 400 }}>
            Voir la bibliothèque →
          </Link>
        </h3>
        {tests.length === 0 ? (
          <p className="empty-state">Aucun test pour le moment.</p>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Run</th>
                  <th>Phase</th>
                  <th>Progression</th>
                  <th>EA</th>
                  <th>Série</th>
                </tr>
              </thead>
              <tbody>
                {tests.slice(0, 20).map((t) => {
                  const cfg = t.config ?? {};
                  const bid = cfg.batch_id as string | undefined;
                  return (
                    <tr key={t.run_id}>
                      <td>
                        <Link to={`/tests/${t.run_id}`}>{t.run_id}</Link>
                      </td>
                      <td>
                        <span className={phaseBadgeClass(t.phase)}>
                          {phaseLabel(t.phase)}
                        </span>
                      </td>
                      <td>{t.progress_pct != null ? `${t.progress_pct}%` : "—"}</td>
                      <td>{String(cfg.ea ?? "")}</td>
                      <td>
                        {bid ? (
                          <>
                            {String(cfg.batch_label ?? bid)}
                            {cfg.batch_index != null && cfg.batch_total != null
                              ? ` (${Number(cfg.batch_index) + 1}/${cfg.batch_total})`
                              : ""}
                          </>
                        ) : (
                          "—"
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
