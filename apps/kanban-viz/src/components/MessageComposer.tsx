/**
 * MessageComposer — write to a session with `@handle` (design D6, D7).
 * Sends with the coordinator key and the board key; disabled without a board
 * key. The board key is never rendered back.
 */
import { useRef, useState } from "react";
import type {
  BoardMessage,
  PostMessageResponse,
  SessionStatus,
  UnknownRecipientError,
} from "../lib/coordinator-types";
import { boardHeaders } from "../lib/coordinatorAuth";

export interface MessageComposerProps {
  apiUrl: string;
  apiKey: string;
  sessions: SessionStatus[];
  boardKey: string | null;
  onBoardKeyChange: (key: string) => void;
  onSent: (message: BoardMessage) => void;
  onMessagingDisabled: () => void;
  /** Handle of a selected session; starts the message as `@handle `. */
  initialTo?: string | null;
}

function newRequestId(): string {
  return typeof crypto !== "undefined" && "randomUUID" in crypto
    ? crypto.randomUUID()
    : `web-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

export function MessageComposer({
  apiUrl,
  apiKey,
  sessions,
  boardKey,
  onBoardKeyChange,
  onSent,
  onMessagingDisabled,
  initialTo,
}: MessageComposerProps) {
  const [text, setText] = useState(initialTo ? `@${initialTo} ` : "");
  const [pasted, setPasted] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [suggestions, setSuggestions] = useState<{ unknown: string; handles: string[] }>({
    unknown: "",
    handles: [],
  });
  const [sending, setSending] = useState(false);
  // Same text keeps the same request_id so a retry is idempotent.
  const pending = useRef<{ text: string; id: string } | null>(null);

  const partial = /(?:^|\s)@([a-z0-9-]*)$/.exec(text)?.[1];
  const completions =
    partial === undefined
      ? []
      : sessions.filter((s) => s.handle.startsWith(partial)).map((s) => s.handle);

  const send = async () => {
    if (!boardKey || !text.trim() || sending) return;
    if (pending.current?.text !== text) {
      pending.current = { text, id: newRequestId() };
    }
    setSending(true);
    setError(null);
    setSuggestions({ unknown: "", handles: [] });
    try {
      const res = await fetch(`${apiUrl}/messages`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...boardHeaders(apiKey, boardKey),
        },
        body: JSON.stringify({
          body: text,
          request_id: pending.current.id,
          source: "web",
        }),
      });
      const data = (await res.json().catch(() => ({}))) as
        | PostMessageResponse
        | UnknownRecipientError;
      if (res.ok) {
        pending.current = null;
        setText("");
        onSent((data as PostMessageResponse).message);
      } else if (res.status === 404 && (data as UnknownRecipientError).error === "messaging_disabled") {
        onMessagingDisabled();
      } else if (res.status === 422) {
        const e = data as UnknownRecipientError;
        const names = (e.unknown ?? []).map((n) => `@${n}`).join(", ");
        setError(
          e.error === "unknown_recipient" && names
            ? `Unknown recipient: ${names}. Nothing was sent.`
            : `The message was rejected${e.detail ? `: ${e.detail}` : ""}.`,
        );
        setSuggestions({ unknown: e.unknown?.[0] ?? "", handles: e.suggestions ?? [] });
      } else if (res.status === 403) {
        setError("The coordinator did not accept this board key.");
      } else {
        setError(`Sending failed (status ${res.status}). You can retry.`);
      }
    } catch {
      setError("Sending failed (network error). You can retry.");
    } finally {
      setSending(false);
    }
  };

  const correct = (handle: string) => {
    const bad = suggestions.unknown;
    setText((t) => (bad ? t.replace(`@${bad}`, `@${handle}`) : t));
    setSuggestions({ unknown: "", handles: [] });
    setError(null);
  };

  const complete = (handle: string) =>
    setText((t) => t.replace(/@[a-z0-9-]*$/, `@${handle} `));

  return (
    <form
      aria-label="Send a message"
      data-testid="message-composer"
      onSubmit={(e) => {
        e.preventDefault();
        void send();
      }}
    >
      {!boardKey && (
        <div>
          <p>A board key is needed to send messages.</p>
          <label>
            Paste board key
            <input
              type="password"
              autoComplete="off"
              value={pasted}
              onChange={(e) => setPasted(e.target.value)}
            />
          </label>
          <button
            type="button"
            disabled={!pasted.trim()}
            onClick={() => {
              onBoardKeyChange(pasted);
              setPasted("");
            }}
          >
            Save board key
          </button>
        </div>
      )}
      <label>
        Message
        <textarea
          aria-label="Message"
          value={text}
          disabled={!boardKey}
          rows={3}
          placeholder="@handle your instruction"
          onChange={(e) => setText(e.target.value)}
        />
      </label>
      {completions.length > 0 && (
        <div role="group" aria-label="Handle completions">
          {completions.map((h) => (
            <button key={h} type="button" onClick={() => complete(h)}>
              @{h}
            </button>
          ))}
        </div>
      )}
      {error && <div role="alert">{error}</div>}
      {suggestions.handles.length > 0 && (
        <div role="group" aria-label="Did you mean">
          Did you mean:{" "}
          {suggestions.handles.map((h) => (
            <button key={h} type="button" onClick={() => correct(h)}>
              @{h}
            </button>
          ))}
        </div>
      )}
      <button type="submit" disabled={!boardKey || !text.trim() || sending}>
        Send
      </button>
    </form>
  );
}
