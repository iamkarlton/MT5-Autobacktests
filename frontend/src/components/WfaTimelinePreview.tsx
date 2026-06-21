import { useQuery } from "@tanstack/react-query";
import { previewWfaTimeline, type WfaPreview } from "../api";

type Props = {
  startDate: string;
  endDate: string;
  wfaTrainDays: number;
  wfaTestDays: number;
};

export default function WfaTimelinePreview({
  startDate,
  endDate,
  wfaTrainDays,
  wfaTestDays,
}: Props) {
  const enabled = Boolean(startDate && endDate && wfaTrainDays > 0 && wfaTestDays > 0);

  const { data, isFetching, error } = useQuery({
    queryKey: ["wfa-preview", startDate, endDate, wfaTrainDays, wfaTestDays],
    queryFn: () =>
      previewWfaTimeline({
        start_date: startDate,
        end_date: endDate,
        wfa_train_days: wfaTrainDays,
        wfa_test_days: wfaTestDays,
      }),
    enabled,
    staleTime: 10_000,
  });

  if (!enabled) return null;

  return (
    <div className="card-section">
      <p className="card-section-title">Aperçu WFA</p>
      {isFetching && !data && <p className="hint">Calcul de la timeline…</p>}
      {error && <p className="error">{(error as Error).message}</p>}
      {data && <PreviewBody preview={data} />}
    </div>
  );
}

function PreviewBody({ preview }: { preview: WfaPreview }) {
  const sd = new Date(preview.start_date);
  const ed = new Date(preview.end_date);
  const spanMs = Math.max(1, ed.getTime() - sd.getTime());

  const pct = (iso: string) => {
    const d = new Date(iso);
    return Math.max(0, Math.min(100, ((d.getTime() - sd.getTime()) / spanMs) * 100));
  };

  return (
    <>
      <div className="wfa-timeline-bar" aria-hidden>
        <div className="wfa-timeline-range" title={`${preview.start_date} → ${preview.end_date}`} />
        {preview.windows.map((w) => (
          <div key={w.cycle} className="wfa-timeline-cycle" title={`Cycle ${w.cycle}`}>
            <div
              className="wfa-timeline-train"
              style={{ left: `${pct(w.train_start)}%`, width: `${pct(w.train_end) - pct(w.train_start)}%` }}
            />
            <div
              className="wfa-timeline-oos"
              style={{ left: `${pct(w.test_start)}%`, width: `${pct(w.test_end) - pct(w.test_start)}%` }}
            />
          </div>
        ))}
      </div>

      <dl className="detail-meta" style={{ marginTop: "0.75rem" }}>
        <dt>Période totale</dt>
        <dd>
          {preview.start_date} → {preview.end_date} ({preview.total_days} j)
        </dd>
        <dt>Mode WFA</dt>
        <dd>{preview.wfa_mode}</dd>
        <dt>Cycles</dt>
        <dd>{preview.cycle_count}</dd>
        <dt>Couverture OOS</dt>
        <dd>
          {preview.oos_coverage_days} j ({preview.oos_coverage_pct}%)
        </dd>
        <dt>Fenêtre</dt>
        <dd>
          train {preview.train_days}j / test {preview.test_days}j / pas {preview.step_days}j
        </dd>
      </dl>

      {!preview.fits && preview.error && <p className="error">{preview.error}</p>}

      {preview.windows.length > 0 && (
        <div className="table-wrap" style={{ marginTop: "0.75rem" }}>
          <table>
            <thead>
              <tr>
                <th>#</th>
                <th>Train</th>
                <th>Test OOS</th>
              </tr>
            </thead>
            <tbody>
              {preview.windows.map((w) => (
                <tr key={w.cycle}>
                  <td>{w.cycle}</td>
                  <td>
                    {w.train_start} → {w.train_end}
                  </td>
                  <td>
                    {w.test_start} → {w.test_end}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <details className="wfa-notice" style={{ marginTop: "0.75rem" }}>
        <summary>Comprendre le WFA</summary>
        <p className="hint" style={{ marginBottom: 0 }}>
          {preview.notice_fr} La zone bleue représente la période train (contexte). La zone verte
          représente la période test/OOS, qui sert à juger la robustesse réelle des paramètres
          sélectionnés après validation tick réel.
        </p>
      </details>
    </>
  );
}
