import { useEffect, useState } from "react";
import { Route, Routes } from "react-router-dom";
import { checkApiHealth } from "./api";
import AppLayout from "./components/AppLayout";
import EaManagerPage from "./pages/EaManagerPage";
import NewTestPage from "./pages/NewTestPage";
import QueuePage from "./pages/QueuePage";
import RunWorkspacePage from "./pages/RunWorkspacePage";
import RunsLibraryPage from "./pages/RunsLibraryPage";
import TestAnalyticsPage from "./pages/TestAnalyticsPage";

export default function App() {
  const [apiOffline, setApiOffline] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;

    const poll = async () => {
      const health = await checkApiHealth();
      if (cancelled) return;
      setApiOffline(health.ok ? null : (health.error ?? "API indisponible."));
    };

    void poll();
    const id = window.setInterval(() => void poll(), 5000);
    return () => {
      cancelled = true;
      window.clearInterval(id);
    };
  }, []);

  return (
    <div className="app">
      {apiOffline ? (
        <div className="api-offline-banner" role="alert">
          {apiOffline}
        </div>
      ) : null}
      <Routes>
        <Route element={<AppLayout />}>
          <Route path="/" element={<NewTestPage />} />
          <Route path="/ea" element={<EaManagerPage />} />
          <Route path="/queue" element={<QueuePage />} />
          <Route path="/runs" element={<RunsLibraryPage />} />
          <Route path="/tests/:runId" element={<RunWorkspacePage />} />
          <Route path="/tests/:runId/analytics" element={<TestAnalyticsPage />} />
        </Route>
      </Routes>
    </div>
  );
}
