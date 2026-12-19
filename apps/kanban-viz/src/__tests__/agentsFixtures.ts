import { vi } from "vitest";
import type {
  AgentStatusResponse,
  BoardMessage,
  SessionStatus,
} from "../lib/coordinator-types";

export function session(over: Partial<SessionStatus> = {}): SessionStatus {
  return {
    session_id: "sess-1",
    handle: "claude-1",
    agent_id: "agent-1",
    agent_type: "claude_code",
    phase: "implement",
    phase_source: "loop-state",
    tasks_done: null,
    tasks_total: null,
    status_message: null,
    needs_human: false,
    last_report_at: null,
    queued_messages: 0,
    state: "working",
    ...over,
  };
}

export function status(
  sessions: SessionStatus[],
  project: string | null = "agentic-coding-tools",
  change = "add-x",
): AgentStatusResponse {
  return {
    generated_at: "2026-01-01T00:00:00Z",
    projects: sessions.length
      ? [{ project, efforts: [{ change_id: change, sessions }] }]
      : [],
  };
}

export function message(over: Partial<BoardMessage> = {}): BoardMessage {
  return {
    id: "11111111-1111-4111-8111-111111111111",
    seq: 1,
    thread_id: "22222222-2222-4222-8222-222222222222",
    sender_kind: "human",
    sender_id: "humans:alice",
    sender_handle: "alice",
    body: "@claude-2 rebase onto main first",
    source: "web",
    created_at: "2026-01-01T00:00:00Z",
    deliveries: [
      {
        message_id: "11111111-1111-4111-8111-111111111111",
        recipient_kind: "session",
        recipient_id: "sess-2",
        recipient_handle: "claude-2",
        kind: "instruction",
        state: "queued",
      },
    ],
    ...over,
  };
}

export function json(body: unknown, status = 200) {
  return Promise.resolve({
    ok: status >= 200 && status < 300,
    status,
    json: () => Promise.resolve(body),
  });
}

export type Handler = (init: RequestInit | undefined, url: string) => Promise<unknown>;

/** Route fetch by "METHOD /path" prefix; unmatched routes answer 404 {}. */
export function routeFetch(routes: Record<string, Handler>) {
  const fn = vi.fn((input: unknown, init?: RequestInit) => {
    const url = String(input);
    const method = (init?.method ?? "GET").toUpperCase();
    const path = url.replace(/^https?:\/\/[^/]+/, "");
    for (const [key, handler] of Object.entries(routes)) {
      const [m, p] = key.split(" ");
      if (m === method && path.startsWith(p ?? "")) return handler(init, url);
    }
    return json({}, 404);
  });
  vi.stubGlobal("fetch", fn);
  return fn;
}

export function headersOf(init: RequestInit | undefined): Record<string, string> {
  return (init?.headers ?? {}) as Record<string, string>;
}
