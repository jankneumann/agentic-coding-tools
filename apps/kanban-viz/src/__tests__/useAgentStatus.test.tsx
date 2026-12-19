import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useAgentStatus } from "../hooks/useAgentStatus";
import { headersOf, json, routeFetch, session, status } from "./agentsFixtures";

beforeEach(() => vi.useFakeTimers({ shouldAdvanceTime: true }));
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  Object.defineProperty(document, "hidden", { value: false, configurable: true });
});

describe("useAgentStatus", () => {
  it("reads /status/agents with the API key and no board key, then polls every 5s", async () => {
    const f = routeFetch({
      "GET /status/agents": () => json(status([session()])),
    });
    const { result } = renderHook(() =>
      useAgentStatus({ apiUrl: "http://c", apiKey: "secret" }),
    );
    await waitFor(() => expect(result.current.data).not.toBeNull());
    const headers = headersOf(f.mock.calls[0]![1] as RequestInit);
    expect(headers["Authorization"]).toBe("Bearer secret");
    expect(headers["X-Board-Key"]).toBeUndefined();
    expect(f).toHaveBeenCalledTimes(1);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5000);
    });
    expect(f).toHaveBeenCalledTimes(2);
  });

  it("does not poll while the document is hidden and refreshes when visible again", async () => {
    const f = routeFetch({
      "GET /status/agents": () => json(status([session()])),
    });
    renderHook(() => useAgentStatus({ apiUrl: "http://c", apiKey: "k" }));
    await waitFor(() => expect(f).toHaveBeenCalledTimes(1));
    Object.defineProperty(document, "hidden", { value: true, configurable: true });
    await act(async () => {
      document.dispatchEvent(new Event("visibilitychange"));
      await vi.advanceTimersByTimeAsync(15000);
    });
    expect(f).toHaveBeenCalledTimes(1);
    Object.defineProperty(document, "hidden", { value: false, configurable: true });
    await act(async () => {
      document.dispatchEvent(new Event("visibilitychange"));
    });
    await waitFor(() => expect(f).toHaveBeenCalledTimes(2));
  });

  it("keeps the last data and reports the error when a refresh fails", async () => {
    let n = 0;
    routeFetch({
      "GET /status/agents": () =>
        ++n === 1 ? json(status([session()])) : json({}, 503),
    });
    const { result } = renderHook(() =>
      useAgentStatus({ apiUrl: "http://c", apiKey: "k" }),
    );
    await waitFor(() => expect(result.current.data).not.toBeNull());
    const at = result.current.lastSuccessAt;
    expect(at).not.toBeNull();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5000);
    });
    await waitFor(() => expect(result.current.error).not.toBeNull());
    expect(result.current.data).not.toBeNull();
    expect(result.current.lastSuccessAt).toEqual(at);
  });

  it("stops polling on unmount", async () => {
    const f = routeFetch({
      "GET /status/agents": () => json(status([session()])),
    });
    const { unmount } = renderHook(() =>
      useAgentStatus({ apiUrl: "http://c", apiKey: "k" }),
    );
    await waitFor(() => expect(f).toHaveBeenCalledTimes(1));
    unmount();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(20000);
    });
    expect(f).toHaveBeenCalledTimes(1);
  });
});
