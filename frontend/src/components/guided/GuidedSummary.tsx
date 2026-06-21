import type { GuidedSummary as GuidedSummaryType, TestReport } from "../../api";
import { verdictBadgeClass } from "../../phaseBadge";
import HelpTooltip from "./HelpTooltip";

type Props = {
  guided: GuidedSummaryType | undefined;
  report: TestReport | undefined;
  runId: string;
  phase: string;
  onCopyParams?: () => void;
};

export default function GuidedSummary({ guided, report, runId, phase, onCopyParams }: Props) {
  if (phase !== "done") {
    return (
      <div className="card guided-summary">
        <h3>En bref</h3>
        <p className="muted">
          Le résumé décisionnel apparaît quand le test est terminé. Suivez la progression dans le
          journal ci-dessous.
        </p>
      </div>
    );
  }

  if (!guided && !report) {
    return (
      <div className="card guided-summary">
        <p className="muted">Chargement du résumé…</p>
      </div>
    );
  }

  const verdict = report?.verdict ?? "";
  const plain = guided?.verdict_plain_fr ?? report?.decision_fr ?? "—";
  const headline = guided?.headline_fr ?? report?.conclusion_fr ?? "";
  const nextStep = guided?.next_step_fr ?? report?.action_recommended_fr ?? "";
  const checklist = guided?.criteria_checklist ?? [];
  const passed = guided?.criteria_passed ?? 0;
  const total = guided?.criteria_total ?? checklist.length;

  return (
    <div className="guided-summary-grid">
      <div className="card guided-card guided-verdict">
        <p className="guided-eyebrow">En bref</p>
        <div className="guided-verdict-row">
          <h2 className="guided-headline">{plain}</h2>
          {verdict ? (
            <span className={verdictBadgeClass(verdict)} title={`Verdict technique : ${verdict}`}>
              {verdict}
            </span>
          ) : null}
        </div>
        <p>{headline}</p>
        {(guided?.best_robust_candidate_id != null || guided?.best_research_candidate_id != null) && (
          <p className="hint guided-candidates">
            Candidat robuste #{String(guided?.best_robust_candidate_id ?? "—")}
            {guided?.best_research_candidate_id != null &&
            guided.best_research_candidate_id !== guided?.best_robust_candidate_id
              ? ` · Recherche #${guided.best_research_candidate_id}`
              : ""}
            <HelpTooltip term="robust" label=" ?" />
          </p>
        )}
      </div>

      <div className="card guided-card">
        <h3>Pourquoi</h3>
        {total > 0 ? (
          <p className="hint" style={{ marginTop: 0 }}>
            {passed}/{total} critère(s) WFA validé(s)
          </p>
        ) : null}
        <ul className="criteria-checklist">
          {checklist.map((c) => (
            <li key={c.id} className={c.ok === true ? "ok" : c.ok === false ? "fail" : ""}>
              <span className="criteria-icon">{c.ok === true ? "✓" : c.ok === false ? "✗" : "·"}</span>
              <div>
                <strong>{c.label_fr}</strong>
                <span className="criteria-values">
                  {" "}
                  — {c.value} (attendu {c.threshold})
                </span>
                <details className="criteria-details">
                  <summary>Comprendre ce critère</summary>
                  <p>{c.explanation_fr}</p>
                </details>
              </div>
            </li>
          ))}
        </ul>
        {(guided?.reasons_human_fr ?? report?.reasons_translated_fr ?? []).length > 0 && (
          <ul className="analytics-list">
            {(guided?.reasons_human_fr ?? report?.reasons_translated_fr ?? []).map((r, i) => (
              <li key={i}>{r}</li>
            ))}
          </ul>
        )}
      </div>

      <div className="card guided-card guided-next">
        <h3>Et maintenant ?</h3>
        <p>{nextStep || "—"}</p>
        <div className="btn-row" style={{ marginTop: "0.75rem" }}>
          {report?.copy_params?.recommended_set_text && verdict === "PASS" ? (
            <button type="button" onClick={onCopyParams}>
              Copier les paramètres
            </button>
          ) : null}
          <a className="link-button" href={`/api/tests/${runId}/artifacts/recommended.set`} download>
            Télécharger .set
          </a>
        </div>
      </div>
    </div>
  );
}
