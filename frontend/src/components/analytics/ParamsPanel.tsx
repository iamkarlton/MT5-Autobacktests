import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { getAnalyticsParamHeatmap } from "../../api";
import type { ParamHeatmap, RunAnalytics } from "../../api";
import { CHART_COLORS, tooltipStyle } from "./chartTheme";

type Props = { data: RunAnalytics; runId: string };

export default function ParamsPanel({ data, runId }: Props) {
  const optNames = data.optimized_param_names ?? [];
  const [paramX, setParamX] = useState(optNames[0] ?? "");
  const [paramY, setParamY] = useState(optNames[1] ?? optNames[0] ?? "");

  const sensitivity = data.param_sensitivity ?? [];

  const heatEnabled = Boolean(paramX && paramY && paramX !== paramY);
  const { data: heatmap, isLoading } = useQuery<ParamHeatmap>({
    queryKey: ["analytics-heatmap", runId, paramX, paramY],
    queryFn: () => getAnalyticsParamHeatmap(runId, paramX, paramY),
    enabled: Boolean(runId) && heatEnabled,
  });

  const heatCells = useMemo(() => {
    if (!heatmap) return [];
    const cells: Array<{ x: string; y: string; value: number }> = [];
    heatmap.y_values.forEach((yv, yi) => {
      heatmap.x_values.forEach((xv, xi) => {
        const v = heatmap.matrix[yi]?.[xi];
        if (v != null) cells.push({ x: xv, y: yv, value: v });
      });
    });
    return cells;
  }, [heatmap]);

  const maxHeat = Math.max(...heatCells.map((c) => c.value), 0.01);

  return (
    <div className="analytics-grid">
      {sensitivity.map((block) => (
        <div className="card" key={block.param}>
          <h3>Sensibilité — {block.param}</h3>
          <div className="analytics-chart">
            <ResponsiveContainer width="100%" height={220}>
              <BarChart data={block.values}>
                <CartesianGrid stroke={CHART_COLORS.grid} strokeDasharray="3 3" vertical={false} />
                <XAxis dataKey="value" tick={{ fill: CHART_COLORS.tick, fontSize: 10 }} />
                <YAxis tick={{ fill: CHART_COLORS.tick, fontSize: 11 }} />
                <Tooltip contentStyle={tooltipStyle} />
                <Bar dataKey="avg_score" fill={CHART_COLORS.primary} radius={[3, 3, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      ))}

      {optNames.length >= 2 && (
        <div className="card">
          <h3>Heatmap paramètres</h3>
          <div className="analytics-toolbar">
            <label>
              X
              <select value={paramX} onChange={(e) => setParamX(e.target.value)}>
                {optNames.map((n) => (
                  <option key={n} value={n}>
                    {n}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Y
              <select value={paramY} onChange={(e) => setParamY(e.target.value)}>
                {optNames.map((n) => (
                  <option key={n} value={n}>
                    {n}
                  </option>
                ))}
              </select>
            </label>
          </div>
          {!heatEnabled ? (
            <p className="hint">Choisissez deux paramètres différents.</p>
          ) : isLoading ? (
            <p className="muted">Chargement…</p>
          ) : heatCells.length > 0 ? (
            <div className="heatmap-grid" style={{ gridTemplateColumns: `repeat(${heatmap!.x_values.length}, 1fr)` }}>
              {heatmap!.y_values.map((yv) =>
                heatmap!.x_values.map((xv) => {
                  const cell = heatCells.find((c) => c.x === xv && c.y === yv);
                  const v = cell?.value ?? null;
                  const intensity = v != null ? v / maxHeat : 0;
                  return (
                    <div
                      key={`${xv}-${yv}`}
                      className="heatmap-cell"
                      title={v != null ? `${xv} × ${yv} = ${v}` : "—"}
                      style={{
                        background: v != null ? `rgba(155, 81, 224, ${0.15 + intensity * 0.85})` : "var(--card-muted)",
                      }}
                    >
                      <small>{v != null ? v.toFixed(2) : "—"}</small>
                    </div>
                  );
                }),
              )}
            </div>
          ) : (
            <p className="muted">Pas assez de données pour cette combinaison.</p>
          )}
        </div>
      )}

      {data.copy_params?.recommended_set_text ? (
        <div className="card">
          <h3>Params recommandés (.set)</h3>
          <pre className="log" style={{ maxHeight: 200 }}>
            {data.copy_params.recommended_set_text}
          </pre>
        </div>
      ) : null}

      {!sensitivity.length && optNames.length < 2 && (
        <div className="card">
          <p className="muted">Aucun paramètre optimisé ou passes OHLC pour l&apos;analyse.</p>
        </div>
      )}
    </div>
  );
}
