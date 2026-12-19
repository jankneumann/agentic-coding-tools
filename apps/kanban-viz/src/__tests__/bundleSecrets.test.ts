// @vitest-environment node
/**
 * The board key must never reach a built bundle (design D7; spec scenario
 * coordinator-kanban-viz.14). This test builds the app in memory (no files are
 * written) with a canary `VITE_BOARD_KEY` in the environment, the way a
 * `.env.local` would supply it, and fails if the canary or the variable name
 * appears in any emitted chunk.
 */
import { build } from "vite";
import { afterEach, describe, expect, it } from "vitest";

const proc = (globalThis as unknown as {
  process: { env: Record<string, string | undefined> };
}).process;

afterEach(() => {
  delete proc.env["VITE_BOARD_KEY"];
});

describe("built bundle", () => {
  it("contains no board key", async () => {
    const canary = `canary-board-key-${Math.random().toString(36).slice(2)}`;
    proc.env["VITE_BOARD_KEY"] = canary;
    const root = decodeURIComponent(new URL("../..", import.meta.url).pathname);
    const out = (await build({
      root,
      logLevel: "silent",
      build: { write: false },
    })) as unknown;
    const outputs = (Array.isArray(out) ? out : [out]).flatMap(
      (o) => (o as { output: { type: string; code?: string; source?: unknown }[] }).output,
    );
    expect(outputs.length).toBeGreaterThan(0);
    for (const o of outputs) {
      const text = o.type === "chunk" ? o.code : String(o.source ?? "");
      expect(text).not.toContain(canary);
      expect(text).not.toContain("VITE_BOARD_KEY");
    }
  }, 120_000);
});
