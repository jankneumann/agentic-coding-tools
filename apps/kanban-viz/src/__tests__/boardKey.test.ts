import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import boardKeySource from "../lib/boardKey.ts?raw";
import { clearBoardKey, getBoardKey, setBoardKey } from "../lib/boardKey";

const win = window as unknown as Record<string, unknown>;

beforeEach(() => {
  delete win.__TAURI__;
  localStorage.clear();
});
afterEach(() => {
  delete win.__TAURI__;
});

describe("boardKey", () => {
  it("is null when nothing is stored", async () => {
    expect(await getBoardKey()).toBeNull();
  });

  it("keeps a pasted key in localStorage in the browser and can clear it", async () => {
    await setBoardKey("  pasted-key  ");
    expect(await getBoardKey()).toBe("pasted-key");
    expect(Object.values(localStorage)).toContain("pasted-key");
    await clearBoardKey();
    expect(await getBoardKey()).toBeNull();
  });

  it("ignores an empty paste", async () => {
    await setBoardKey("   ");
    expect(await getBoardKey()).toBeNull();
  });

  it("uses the OS keychain through Tauri and not localStorage", async () => {
    const invoke = vi.fn(async (cmd: string) =>
      cmd === "board_key_get" ? "kc-key" : undefined,
    );
    win.__TAURI__ = { core: { invoke } };
    expect(await getBoardKey()).toBe("kc-key");
    await setBoardKey("new-key");
    expect(invoke).toHaveBeenCalledWith("board_key_set", { key: "new-key" });
    expect(Object.values(localStorage)).not.toContain("new-key");
    await clearBoardKey();
    expect(invoke).toHaveBeenCalledWith("board_key_clear");
  });

  it("never reads the key from a build-time variable", () => {
    const src = boardKeySource;
    expect(src).not.toMatch(/import\.meta\.env/);
    expect(src).not.toMatch(/VITE_/);
    expect(src).not.toMatch(/console\./);
  });
});
