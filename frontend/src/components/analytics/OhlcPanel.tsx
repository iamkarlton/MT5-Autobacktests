import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  CartesianGrid,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
  ZAxis,
} from "recharts";
import { analyticsExportUrl, getAnalyticsOhlcPasses } from "../../api";
import type { RunAnalytics } from "../../api";
import { CHART_COLORS, tooltipStyle } from "./chartTheme";

type Props = { data: RunAnalytics; runId: string };

export default function OhlcPanel({ data, runId }: Props) {
  const [passedOnly, setPassedOnly] = useState(false);
  const [page, setPage] = useState(0);
  const limit = 50;

  const scatter = (data.ohlc_scatter ?? []).map((p) => ({
    profit_factor: Number(p.profit_factor ?? 0),
    final_score: Number(p.final_score ?? 0),
    drawdown_pct: Number(p.drawdown_pct ?? 0),
    trades: Number(p.trades ?? 0),
    passed: Number(p.passed_filters) === 1,
  }));

  const { data: pageData, isLoading } = useQuery({
    queryKey: ["analytics-ohlc-passes", runId, page, passedOnly],
    queryFn: () =>
      getAnalyticsOhlcPasses(runId, { offset: page * limit, limit, passed_only: passedOnly }),
    enabled: !!runId,
  });

  const total = pageData?.total ?? 0;
  const maxPage = Math.max(0, Math.ceil(total / limit) - 1);

  return (
    <div className="analytics-grid">
      <div className="card">
        <div className="analytics-toolbar">
          <h3 style={{ margin: 0 }}>Scatter OHLC (échantillon)</h3>
          <a className="link-button" href={analyticsExportUrl(runId, "ohlc_scatter")} download>
            Export CSV
          </a>
        </div>
        {scatter.length > 0 ? (
          <div className="analytics-chart">
            <ResponsiveContainer width="100%" height={300}>
              <ScatterChart margin={{ top: 12, right: 12, bottom: 8, left: 0 }}>
                <CartesianGrid stroke={CHART_COLORS.grid} strokeDasharray="3 3" />
                <XAxis
                  type="number"
                  dataKey="profit_factor"
                  name="PF"
                  tick={{ fill: CHART_COLORS.tick, fontSize: 11 }}
                />
                <YAxis
                  type="number"
                  dataKey="final_score"
                  name="Score"
                  tick={{ fill: CHART_COLORS.tick, fontSize: 11 }}
                />
                <ZAxis type="number" dataKey="trades" range={[40, 200]} />
                <Tooltip contentStyle={tooltipStyle} cursor={{ strokeDasharray: "3 3" }} />
                <Scatter data={scatter} fill={CHART_COLORS.primary} />
              </ScatterChart>
            </ResponsiveContainer>
          </div>
        ) : (
          <p className="muted">Pas de passes OHLC.</p>
        )}
      </div>

      <div className="card">
        <div className="analytics-toolbar">
          <h3 style={{ margin: 0 }}>Passes OHLC</h3>
          <label className="analytics-checkbox">
            <input
              type="checkbox"
              checked={passedOnly}
              onChange={(e) => {
                setPassedOnly(e.target.checked);
                setPage(0);
              }}
            />
            Filtres OK seulement
          </label>
        </div>
        {isLoading ? (
          <p className="muted">Chargement…</p>
        ) : (
          <>
            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Score</th>
                    <th>PF</th>
                    <th>DD %</th>
                    <th>Trades</th>
                    <th>Profit</th>
                    <th>Filtres</th>
                  </tr>
                </thead>
                <tbody>
                  {(pageData?.items ?? []).map((row, i) => {
                    const m = (row.metrics as Record<string, unknown>) ?? {};
                    return (
                      <tr key={i}>
                        <td>{fmt(row.final_score)}</td>
                        <td>{fmt(m.profit_factor)}</td>
                        <td>{fmt(m.drawdown_pct)}</td>
                        <td>{fmt(m.trades, 0)}</td>
                        <td>{fmt(m.net_profit)}</td>
                        <td>{Number(row.passed_filters) === 1 ? "OK" : "KO"}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            <div className="analytics-pager">
              <button type="button" className="secondary" disabled={page <= 0} onClick={() => setPage((p) => p - 1)}>
                Précédent
              </button>
              <span className="muted">
                {total} passes — page {page + 1}/{maxPage + 1}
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
      </div>
    </div>
  );
}

function fmt(v: unknown, digits = 2): string {
  const n = Number(v);
  if (!Number.isFinite(n)) return "—";
  return n.toLocaleString("fr-FR", { maximumFractionDigits: digits });
}
