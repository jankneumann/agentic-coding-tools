/**
 * ThreadView — messages of the selected session plus held messages, with each
 * delivery's state. Refreshes every 5 seconds and when `refreshKey` changes.
 * Reads never carry the board key; only the release action does.
 */
import { useCallback, useEffect, useState } from "react";
import type {
  BoardMessage,
  MessageListResponse,
} from "../lib/coordinator-types";
import { authHeaders, boardHeaders } from "../lib/coordinatorAuth";

export interface ThreadViewProps {
  apiUrl: string;
  apiKey: string;
  sessionId: string | null;
  boardKey: string | null;
  refreshKey: number;
  onMessagingDisabled: () => void;
  pollIntervalMs?: number;
}

class MessagingDisabled extends Error {}

async function readMessages(
  apiUrl: string,
  apiKey: string,
  path: string,
): Promise<BoardMessage[]> {
  const res = await fetch(`${apiUrl}${path}`, { headers: authHeaders(apiKey) });
  if (res.status === 404) {
    const body = (await res.json().catch(() => ({}))) as { error?: string };
    if (body.error === "messaging_disabled") throw new MessagingDisabled();
  }
  if (!res.ok) throw new Error(`${path}: ${res.status}`);
  return ((await res.json()) as MessageListResponse).messages;
}

function MessageItem({
  m,
  onRelease,
  canRelease,
}: {
  m: BoardMessage;
  onRelease?: (id: string) => void;
  canRelease?: boolean;
}) {
  return (
    <li style={{ marginBottom: 8 }}>
      <div>
        <strong>{m.sender_handle ?? m.sender_id}</strong>: {m.body}
      </div>
      <ul style={{ listStyle: "none", paddingLeft: 12 }}>
        {m.deliveries.map((d) => (
          <li key={`${d.recipient_kind}:${d.recipient_id}`}>
            {d.recipient_handle ?? d.recipient_id}: {d.state}
            {d.state === "held" && d.hold_reason ? ` — ${d.hold_reason}` : ""}
          </li>
        ))}
      </ul>
      {onRelease && (
        <button type="button" disabled={!canRelease} onClick={() => onRelease(m.id)}>
          Release message
        </button>
      )}
    </li>
  );
}

export function ThreadView({
  apiUrl,
  apiKey,
  sessionId,
  boardKey,
  refreshKey,
  onMessagingDisabled,
  pollIntervalMs = 5000,
}: ThreadViewProps) {
  const [thread, setThread] = useState<BoardMessage[]>([]);
  const [held, setHeld] = useState<BoardMessage[]>([]);
  const [disabled, setDisabled] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const [t, h] = await Promise.all([
        sessionId
          ? readMessages(apiUrl, apiKey, `/messages?session_id=${encodeURIComponent(sessionId)}`)
          : Promise.resolve([] as BoardMessage[]),
        readMessages(apiUrl, apiKey, "/messages/held"),
      ]);
      setThread(t);
      setHeld(h);
      setError(null);
    } catch (e) {
      if (e instanceof MessagingDisabled) {
        setDisabled(true);
        onMessagingDisabled();
      } else {
        setError("The thread could not be refreshed.");
      }
    }
  }, [apiUrl, apiKey, sessionId, onMessagingDisabled]);

  useEffect(() => {
    if (disabled) return;
    void load();
    const timer = setInterval(() => {
      if (!document.hidden) void load();
    }, pollIntervalMs);
    return () => clearInterval(timer);
  }, [load, refreshKey, pollIntervalMs, disabled]);

  const release = async (id: string) => {
    if (!boardKey) return;
    try {
      const res = await fetch(`${apiUrl}/messages/${encodeURIComponent(id)}/release`, {
        method: "POST",
        headers: boardHeaders(apiKey, boardKey),
      });
      if (!res.ok) throw new Error(String(res.status));
      await load();
    } catch {
      setError("The message could not be released.");
    }
  };

  if (disabled) return null;

  return (
    <section aria-label="Message thread" data-testid="thread-view">
      {error && <div role="alert">{error}</div>}
      {sessionId && (
        <ul style={{ listStyle: "none", padding: 0 }}>
          {thread.map((m) => (
            <MessageItem key={m.id} m={m} />
          ))}
        </ul>
      )}
      {held.length > 0 && (
        <div>
          <h4>Held messages</h4>
          {!boardKey && <p>A board key is needed to release.</p>}
          <ul style={{ listStyle: "none", padding: 0 }}>
            {held.map((m) => (
              <MessageItem
                key={m.id}
                m={m}
                canRelease={Boolean(boardKey)}
                onRelease={(id) => void release(id)}
              />
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
