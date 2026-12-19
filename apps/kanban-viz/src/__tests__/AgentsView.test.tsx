import { render, screen, waitFor, within, act } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AgentsView } from "../components/AgentsView";
import { json, routeFetch, session, status } from "./agentsFixtures";

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  localStorage.clear();
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const noMessaging = {
  "GET /messages": () => json({ error: "messaging_disabled" }, 404),
};

describe("AgentsView", () => {
  it("groups sessions under their project and change (scenario 1)", async () => {
    routeFetch({
      "GET /status/agents": () =>
        json(
          status([
            session({ session_id: "s1", handle: "claude-1", phase: "plan" }),
            session({ session_id: "s2", handle: "codex-1", state: "waiting" }),
          ]),
        ),
      ...noMessaging,
    });
    render(<AgentsView apiUrl="http://c" apiKey="k" />);
    const group = await screen.findByRole("group", {
      name: /agentic-coding-tools.*add-x/,
    });
    const rows = within(group).getAllByRole("listitem");
    expect(rows).toHaveLength(2);
    expect(within(rows[0]!).getByText("claude-1")).toBeInTheDocument();
    expect(within(rows[0]!).getByText(/plan/)).toBeInTheDocument();
    expect(within(rows[1]!).getByText(/waiting/i)).toBeInTheDocument();
  });

  it("lists a session that needs a person first, with a label (scenario 2)", async () => {
    routeFetch({
      "GET /status/agents": () =>
        json(
          status([
            session({ session_id: "s1", handle: "claude-1" }),
            session({ session_id: "s2", handle: "claude-2" }),
            session({ session_id: "s3", handle: "claude-3", needs_human: true }),
          ]),
        ),
      ...noMessaging,
    });
    render(<AgentsView apiUrl="http://c" apiKey="k" />);
    const group = await screen.findByRole("group", { name: /add-x/ });
    const rows = within(group).getAllByRole("listitem");
    expect(within(rows[0]!).getByText("claude-3")).toBeInTheDocument();
    expect(within(rows[0]!).getByText(/needs a person/i)).toBeInTheDocument();
  });

  it("shows task progress, queued count, and marks an inferred stage", async () => {
    routeFetch({
      "GET /status/agents": () =>
        json(
          status([
            session({
              tasks_done: 3,
              tasks_total: 7,
              queued_messages: 2,
              phase_source: "artifacts",
              state: "stale",
              status_message: "running tests",
            }),
          ]),
        ),
      ...noMessaging,
    });
    render(<AgentsView apiUrl="http://c" apiKey="k" />);
    expect(await screen.findByText("3/7 tasks")).toBeInTheDocument();
    expect(screen.getByText(/2 queued/)).toBeInTheDocument();
    expect(screen.getByText(/inferred/i)).toBeInTheDocument();
    expect(screen.getByText(/stale/i)).toBeInTheDocument();
    expect(screen.getByText("running tests")).toBeInTheDocument();
  });

  it("keeps the last data and says it is not current when a refresh fails (scenario 3)", async () => {
    let calls = 0;
    routeFetch({
      "GET /status/agents": () =>
        ++calls === 1
          ? json(status([session({ handle: "claude-1" })]))
          : json({ error: "boom" }, 500),
      ...noMessaging,
    });
    render(<AgentsView apiUrl="http://c" apiKey="k" />);
    await screen.findByText("claude-1");
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5000);
    });
    await waitFor(() =>
      expect(screen.getByRole("alert")).toHaveTextContent(/not current/i),
    );
    expect(screen.getByRole("alert")).toHaveTextContent(/last updated/i);
    expect(screen.getByText("claude-1")).toBeInTheDocument();
  });

  it("states that no agent session is registered and names the hook setup guide (scenario 4)", async () => {
    routeFetch({
      "GET /status/agents": () => json(status([])),
      ...noMessaging,
    });
    render(<AgentsView apiUrl="http://c" apiKey="k" />);
    expect(
      await screen.findByText(/no agent session is registered/i),
    ).toBeInTheDocument();
    expect(screen.getByText(/hook setup guide/i)).toBeInTheDocument();
  });

  it("still shows sessions when messaging is disabled and hides the composer", async () => {
    routeFetch({
      "GET /status/agents": () => json(status([session()])),
      ...noMessaging,
    });
    render(<AgentsView apiUrl="http://c" apiKey="k" />);
    await screen.findByText("claude-1");
    await waitFor(() =>
      expect(screen.queryByRole("textbox", { name: /message/i })).not.toBeInTheDocument(),
    );
    expect(screen.getByText(/messaging is switched off/i)).toBeInTheDocument();
  });
});
