export const queryKeys = {
  strategies: ["strategies"] as const,
  params: (eaId: string) => ["params", eaId] as const,
  test: (runId: string) => ["test", runId] as const,
  testReport: (runId: string) => ["test-report", runId] as const,
  runAnalytics: (runId: string) => ["run-analytics", runId] as const,
  testsLibrary: (favoritesOnly: boolean, verdictFilter: string, q: string) =>
    ["tests-library", favoritesOnly, verdictFilter, q] as const,
  queue: ["queue"] as const,
  runnerInstances: ["runner-instances"] as const,
  userPrefs: ["user-prefs"] as const,
  artifacts: (runId: string) => ["artifacts", runId] as const,
  wfaPreview: (key: string) => ["wfa-preview", key] as const,
};
