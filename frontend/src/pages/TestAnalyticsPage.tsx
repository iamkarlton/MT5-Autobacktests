import { Navigate, useParams } from "react-router-dom";

/** Legacy route — redirects to workspace graphiques section. */
export default function TestAnalyticsPage() {
  const { runId = "" } = useParams();
  return <Navigate to={`/tests/${runId}#graphiques`} replace />;
}
