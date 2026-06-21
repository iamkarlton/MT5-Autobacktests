import { useEffect, useRef, useState } from "react";
import type { TestStreamPayload } from "../api";

const TERMINAL_PHASES = new Set(["done", "cancelled", "failed"]);

type Options = {
  enabled?: boolean;
  onTerminal?: () => void;
};

export function useTestStream(
  runId: string,
  options?: Options | (() => void),
): TestStreamPayload | null {
  const opts: Options =
    typeof options === "function" ? { onTerminal: options } : (options ?? {});
  const { enabled = true, onTerminal } = opts;

  const [live, setLive] = useState<TestStreamPayload | null>(null);
  const onTerminalRef = useRef(onTerminal);
  onTerminalRef.current = onTerminal;

  useEffect(() => {
    if (!runId || !enabled) return;

    const es = new EventSource(`/api/tests/${runId}/stream`);

    const onUpdate = (ev: Event) => {
      try {
        setLive(JSON.parse((ev as MessageEvent).data) as TestStreamPayload);
      } catch {
        /* ignore malformed SSE payload */
      }
    };

    const onTerminal = () => {
      es.close();
      onTerminalRef.current?.();
    };

    // Stop browser auto-reconnect storms when the proxy/API is unavailable.
    const onError = () => {
      es.close();
    };

    es.addEventListener("update", onUpdate);
    es.addEventListener("terminal", onTerminal);
    es.onerror = onError;

    return () => {
      es.removeEventListener("update", onUpdate);
      es.removeEventListener("terminal", onTerminal);
      es.onerror = null;
      es.close();
    };
  }, [runId, enabled]);

  return live;
}

export function isTerminalPhase(phase: string | null | undefined): boolean {
  return TERMINAL_PHASES.has(String(phase ?? "").toLowerCase());
}
