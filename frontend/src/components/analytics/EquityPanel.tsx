import { useMemo, useState } from "react";
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { RunAnalytics } from "../../api";
import { CHART_COLORS, tooltipStyle } from "./chartTheme";

type Props = { data: RunAnalytics };

export default function EquityPanel({ data }: Props) {
  const series = data.equity?.series ?? [];
  const [idx, setIdx] = useState(0);
  const active = series[idx];

  const points = useMemo(() => {
    if (!active?.points) return [];
    return active.points.map((p, i) => ({
      i,
      time: String(p.time ?? i),
      equity: Number(p.equity),
      drawdown_pct: Number(p.drawdown_pct),
    }));
  }, [active]);

  const monthly = active?.monthly_returns ?? [];
  const metrics = active?.metrics ?? {};
  const retDist = active?.return_distribution;
  const histogramData =
    retDist?.bins?.map((b, i) => ({
      bin: b,
      count: retDist.counts?.[i] ?? 0,
    })) ?? [];

  if (!series.length) {
    return (
      <div className="card">
        <p className="muted">Aucune courbe d&apos;équité — rapports MT5 sans deals exploitables.</p>
      </div>
    );
  }

  return (
    <div className="analytics-grid">
      <div className="card">
        <div className="analytics-toolbar">
          <label>
            Série
            <select value={idx} onChange={(e) => setIdx(Number(e.target.value))}>
              {series.map((s, i) => (
                <option key={i} value={i}>
                  {s.label}
                </option>
              ))}
            </select>
          </label>
        </div>
        <div className="analytics-kpi-row compact">
          <div className="analytics-kpi">
            <span className="analytics-kpi-label">CAGR</span>
            <strong>{fmt(metrics.cagr_pct)}%</strong>
          </div>
          <div className="analytics-kpi">
            <span className="analytics-kpi-label">Sharpe</span>
            <strong>{fmt(metrics.sharpe)}</strong>
          </div>
          <div className="analytics-kpi">
            <span className="analytics-kpi-label">Max DD</span>
            <strong>{fmt(metrics.max_drawdown_pct)}%</strong>
          </div>
          <div className="analytics-kpi">
            <span className="analytics-kpi-label">Recovery</span>
            <strong>{fmt(metrics.recovery_factor)}</strong>
          </div>
        </div>
      </div>

      <div className="card">
        <h3>Équité</h3>
        <div className="analytics-chart">
          <ResponsiveContainer width="100%" height={280}>
            <LineChart data={points}>
              <CartesianGrid stroke={CHART_COLORS.grid} strokeDasharray="3 3" />
              <XAxis dataKey="time" tick={{ fill: CHART_COLORS.tick, fontSize: 10 }} hide />
              <YAxis tick={{ fill: CHART_COLORS.tick, fontSize: 11 }} />
              <Tooltip contentStyle={tooltipStyle} />
              <Line type="monotone" dataKey="equity" stroke={CHART_COLORS.accent} dot={false} strokeWidth={2} />
            </LineChart>
          </ResponsiveContainer>
        </div>
      </div>

      <div className="card">
        <h3>Underwater (DD %)</h3>
        <div className="analytics-chart">
          <ResponsiveContainer width="100%" height={200}>
            <AreaChart data={points}>
              <CartesianGrid stroke={CHART_COLORS.grid} strokeDasharray="3 3" />
              <XAxis dataKey="time" hide />
              <YAxis tick={{ fill: CHART_COLORS.tick, fontSize: 11 }} />
              <Tooltip contentStyle={tooltipStyle} />
              <Area
                type="monotone"
                dataKey="drawdown_pct"
                stroke={CHART_COLORS.danger}
                fill={CHART_COLORS.danger}
                fillOpacity={0.25}
              />
            </AreaChart>
          </ResponsiveContainer>
        </div>
      </div>

      {histogramData.length > 0 && (
        <div className="card">
          <h3>Distribution des rendements</h3>
          <p className="hint" style={{ marginTop: 0 }}>
            Fréquence des variations journalières de l&apos;équité.
          </p>
          <div className="analytics-chart">
            <ResponsiveContainer width="100%" height={200}>
              <BarChart data={histogramData}>
                <CartesianGrid stroke={CHART_COLORS.grid} strokeDasharray="3 3" vertical={false} />
                <XAxis dataKey="bin" tick={{ fill: CHART_COLORS.tick, fontSize: 9 }} hide />
                <YAxis tick={{ fill: CHART_COLORS.tick, fontSize: 11 }} />
                <Tooltip contentStyle={tooltipStyle} />
                <Bar dataKey="count" fill={CHART_COLORS.primary} radius={[2, 2, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      )}

      {monthly.length > 0 && (
        <div className="card">
          <h3>Rendements mensuels</h3>
          <div className="analytics-chart">
            <ResponsiveContainer width="100%" height={220}>
              <BarChart data={monthly}>
                <CartesianGrid stroke={CHART_COLORS.grid} strokeDasharray="3 3" vertical={false} />
                <XAxis dataKey="month" tick={{ fill: CHART_COLORS.tick, fontSize: 10 }} />
                <YAxis tick={{ fill: CHART_COLORS.tick, fontSize: 11 }} />
                <Tooltip contentStyle={tooltipStyle} />
                <Bar dataKey="return_pct" fill={CHART_COLORS.primary} radius={[3, 3, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      )}
    </div>
  );
}

function fmt(v: unknown): string {
  const n = Number(v);
  if (!Number.isFinite(n)) return "—";
  return n.toLocaleString("fr-FR", { maximumFractionDigits: 2 });
}
