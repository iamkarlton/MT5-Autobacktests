import type { TestReport } from "../api";
import { verdictBadgeClass } from "../phaseBadge";

function ReportBody({ text }: { text: string }) {
  const lines = text.split("\n").filter((l) => l.length > 0);
  return (
    <div className="report-body">
      {lines.map((line, i) => (
        <p key={i}>{line.replace(/\*\*/g, "").replace(/^⚠\s*/, "⚠ ")}</p>
      ))}
    </div>
  );
}

type Props = {
  report: TestReport | undefined;
  loading: boolean;
  phase: string;
  runId: string;
};

export default function TestReportCard({ report, loading, phase, runId }: Props) {
  if (phase !== "done") {
    return (
      <div className="card report-card">
        <h3>Rapport de test</h3>
        <p className="muted report-pending">
          Rapport disponible à la fin du test (phase <code>done</code>).
          <br />
          <span className="muted-en">Test report available when the run reaches phase done.</span>
        </p>
      </div>
    );
  }

  if (loading && !report) {
    return (
      <div className="card report-card">
        <h3>Rapport de test</h3>
        <p className="muted">Chargement… / Loading…</p>
      </div>
    );
  }

  if (!report || report.status === "pending") {
    return (
      <div className="card report-card">
        <h3>Rapport de test</h3>
        <p className="muted">{report?.message ?? "Rapport en attente des résultats WFA."}</p>
      </div>
    );
  }

  const copy = report.copy_params;
  const recommendedText = copy?.recommended_set_text ?? "";

  const copyRecommended = async () => {
    if (!recommendedText) return;
    await navigator.clipboard.writeText(recommendedText);
  };

  return (
    <div className="card report-card">
      <div className="report-header">
        <div>
          <h3 style={{ margin: 0 }}>Rapport de test</h3>
          <p className="muted report-subtitle">Test report</p>
        </div>
        {report.verdict ? (
          <span className={verdictBadgeClass(report.verdict)}>{report.verdict}</span>
        ) : null}
      </div>

      {report.decision_fr ? (
        <p className="report-decision">
          <strong>Décision :</strong> {report.decision_fr}
          <span className="muted report-section-subtitle"> / {report.decision_en}</span>
        </p>
      ) : null}

      {report.action_recommended_fr ? (
        <p className="report-action">
          <strong>Action recommandée :</strong> {report.action_recommended_fr}
        </p>
      ) : null}

      {report.reasons_translated_fr && report.reasons_translated_fr.length > 0 ? (
        <section className="report-section">
          <h4 className="report-section-title">Pourquoi</h4>
          <ul className="report-reasons">
            {report.reasons_translated_fr.map((r) => (
              <li key={r}>{r}</li>
            ))}
          </ul>
        </section>
      ) : null}

      {report.sections
        ?.filter((s) => s.id !== "copy_params")
        .map((section) => (
          <section key={section.id} className="report-section">
            <h4 className="report-section-title">{section.title_fr}</h4>
            <p className="muted report-section-subtitle">{section.title_en}</p>
            <ReportBody text={section.body_fr} />
            <details className="report-en-details">
              <summary>English</summary>
              <ReportBody text={section.body_en} />
            </details>
          </section>
        ))}

      {copy?.recommended_set_text ? (
        <section className="report-copy-params">
          <h4 className="report-section-title">Paramètres EA à recopier</h4>
          <p className="muted report-section-subtitle">EA parameters to copy</p>
          {copy.audit_only ? (
            <p className="hint">⚠ Verdict FAIL — paramètres fournis pour audit uniquement, pas pour live.</p>
          ) : null}
          <p className="hint">{copy.recommended_label_fr}</p>
          <pre className="param-set-preview">{copy.recommended_set_text}</pre>
          <div className="btn-row">
            <button type="button" className="secondary" onClick={() => void copyRecommended()}>
              Copier les paramètres
            </button>
            <a className="link-button" href={`/api/tests/${runId}/artifacts/recommended.set`} download>
              Télécharger .set
            </a>
          </div>
          {copy.base_set_text ? (
            <>
              <p className="hint" style={{ marginTop: "1rem" }}>
                {copy.base_label_fr}
              </p>
              <pre className="param-set-preview muted-preview">{copy.base_set_text}</pre>
            </>
          ) : null}
        </section>
      ) : null}

      <section className="report-conclusion">
        <h4 className="report-section-title">Conclusion</h4>
        <p className="muted report-section-subtitle">Conclusion</p>
        <p>{report.conclusion_fr}</p>
        <details className="report-en-details">
          <summary>English</summary>
          <p>{report.conclusion_en}</p>
        </details>
      </section>
    </div>
  );
}
