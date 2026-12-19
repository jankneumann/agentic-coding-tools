/**
 * useAgentStatus — polls GET /status/agents (design D11: polling, no SSE).
 *
 * Polls every `pollIntervalMs` (default 5s) while the document is visible,
 * pauses while it is hidden and refreshes at once when it becomes visible.
 * A failed refresh keeps the last data and records the error.
 */
import { useEffect, useState } from "react";
import type { AgentStatusResponse } from "../lib/coordinator-types";
import { authHeaders } from "../lib/coordinatorAuth";

export interface UseAgentStatusOptions {
  apiUrl: string;
  apiKey: string;
  pollIntervalMs?: number;
}

export interface UseAgentStatusResult {
  data: AgentStatusResponse | null;
  error: string | null;
  lastSuccessAt: Date | null;
  loading: boolean;
}

export function useAgentStatus({
  apiUrl,
  apiKey,
  pollIntervalMs = 5000,
}: UseAgentStatusOptions): UseAgentStatusResult {
  const [state, setState] = useState<UseAgentStatusResult>({
    data: null,
    error: null,
    lastSuccessAt: null,
    loading: true,
  });

  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setInterval> | null = null;

    const refresh = async () => {
      try {
        const res = await fetch(`${apiUrl}/status/agents`, {
          headers: authHeaders(apiKey),
        });
        if (!res.ok) throw new Error(`status/agents: ${res.status}`);
        const data = (await res.json()) as AgentStatusResponse;
        if (!cancelled) {
          setState({ data, error: null, lastSuccessAt: new Date(), loading: false });
        }
      } catch (e) {
        if (!cancelled) {
          setState((prev) => ({ ...prev, error: String(e), loading: false }));
        }
      }
    };

    const stop = () => {
      if (timer) clearInterval(timer);
      timer = null;
    };
    const start = () => {
      stop();
      void refresh();
      timer = setInterval(() => void refresh(), pollIntervalMs);
    };
    const onVisibility = () => (document.hidden ? stop() : start());

    if (!document.hidden) start();
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      cancelled = true;
      stop();
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [apiUrl, apiKey, pollIntervalMs]);

  return state;
}
