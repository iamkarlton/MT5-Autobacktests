import { useQuery } from "@tanstack/react-query";
import { getRunAnalytics, getTest, getTestReport } from "../api";
import { queryKeys } from "../queryKeys";

export function useRunWorkspace(runId: string, options?: { sse?: boolean }) {
  const sse = options?.sse ?? false;

  const testQuery = useQuery({
    queryKey: queryKeys.test(runId),
    queryFn: () => getTest(runId),
    enabled: !!runId,
    refetchInterval: sse ? false : 5000,
  });

  const phase = String(testQuery.data?.status?.phase ?? "");

  const reportQuery = useQuery({
    queryKey: queryKeys.testReport(runId),
    queryFn: () => getTestReport(runId),
    enabled: !!runId && phase === "done",
  });

  const analyticsQuery = useQuery({
    queryKey: queryKeys.runAnalytics(runId),
    queryFn: () => getRunAnalytics(runId),
    enabled: !!runId && phase === "done",
    staleTime: 60_000,
  });

  const done = phase === "done";

  return { testQuery, reportQuery, analyticsQuery, phase, done };
}
