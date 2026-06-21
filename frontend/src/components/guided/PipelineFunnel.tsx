import type { PipelineStage } from "../../api";
import HelpTooltip from "./HelpTooltip";

const STAGE_TERM: Record<string, string> = {
  ohlc_total: "ohlc",
  ohlc_filtered: "pf",
  ohlc_selected: "ohlc",
  tick_eligible: "tick",
  wfa_passed: "wfa",
};

type Props = {
  stages: PipelineStage[];
  funnelSentence?: string;
};

export default function PipelineFunnel({ stages, funnelSentence }: Props) {
  if (!stages.length) {
    return <p className="muted">Pas encore de données pipeline.</p>;
  }

  return (
    <div className="pipeline-funnel">
      {funnelSentence ? <p className="pipeline-sentence">{funnelSentence}</p> : null}
      <div className="pipeline-stages">
        {stages.map((s, i) => (
          <div key={s.id} className="pipeline-stage">
            {i > 0 ? <span className="pipeline-arrow" aria-hidden>→</span> : null}
            <div className="pipeline-stage-card">
              <div className="pipeline-stage-head">
                <strong>{s.label_fr}</strong>
                <HelpTooltip term={STAGE_TERM[s.id] ?? s.id} />
              </div>
              <p className="pipeline-count">
                <span className="pipeline-out">{s.count_out}</span>
                {s.count_in > 0 && s.count_in !== s.count_out ? (
                  <span className="muted"> / {s.count_in}</span>
                ) : null}
              </p>
              <p className="hint pipeline-help">{s.help_fr}</p>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
