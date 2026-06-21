import { useQuery } from "@tanstack/react-query";
import {
  analyticsExportUrl,
  artifactFileUrl,
  getRunArtifacts,
  type ArtifactItem,
} from "../api";

type Props = { runId: string };

function ArtifactLink({ runId, item }: { runId: string; item: ArtifactItem }) {
  const href =
    item.kind === "html"
      ? artifactFileUrl(runId, item.path)
      : item.path === "results.xlsx"
        ? `/api/tests/${runId}/artifacts/results.xlsx`
        : item.path === "results.pptx"
          ? `/api/tests/${runId}/artifacts/results.pptx`
          : item.path === "ohlc/params.set"
            ? `/api/tests/${runId}/artifacts/ohlc/params.set`
            : artifactFileUrl(runId, item.path);
  return (
    <a
      className="artifact-link"
      href={href}
      target={item.kind === "html" ? "_blank" : undefined}
      rel={item.kind === "html" ? "noreferrer" : undefined}
      download={item.kind === "download" && !item.path.endsWith(".html") ? true : undefined}
    >
      {item.label}
      {item.size != null ? (
        <span className="muted"> ({Math.round(item.size / 1024)} Ko)</span>
      ) : null}
    </a>
  );
}

export default function ArtifactsPanel({ runId }: Props) {
  const { data, isLoading } = useQuery({
    queryKey: ["artifacts", runId],
    queryFn: () => getRunArtifacts(runId),
    enabled: !!runId,
  });

  const items = data?.items ?? [];
  const html = items.filter((i) => i.kind === "html");
  const downloads = items.filter((i) => i.kind === "download");

  return (
    <div className="card">
      <h3>Fichiers et exports</h3>
      <p className="hint" style={{ marginTop: 0 }}>
        Téléchargements et rapports MT5 générés pendant le test.
      </p>

      {isLoading ? <p className="muted">Chargement…</p> : null}

      <div className="artifacts-groups">
        <div>
          <h4>Exports principaux</h4>
          <div className="artifact-list">
            <a className="artifact-link" href={`/api/tests/${runId}/artifacts/results.xlsx`} download>
              Export Excel complet
            </a>
            <a className="artifact-link" href={`/api/tests/${runId}/artifacts/results.pptx`} download>
              Présentation PPTX
            </a>
            <a className="artifact-link" href={`/api/tests/${runId}/artifacts/ohlc/params.set`} download>
              Paramètres OHLC (.set)
            </a>
            <a className="artifact-link" href={`/api/tests/${runId}/artifacts/recommended.set`} download>
              Paramètres recommandés (.set)
            </a>
            <a className="artifact-link" href={analyticsExportUrl(runId, "rankings")} download>
              CSV — classement
            </a>
            <a className="artifact-link" href={analyticsExportUrl(runId, "wfa_cycles")} download>
              CSV — cycles WFA
            </a>
          </div>
        </div>

        {downloads.length > 0 && (
          <div>
            <h4>Autres fichiers</h4>
            <div className="artifact-list">
              {downloads
                .filter(
                  (d) =>
                    !["results.xlsx", "results.pptx", "ohlc/params.set"].includes(d.path),
                )
                .map((item) => (
                  <ArtifactLink key={item.id} runId={runId} item={item} />
                ))}
            </div>
          </div>
        )}

        {html.length > 0 && (
          <div>
            <h4>Rapports MT5 (HTML)</h4>
            <div className="artifact-list">
              {html.map((item) => (
                <ArtifactLink key={item.id} runId={runId} item={item} />
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
