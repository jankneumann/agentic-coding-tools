/**
 * AgentsView — every agent session grouped by project and effort, from
 * GET /status/agents (spec: coordinator-kanban-viz "Agents View").
 */
import { useCallback, useEffect, useState } from "react";
import { useAgentStatus } from "../hooks/useAgentStatus";
import { getBoardKey, setBoardKey } from "../lib/boardKey";
import type { BoardMessage, SessionStatus } from "../lib/coordinator-types";
import { MessageComposer } from "./MessageComposer";
import { ThreadView } from "./ThreadView";

export interface AgentsViewProps {
  apiUrl: string;
  apiKey: string;
}

/** State is always text; the colour is a secondary cue. */
const STATE_COLOUR: Record<SessionStatus["state"], string> = {
  working: "#1a7f37",
  waiting: "#9a6700",
  stale: "#6e7781",
  ended: "#57606a",
};

export function sinceLabel(iso: string | null | undefined, now = Date.now()): string {
  if (!iso) return "no report yet";
  const secs = Math.max(0, Math.round((now - Date.parse(iso)) / 1000));
  if (secs < 60) return `${secs}s ago`;
  if (secs < 3600) return `${Math.floor(secs / 60)}m ago`;
  return `${Math.floor(secs / 3600)}h ago`;
}

/** Sessions that need a person first; otherwise the coordinator's order. */
function ordered(sessions: SessionStatus[]): SessionStatus[] {
  return [...sessions].sort(
    (a, b) => Number(Boolean(b.needs_human)) - Number(Boolean(a.needs_human)),
  );
}

function SessionRow({
  s,
  selected,
  onSelect,
}: {
  s: SessionStatus;
  selected: boolean;
  onSelect: (s: SessionStatus) => void;
}) {
  const progress =
    s.tasks_total != null ? `${s.tasks_done ?? 0}/${s.tasks_total} tasks` : null;
  return (
    <li
      data-testid={`session-${s.handle}`}
      style={{ display: "flex", gap: 12, alignItems: "baseline", padding: "4px 0" }}
    >
      <button
        type="button"
        aria-pressed={selected}
        aria-label={`Message ${s.handle}`}
        onClick={() => onSelect(s)}
      >
        <strong>{s.handle}</strong>
      </button>
      <span>{s.agent_type}</span>
      <span>
        stage: {s.phase ?? "unknown"}
        {s.phase_source === "artifacts" ? " (inferred)" : ""}
      </span>
      {progress && <span>{progress}</span>}
      <span style={{ color: STATE_COLOUR[s.state] }}>state: {s.state}</span>
      {s.needs_human && <strong>⚠ needs a person</strong>}
      <span>{sinceLabel(s.last_report_at)}</span>
      {s.status_message && <span>{s.status_message}</span>}
      <span>{s.queued_messages} queued</span>
    </li>
  );
}

export function AgentsView({ apiUrl, apiKey }: AgentsViewProps) {
  const { data, error, lastSuccessAt, loading } = useAgentStatus({ apiUrl, apiKey });
  const [boardKey, setKey] = useState<string | null>(null);
  const [messagingDisabled, setMessagingDisabled] = useState(false);
  const [selected, setSelected] = useState<SessionStatus | null>(null);
  const [refreshKey, setRefreshKey] = useState(0);
  const sessions = data
    ? data.projects.flatMap((p) => p.efforts.flatMap((e) => e.sessions))
    : [];

  useEffect(() => {
    void getBoardKey()
      .then(setKey)
      .catch(() => setKey(null));
  }, []);

  const saveKey = useCallback((key: string) => {
    void setBoardKey(key)
      .then(getBoardKey)
      .then(setKey)
      .catch(() => setKey(null));
  }, []);

  const onSent = useCallback(
    (m: BoardMessage) => {
      const to = m.deliveries.find((d) => d.recipient_kind === "session");
      const target = sessions.find((s) => s.session_id === to?.recipient_id);
      if (target) setSelected(target);
      setRefreshKey((k) => k + 1);
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [data],
  );
  const onDisabled = useCallback(() => setMessagingDisabled(true), []);

  return (
    <section aria-label="Agents" data-testid="agents-view" style={{ padding: 16 }}>
      {error && (
        <div role="alert" data-testid="agents-stale">
          Data is not current: the last refresh failed.
          {lastSuccessAt
            ? ` Last updated ${lastSuccessAt.toLocaleTimeString()}.`
            : " No successful refresh yet."}
        </div>
      )}
      {loading && !data ? (
        <div role="status">Loading agents…</div>
      ) : data && data.projects.length === 0 ? (
        <p>
          No agent session is registered. See the hook setup guide to register
          sessions with the coordinator.
        </p>
      ) : (
        data?.projects.map((p) =>
          p.efforts.map((e) => {
            const title = `${p.project ?? "(no project)"} / ${e.change_id ?? "(no change)"}`;
            return (
              <div
                key={title}
                role="group"
                aria-label={title}
                style={{ marginBottom: 16 }}
              >
                <h3>{title}</h3>
                <ul style={{ listStyle: "none", margin: 0, padding: 0 }}>
                  {ordered(e.sessions).map((s) => (
                    <SessionRow
                      key={s.session_id}
                      s={s}
                      selected={selected?.session_id === s.session_id}
                      onSelect={setSelected}
                    />
                  ))}
                </ul>
              </div>
            );
          }),
        )
      )}
      {messagingDisabled ? (
        <p>Messaging is switched off on the coordinator.</p>
      ) : (
        <>
          <ThreadView
            apiUrl={apiUrl}
            apiKey={apiKey}
            sessionId={selected?.session_id ?? null}
            boardKey={boardKey}
            refreshKey={refreshKey}
            onMessagingDisabled={onDisabled}
          />
          <MessageComposer
            key={selected?.handle ?? ""}
            apiUrl={apiUrl}
            apiKey={apiKey}
            sessions={sessions}
            boardKey={boardKey}
            onBoardKeyChange={saveKey}
            onSent={onSent}
            onMessagingDisabled={onDisabled}
            initialTo={selected?.handle}
          />
        </>
      )}
    </section>
  );
}
