import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { RunAnalytics } from "../../api";
import { analyticsExportUrl } from "../../api";
import { CHART_COLORS, tooltipStyle } from "./chartTheme";

type Props = { data: RunAnalytics; runId: string };

export default function WfaPanel({ data, runId }: Props) {
  const cycles = data.wfa?.cycles ?? [];
  const summaries = data.wfa?.candidate_summaries ?? [];
  const timeline = data.wfa?.timeline as Record<string, unknown> | undefined;

  const chartData = cycles.map((c) => ({
    label: `#${c.candidate_id}-C${c.cycle}`,
    oos_net_profit: Number(c.oos_net_profit ?? 0),
    oos_profit_factor: Number(c.oos_profit_factor ?? 0),
  }));

  return (
    <div className="analytics-grid">
      {timeline ? (
        <div className="card">
          <h3>Timeline WFA</h3>
          <dl className="detail-meta">
            <dt>Mode</dt>
            <dd>{String(timeline.wfa_mode ?? "—")}</dd>
            <dt>Cycles</dt>
            <dd>{String(timeline.cycle_count ?? "—")}</dd>
            <dt>Couverture OOS</dt>
            <dd>{String(timeline.oos_coverage_pct ?? "—")}%</dd>
          </dl>
        </div>
      ) : null}

      {chartData.length > 0 && (
        <div className="card">
          <h3>Profit net OOS par cycle</h3>
          <div className="analytics-chart">
            <ResponsiveContainer width="100%" height={260}>
              <BarChart data={chartData}>
                <CartesianGrid stroke={CHART_COLORS.grid} strokeDasharray="3 3" vertical={false} />
                <XAxis dataKey="label" tick={{ fill: CHART_COLORS.tick, fontSize: 10 }} />
                <YAxis tick={{ fill: CHART_COLORS.tick, fontSize: 11 }} />
                <Tooltip contentStyle={tooltipStyle} />
                <Bar dataKey="oos_net_profit" fill={CHART_COLORS.accent} radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      )}

      {summaries.length > 0 && (
        <div className="card">
          <div className="analytics-toolbar">
            <h3 style={{ margin: 0 }}>Synthèse candidats WFA</h3>
            <a className="link-button" href={analyticsExportUrl(runId, "wfa_cycles")} download>
              Export CSV
            </a>
          </div>
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>ID</th>
                  <th>Passed</th>
                  <th>Score</th>
                  <th>Profit OOS</th>
                  <th>DD OOS</th>
                  <th>Win cycles</th>
                </tr>
              </thead>
              <tbody>
                {summaries.map((s, i) => (
                  <tr key={i}>
                    <td>{String(s.candidate_id ?? "—")}</td>
                    <td>{String(s.passed_wfa ?? "—")}</td>
                    <td>{fmt(s.final_wfa_score)}</td>
                    <td>{fmt(s.total_oos_profit)}</td>
                    <td>{fmt(s.max_oos_drawdown_pct)}%</td>
                    <td>{fmt(s.win_cycle_ratio)}%</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {cycles.length > 0 && (
        <div className="card">
          <h3>Détail cycles</h3>
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Candidat</th>
                  <th>Cycle</th>
                  <th>Test</th>
                  <th>Profit OOS</th>
                  <th>PF OOS</th>
                  <th>DD OOS</th>
                  <th>OK</th>
                </tr>
              </thead>
              <tbody>
                {cycles.map((c, i) => (
                  <tr key={i}>
                    <td>{String(c.candidate_id ?? "—")}</td>
                    <td>{String(c.cycle ?? "—")}</td>
                    <td>
                      {String(c.test_start ?? "")} → {String(c.test_end ?? "")}
                    </td>
                    <td>{fmt(c.oos_net_profit)}</td>
                    <td>{fmt(c.oos_profit_factor)}</td>
                    <td>{fmt(c.oos_drawdown_pct)}%</td>
                    <td>{String(c.passed_cycle ?? "—")}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {!cycles.length && !summaries.length && (
        <div className="card">
          <p className="muted">Aucun résultat WFA pour ce run.</p>
        </div>
      )}
    </div>
  );
}

function fmt(v: unknown): string {
  const n = Number(v);
  if (!Number.isFinite(n)) return String(v ?? "—");
  return n.toLocaleString("fr-FR", { maximumFractionDigits: 2 });
}
