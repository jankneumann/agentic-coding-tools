import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MessageComposer } from "../components/MessageComposer";
import { ThreadView } from "../components/ThreadView";
import {
  headersOf,
  json,
  message,
  routeFetch,
  session,
} from "./agentsFixtures";

const sessions = [
  session({ session_id: "sess-1", handle: "claude-1" }),
  session({ session_id: "sess-2", handle: "claude-2" }),
];

function composer(over: Partial<Parameters<typeof MessageComposer>[0]> = {}) {
  const props = {
    apiUrl: "http://c",
    apiKey: "api-secret",
    sessions,
    boardKey: "board-secret" as string | null,
    onBoardKeyChange: vi.fn(),
    onSent: vi.fn(),
    onMessagingDisabled: vi.fn(),
    ...over,
  };
  render(<MessageComposer {...props} />);
  return props;
}

afterEach(() => vi.unstubAllGlobals());

describe("MessageComposer", () => {
  it("posts with both keys, a fresh request_id and the typed body (scenario 5)", async () => {
    const f = routeFetch({
      "POST /messages": () =>
        json({ message: message(), duplicate: false }),
    });
    const props = composer();
    const user = userEvent.setup();
    await user.type(
      screen.getByRole("textbox", { name: /message/i }),
      "@claude-2 rebase onto main first",
    );
    await user.click(screen.getByRole("button", { name: /send/i }));
    await waitFor(() => expect(props.onSent).toHaveBeenCalled());
    const [url, init] = f.mock.calls[0]! as [string, RequestInit];
    expect(url).toBe("http://c/messages");
    const h = headersOf(init);
    expect(h["Authorization"]).toBe("Bearer api-secret");
    expect(h["X-Board-Key"]).toBe("board-secret");
    const body = JSON.parse(String(init.body));
    expect(body.body).toBe("@claude-2 rebase onto main first");
    expect(body.request_id.length).toBeGreaterThanOrEqual(8);
    expect(body.request_id.length).toBeLessThanOrEqual(100);
    expect(body.source).toBe("web");
    expect(screen.getByRole("textbox", { name: /message/i })).toHaveValue("");
  });

  it("reuses the request_id on a retry and uses a new one after a success", async () => {
    let n = 0;
    const f = routeFetch({
      "POST /messages": () =>
        ++n === 1
          ? json({ error: "boom" }, 500)
          : json({ message: message(), duplicate: false }),
    });
    composer();
    const user = userEvent.setup();
    const box = screen.getByRole("textbox", { name: /message/i });
    await user.type(box, "@claude-2 hi there");
    await user.click(screen.getByRole("button", { name: /send/i }));
    await screen.findByRole("alert");
    expect(box).toHaveValue("@claude-2 hi there");
    await user.click(screen.getByRole("button", { name: /send/i }));
    await waitFor(() => expect(f).toHaveBeenCalledTimes(2));
    await user.type(box, "@claude-2 again");
    await user.click(screen.getByRole("button", { name: /send/i }));
    await waitFor(() => expect(f).toHaveBeenCalledTimes(3));
    const ids = f.mock.calls.map(
      (c) => JSON.parse(String((c[1] as RequestInit).body)).request_id,
    );
    expect(ids[0]).toBe(ids[1]);
    expect(ids[2]).not.toBe(ids[1]);
  });

  it("keeps the text, shows the rejection and offers the nearest handle (scenario 7)", async () => {
    routeFetch({
      "POST /messages": () =>
        json(
          {
            error: "unknown_recipient",
            unknown: ["cluade-2"],
            suggestions: ["claude-2"],
          },
          422,
        ),
    });
    composer();
    const user = userEvent.setup();
    const box = screen.getByRole("textbox", { name: /message/i });
    await user.type(box, "@cluade-2 rebase first");
    await user.click(screen.getByRole("button", { name: /send/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/cluade-2/);
    expect(box).toHaveValue("@cluade-2 rebase first");
    await user.click(screen.getByRole("button", { name: "@claude-2" }));
    expect(box).toHaveValue("@claude-2 rebase first");
  });

  it("is disabled and says a board key is needed when none is stored (scenario 8)", async () => {
    const props = composer({ boardKey: null });
    expect(screen.getByRole("textbox", { name: /message/i })).toBeDisabled();
    expect(screen.getByRole("button", { name: /send/i })).toBeDisabled();
    expect(screen.getByText(/board key is needed to send/i)).toBeInTheDocument();
    const user = userEvent.setup();
    const field = screen.getByLabelText(/paste board key/i);
    expect(field).toHaveAttribute("type", "password");
    await user.type(field, "pasted");
    await user.click(screen.getByRole("button", { name: /save board key/i }));
    expect(props.onBoardKeyChange).toHaveBeenCalledWith("pasted");
  });

  it("never renders the stored board key back", () => {
    composer({ boardKey: "board-secret" });
    expect(document.body.innerHTML).not.toContain("board-secret");
  });

  it("reports messaging_disabled instead of an error (scenario 9)", async () => {
    routeFetch({
      "POST /messages": () => json({ error: "messaging_disabled" }, 404),
    });
    const props = composer();
    const user = userEvent.setup();
    await user.type(screen.getByRole("textbox", { name: /message/i }), "@claude-2 x");
    await user.click(screen.getByRole("button", { name: /send/i }));
    await waitFor(() => expect(props.onMessagingDisabled).toHaveBeenCalled());
  });

  it("completes handles after @ from the sessions shown", async () => {
    composer();
    const user = userEvent.setup();
    const box = screen.getByRole("textbox", { name: /message/i });
    await user.type(box, "@cl");
    await user.click(screen.getByRole("button", { name: "@claude-2" }));
    expect(box).toHaveValue("@claude-2 ");
  });

  it("starts addressed to a selected session", () => {
    composer({ initialTo: "claude-2" });
    expect(screen.getByRole("textbox", { name: /message/i })).toHaveValue(
      "@claude-2 ",
    );
  });
});

describe("ThreadView", () => {
  beforeEach(() => vi.useFakeTimers({ shouldAdvanceTime: true }));
  afterEach(() => vi.useRealTimers());

  it("shows each delivery's state and updates it on refresh (scenarios 5, 6)", async () => {
    let state: "queued" | "delivered" = "queued";
    const f = routeFetch({
      "GET /messages/held": () => json({ messages: [] }),
      "GET /messages": () => {
        const m = message();
        m.deliveries[0]!.state = state;
        return json({ messages: [m] });
      },
    });
    render(
      <ThreadView
        apiUrl="http://c"
        apiKey="k"
        sessionId="sess-2"
        boardKey="board-secret"
        refreshKey={0}
        onMessagingDisabled={vi.fn()}
      />,
    );
    expect(await screen.findByText(/rebase onto main first/)).toBeInTheDocument();
    expect(screen.getByText(/claude-2: queued/)).toBeInTheDocument();
    state = "delivered";
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5000);
    });
    await waitFor(() =>
      expect(screen.getByText(/claude-2: delivered/)).toBeInTheDocument(),
    );
    // The coordinator answers 403 to a thread or held read that carries no
    // proof of person, so every board-message read carries the board key.
    expect(f.mock.calls.length).toBeGreaterThan(0);
    for (const [, init] of f.mock.calls as [string, RequestInit][]) {
      expect(headersOf(init)["X-Board-Key"]).toBe("board-secret");
    }
  });

  it("shows a held message with its reason and releases it with the board key", async () => {
    const held = message({
      id: "33333333-3333-4333-8333-333333333333",
      deliveries: [
        {
          message_id: "33333333-3333-4333-8333-333333333333",
          recipient_kind: "session",
          recipient_id: "sess-2",
          recipient_handle: "claude-2",
          kind: "note",
          state: "held",
          hold_reason: "hop_limit",
        },
      ],
    });
    const f = routeFetch({
      "GET /messages/held": () => json({ messages: [held] }),
      "GET /messages": () => json({ messages: [] }),
      "POST /messages/33333333-3333-4333-8333-333333333333/release": () =>
        json(held),
    });
    render(
      <ThreadView
        apiUrl="http://c"
        apiKey="api-secret"
        sessionId="sess-2"
        boardKey="board-secret"
        refreshKey={0}
        onMessagingDisabled={vi.fn()}
      />,
    );
    expect(await screen.findByText(/hop_limit/)).toBeInTheDocument();
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    await user.click(screen.getByRole("button", { name: /release/i }));
    await waitFor(() =>
      expect(
        f.mock.calls.some(
          (c) =>
            String(c[0]).endsWith("/release") &&
            headersOf(c[1] as RequestInit)["X-Board-Key"] === "board-secret" &&
            headersOf(c[1] as RequestInit)["Authorization"] === "Bearer api-secret",
        ),
      ).toBe(true),
    );
  });

  it("without a board key asks once whether messaging is on, then says a key is needed", async () => {
    const f = routeFetch({
      "GET /messages/held": () => json({ error: "forbidden" }, 403),
      "GET /messages": () => json({ error: "forbidden" }, 403),
    });
    render(
      <ThreadView
        apiUrl="http://c"
        apiKey="k"
        sessionId="sess-2"
        boardKey={null}
        refreshKey={0}
        onMessagingDisabled={vi.fn()}
      />,
    );
    expect(
      await screen.findByText(/board key is needed to read/i),
    ).toBeInTheDocument();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(15000);
    });
    // One probe, no polling, no thread read, and no refusal shown as an error.
    const calls = f.mock.calls as [string, RequestInit][];
    expect(calls).toHaveLength(1);
    expect(calls[0]![0]).toBe("http://c/messages/held");
    expect(headersOf(calls[0]![1])["X-Board-Key"]).toBeUndefined();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.queryByRole("button", { name: /release/i })).toBeNull();
  });

  it("reports messaging_disabled without a board key stored (scenario 9)", async () => {
    routeFetch({
      "GET /messages/held": () => json({ error: "messaging_disabled" }, 404),
    });
    const onDisabled = vi.fn();
    const { container } = render(
      <ThreadView
        apiUrl="http://c"
        apiKey="k"
        sessionId="sess-2"
        boardKey={null}
        refreshKey={0}
        onMessagingDisabled={onDisabled}
      />,
    );
    await waitFor(() => expect(onDisabled).toHaveBeenCalled());
    expect(container.querySelector("[data-testid=thread-view]")).toBeNull();
  });

  it("says so when the coordinator refuses the stored board key", async () => {
    routeFetch({
      "GET /messages/held": () => json({ error: "invalid_board_key" }, 403),
      "GET /messages": () => json({ error: "invalid_board_key" }, 403),
    });
    render(
      <ThreadView
        apiUrl="http://c"
        apiKey="k"
        sessionId="sess-2"
        boardKey="wrong"
        refreshKey={0}
        onMessagingDisabled={vi.fn()}
      />,
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      /board key was not accepted/i,
    );
  });

  it("reports messaging_disabled and renders nothing (scenario 9)", async () => {
    routeFetch({
      "GET /messages": () => json({ error: "messaging_disabled" }, 404),
    });
    const onDisabled = vi.fn();
    const { container } = render(
      <ThreadView
        apiUrl="http://c"
        apiKey="k"
        sessionId="sess-2"
        boardKey="b"
        refreshKey={0}
        onMessagingDisabled={onDisabled}
      />,
    );
    await waitFor(() => expect(onDisabled).toHaveBeenCalled());
    expect(container.querySelector("[data-testid=thread-view]")).toBeNull();
  });
});
