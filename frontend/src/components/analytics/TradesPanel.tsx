import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { analyticsExportUrl, getAnalyticsDeals } from "../../api";
import type { RunAnalytics } from "../../api";

type Props = { data: RunAnalytics; runId: string };

export default function TradesPanel({ data, runId }: Props) {
  const tick = data.tick_validation ?? [];
  const sources = tick
    .filter((t) => t.report_path)
    .map((t) => ({
      label: `Tick #${t.candidate_id}`,
      path: String(t.report_path),
    }));

  const equitySources =
    data.equity?.series
      ?.filter((s) => s.source)
      .map((s) => ({ label: s.label, path: String(s.source) })) ?? [];

  const allSources = [...equitySources, ...sources.filter((s) => !equitySources.some((e) => e.path === s.path))];

  const [source, setSource] = useState(allSources[0]?.path ?? "");
  const [page, setPage] = useState(0);
  const limit = 100;

  const { data: deals, isLoading } = useQuery({
    queryKey: ["analytics-deals", runId, source, page],
    queryFn: () => getAnalyticsDeals(runId, source, { offset: page * limit, limit }),
    enabled: !!runId && !!source,
  });

  const total = deals?.total ?? 0;
  const maxPage = Math.max(0, Math.ceil(total / limit) - 1);

  return (
    <div className="analytics-grid">
      <div className="card">
        <div className="analytics-toolbar">
          <h3 style={{ margin: 0 }}>Deals MT5</h3>
          <a className="link-button" href={analyticsExportUrl(runId, "tick_validation")} download>
            Export tick CSV
          </a>
        </div>

        {allSources.length === 0 ? (
          <p className="muted">Aucun rapport avec table deals disponible.</p>
        ) : (
          <>
            <label className="analytics-source-select">
              Rapport
              <select
                value={source}
                onChange={(e) => {
                  setSource(e.target.value);
                  setPage(0);
                }}
              >
                {allSources.map((s) => (
                  <option key={s.path} value={s.path}>
                    {s.label}
                  </option>
                ))}
              </select>
            </label>

            {isLoading ? (
              <p className="muted">Chargement…</p>
            ) : (
              <>
                <div className="table-wrap">
                  <table className="data-table data-table-compact">
                    <thead>
                      <tr>
                        {(deals?.headers ?? []).map((h, i) => (
                          <th key={i}>{h}</th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {(deals?.rows ?? []).map((row, ri) => (
                        <tr key={ri}>
                          {row.map((cell, ci) => (
                            <td key={ci}>{cell}</td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <div className="analytics-pager">
                  <button
                    type="button"
                    className="secondary"
                    disabled={page <= 0}
                    onClick={() => setPage((p) => p - 1)}
                  >
                    Précédent
                  </button>
                  <span className="muted">
                    {total} lignes — page {page + 1}/{maxPage + 1}
                  </span>
                  <button
                    type="button"
                    className="secondary"
                    disabled={page >= maxPage}
                    onClick={() => setPage((p) => p + 1)}
                  >
                    Suivant
                  </button>
                </div>
              </>
            )}
          </>
        )}
      </div>

      {tick.length > 0 && (
        <div className="card">
          <h3>Validation tick</h3>
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>ID</th>
                  <th>PF</th>
                  <th>DD %</th>
                  <th>Trades</th>
                  <th>Éligible WFA</th>
                  <th>Filtres</th>
                </tr>
              </thead>
              <tbody>
                {tick.map((t, i) => {
                  const m = (t.metrics as Record<string, unknown>) ?? {};
                  return (
                    <tr key={i}>
                      <td>{String(t.candidate_id ?? "—")}</td>
                      <td>{fmt(m.profit_factor)}</td>
                      <td>{fmt(m.drawdown_pct)}</td>
                      <td>{fmt(m.trades, 0)}</td>
                      <td>{t.eligible_for_wfa ? "Oui" : "Non"}</td>
                      <td>{Number(t.passed_filters) === 1 ? "OK" : (t.filter_reasons as string[])?.join(", ")}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}

function fmt(v: unknown, digits = 2): string {
  const n = Number(v);
  if (!Number.isFinite(n)) return "—";
  return n.toLocaleString("fr-FR", { maximumFractionDigits: digits });
}
