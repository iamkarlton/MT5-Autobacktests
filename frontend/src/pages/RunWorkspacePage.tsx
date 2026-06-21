import { useCallback, useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import ArtifactsPanel from "../components/ArtifactsPanel";
import EquityPanel from "../components/analytics/EquityPanel";
import OhlcPanel from "../components/analytics/OhlcPanel";
import OverviewPanel from "../components/analytics/OverviewPanel";
import ParamsPanel from "../components/analytics/ParamsPanel";
import TradesPanel from "../components/analytics/TradesPanel";
import WfaPanel from "../components/analytics/WfaPanel";
import GuidedSummary from "../components/guided/GuidedSummary";
import PipelineFunnel from "../components/guided/PipelineFunnel";
import TestReportCard from "../components/TestReportCard";
import { useFavorites } from "../hooks/useFavorites";
import { useRunWorkspace } from "../hooks/useRunWorkspace";
import { useTestStream, isTerminalPhase } from "../hooks/useTestStream";
import { cancelTest } from "../api";
import { phaseBadgeClass, phaseLabel, outcomeBadgeClass, outcomeLabel } from "../phaseBadge";

const SECTIONS = [
  { id: "resume", label: "Résumé" },
  { id: "graphiques", label: "Graphiques" },
  { id: "rapport", label: "Rapport" },
  { id: "fichiers", label: "Fichiers" },
  { id: "journal", label: "Journal" },
] as const;

type SectionId = (typeof SECTIONS)[number]["id"];

export default function RunWorkspacePage() {
  const { runId = "" } = useParams();
  const [section, setSection] = useState<SectionId>("resume");
  const [advTab, setAdvTab] = useState<"optimisation" | "parametres" | "operations">("optimisation");
  const { isFavorite, toggleFavorite } = useFavorites();

  const { testQuery, reportQuery, analyticsQuery, phase: queryPhase } = useRunWorkspace(runId, {
    sse: true,
  });
  const { data, refetch } = testQuery;
  const report = reportQuery.data;
  const analytics = analyticsQuery.data;

  const onStreamTerminal = useCallback(() => {
    void refetch();
    void reportQuery.refetch();
    void analyticsQuery.refetch();
  }, [refetch, reportQuery, analyticsQuery]);

  const streamEnabled = !!runId && !isTerminalPhase(queryPhase);
  const live = useTestStream(runId, { enabled: streamEnabled, onTerminal: onStreamTerminal });

  useEffect(() => {
    const hash = window.location.hash.replace("#", "");
    if (hash === "analytics" || hash === "graphiques") setSection("graphiques");
    else if (SECTIONS.some((s) => s.id === hash)) setSection(hash as SectionId);
  }, []);

  const liveStatus = live?.status ?? data?.status ?? {};
  const phase = String(liveStatus.phase ?? queryPhase ?? "—");
  const pct = Number(liveStatus.progress_pct ?? 0);
  const logTail = String(live?.log_tail ?? data?.log_tail ?? "");
  const phaseDetail = String(liveStatus.phase_detail ?? "");
  const runOutcome = String(
    liveStatus.outcome ?? analytics?.meta?.outcome ?? analytics?.summary?.outcome ?? "completed",
  );
  const runDegraded = Boolean(
    liveStatus.degraded ?? analytics?.meta?.degraded ?? analytics?.summary?.degraded,
  );
  const runWarnings = (
    (liveStatus.warnings as string[] | undefined)
    ?? report?.warnings
    ?? analytics?.meta?.warnings
    ?? analytics?.summary?.warnings
    ?? []
  ) as string[];
  const config = data?.config ?? {};
  const meta = analytics?.meta;
  const guided = analytics?.guided_summary;

  const copyParams = async () => {
    const text = report?.copy_params?.recommended_set_text;
    if (text) await navigator.clipboard.writeText(text);
  };

  const scrollTo = (id: SectionId) => {
    setSection(id);
    window.location.hash = id;
    document.getElementById(`ws-${id}`)?.scrollIntoView({ behavior: "smooth", block: "start" });
  };

  return (
    <div className="workspace-page">
      <p className="hint" style={{ marginTop: 0 }}>
        <Link to="/runs">← Bibliothèque</Link>
        {" · "}
        <Link to="/queue">File de tâches</Link>
      </p>

      <div className="card workspace-header">
        <div className="workspace-header-main">
          <button
            type="button"
            className={`favorite-btn${isFavorite(runId) ? " active" : ""}`}
            onClick={() => toggleFavorite(runId)}
            title="Ajouter aux favoris"
            aria-label="Favori"
          >
            ★
          </button>
          <div>
            <h1 className="page-title" style={{ fontSize: "1.25rem", margin: 0 }}>
              {String(config.ea ?? meta?.ea ?? runId)}
            </h1>
            <p className="muted" style={{ margin: "0.25rem 0 0" }}>
              {String(config.symbol ?? meta?.symbol ?? "")} {String(config.timeframe ?? meta?.timeframe ?? "")}
              {" · "}
              <code style={{ fontSize: "0.8rem" }}>{runId}</code>
            </p>
          </div>
        </div>
        <div className="workspace-header-badges">
          <span className={phaseBadgeClass(phase)}>{phaseLabel(phase)}</span>
          {phase === "done" && runDegraded ? (
            <span className={outcomeBadgeClass(runOutcome)} title="Run terminé avec avertissements">
              {outcomeLabel(runOutcome)}
            </span>
          ) : null}
          {report?.verdict ? (
            <span className={phaseBadgeClass(report.verdict)} title="Verdict technique">
              {guided?.verdict_plain_fr ?? report.verdict}
            </span>
          ) : null}
        </div>
      </div>

      {phase === "done" && runDegraded && runWarnings.length > 0 ? (
        <div className="card" style={{ borderColor: "var(--amber, #d97706)" }}>
          <h3 style={{ marginTop: 0 }}>Run terminé en mode dégradé</h3>
          <p className="muted" style={{ marginTop: 0 }}>
            Le pipeline s&apos;est arrêté avant la fin normale ou n&apos;a pas produit de candidats exploitables.
          </p>
          <ul style={{ marginBottom: 0 }}>
            {runWarnings.map((w) => (
              <li key={w}>{w}</li>
            ))}
          </ul>
        </div>
      ) : null}

      {phase !== "done" && (
        <div className="card">
          <p style={{ margin: "0 0 0.5rem" }}>
            <span className={phaseBadgeClass(phase)}>{phaseLabel(phase)}</span>
            {phaseDetail ? <span className="muted"> — {phaseDetail}</span> : null}
          </p>
          <div className="progress-label">
            <span>Progression</span>
            <span>{pct}%</span>
          </div>
          <div className="progress">
            <div style={{ width: `${Math.min(100, Math.max(0, pct))}%` }} />
          </div>
          <div className="btn-row" style={{ marginTop: "0.75rem" }}>
            <button type="button" className="secondary" onClick={() => cancelTest(runId).then(() => refetch())}>
              Annuler le test
            </button>
          </div>
        </div>
      )}

      <GuidedSummary
        guided={guided}
        report={report}
        runId={runId}
        phase={phase}
        onCopyParams={() => void copyParams()}
      />

      <nav className="workspace-nav" aria-label="Sections du run">
        {SECTIONS.map((s) => (
          <button
            key={s.id}
            type="button"
            className={section === s.id ? "workspace-nav-btn active" : "workspace-nav-btn"}
            onClick={() => scrollTo(s.id)}
          >
            {s.label}
          </button>
        ))}
      </nav>

      <section id="ws-resume" className="workspace-section">
        <h2 className="workspace-section-title">Résumé</h2>
        {guided?.pipeline_stages ? (
          <div className="card">
            <h3>Parcours du test</h3>
            <PipelineFunnel
              stages={guided.pipeline_stages}
              funnelSentence={guided.funnel_sentence_fr}
            />
          </div>
        ) : null}
        {analytics ? <OverviewPanel data={analytics} /> : phase === "done" ? <p className="muted">Chargement…</p> : null}
      </section>

      <section id="ws-graphiques" className="workspace-section">
        <h2 className="workspace-section-title">Graphiques</h2>
        {analytics ? (
          <>
            <EquityPanel data={analytics} />
            <WfaPanel data={analytics} runId={runId} />
            <details className="card advanced-analytics">
              <summary>Analyse avancée (optimisation, paramètres, opérations)</summary>
              <div className="analytics-tabs" style={{ marginTop: "0.75rem" }}>
                {(
                  [
                    ["optimisation", "Optimisation"],
                    ["parametres", "Paramètres"],
                    ["operations", "Opérations"],
                  ] as const
                ).map(([id, label]) => (
                  <button
                    key={id}
                    type="button"
                    className={advTab === id ? "analytics-tab active" : "analytics-tab"}
                    onClick={() => setAdvTab(id)}
                  >
                    {label}
                  </button>
                ))}
              </div>
              {advTab === "optimisation" && <OhlcPanel data={analytics} runId={runId} />}
              {advTab === "parametres" && <ParamsPanel data={analytics} runId={runId} />}
              {advTab === "operations" && <TradesPanel data={analytics} runId={runId} />}
            </details>
          </>
        ) : (
          <p className="muted">Graphiques disponibles à la fin du test.</p>
        )}
      </section>

      <section id="ws-rapport" className="workspace-section">
        <h2 className="workspace-section-title">Rapport détaillé</h2>
        <TestReportCard
          report={report}
          loading={reportQuery.isLoading}
          phase={phase}
          runId={runId}
        />
      </section>

      <section id="ws-fichiers" className="workspace-section">
        <h2 className="workspace-section-title">Fichiers</h2>
        <ArtifactsPanel runId={runId} />
      </section>

      <section id="ws-journal" className="workspace-section">
        <h2 className="workspace-section-title">Journal</h2>
        <div className="card">
          <pre className="log">{logTail || "—"}</pre>
        </div>
      </section>
    </div>
  );
}
