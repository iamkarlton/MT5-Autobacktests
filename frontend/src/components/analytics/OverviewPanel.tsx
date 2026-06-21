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
import { verdictBadgeClass } from "../../phaseBadge";
import { CHART_COLORS, tooltipStyle } from "./chartTheme";

type Props = { data: RunAnalytics };

function num(v: unknown, digits = 2): string {
  const n = Number(v);
  if (!Number.isFinite(n)) return "—";
  return n.toLocaleString("fr-FR", { maximumFractionDigits: digits });
}

export default function OverviewPanel({ data }: Props) {
  const funnel = data.pipeline_funnel as Record<string, Record<string, unknown>> | undefined;
  const ohlc = funnel?.ohlc ?? {};
  const tick = funnel?.tick ?? {};
  const wfa = funnel?.wfa ?? {};
  const kpis = data.summary.kpis ?? {};

  const funnelBars = [
    { stage: "Combinaisons testées", value: Number(ohlc.total_passes ?? 0) },
    { stage: "Seuils qualité OK", value: Number(ohlc.passed_filters ?? 0) },
    { stage: "Retenues (tick)", value: Number(ohlc.selected_count ?? 0) },
    { stage: "Validées tick", value: Number(tick.eligible_for_wfa ?? 0) },
    { stage: "Robustes WFA", value: Number(wfa.passed_wfa ?? 0) },
  ];

  return (
    <div className="analytics-grid">
      <div className="card analytics-kpi-row">
        <div className="analytics-kpi">
          <span className="analytics-kpi-label">Décision</span>
          <span className={verdictBadgeClass(String(data.summary.verdict ?? ""))}>
            {data.guided_summary?.verdict_plain_fr ?? data.summary.decision_fr ?? data.summary.verdict ?? "—"}
          </span>
        </div>
        <div className="analytics-kpi">
          <span className="analytics-kpi-label">Score WFA</span>
          <strong>{num(kpis.final_wfa_score)}</strong>
        </div>
        <div className="analytics-kpi">
          <span className="analytics-kpi-label">Profit OOS</span>
          <strong>{num(kpis.total_oos_profit)}</strong>
        </div>
        <div className="analytics-kpi">
          <span className="analytics-kpi-label">DD OOS max</span>
          <strong>{num(kpis.max_oos_drawdown_pct)}%</strong>
        </div>
        <div className="analytics-kpi">
          <span className="analytics-kpi-label">Cycles gagnants</span>
          <strong>{num(kpis.win_cycle_ratio, 0)}%</strong>
        </div>
      </div>

      <div className="card">
        <h3>Entonnoir pipeline</h3>
        <div className="analytics-chart">
          <ResponsiveContainer width="100%" height={260}>
            <BarChart data={funnelBars} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
              <CartesianGrid stroke={CHART_COLORS.grid} strokeDasharray="3 3" vertical={false} />
              <XAxis dataKey="stage" tick={{ fill: CHART_COLORS.tick, fontSize: 11 }} />
              <YAxis tick={{ fill: CHART_COLORS.tick, fontSize: 11 }} />
              <Tooltip contentStyle={tooltipStyle} />
              <Bar dataKey="value" fill={CHART_COLORS.primary} radius={[4, 4, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </div>

      <div className="card">
        <h3>Décision</h3>
        <p>{data.summary.decision_fr ?? "—"}</p>
        {data.summary.action_fr ? <p className="hint">{data.summary.action_fr}</p> : null}
        {(data.summary.reasons ?? []).length > 0 ? (
          <ul className="analytics-list">
            {data.summary.reasons!.map((r, i) => (
              <li key={i}>{r}</li>
            ))}
          </ul>
        ) : null}
      </div>

      {(data.rankings ?? []).length > 0 && (
        <div className="card">
          <h3>Classement candidats</h3>
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>ID</th>
                  <th>Score</th>
                  <th>Statut</th>
                  <th>WFA</th>
                </tr>
              </thead>
              <tbody>
                {(data.rankings ?? []).slice(0, 10).map((r, i) => (
                  <tr key={i}>
                    <td>{String(r.candidate_id ?? "—")}</td>
                    <td>{num(r.composite_score)}</td>
                    <td>{String(r.status ?? "—")}</td>
                    <td>{String(r.passed_wfa ?? "—")}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
