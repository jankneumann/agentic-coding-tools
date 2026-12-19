/**
 * The person's board key (design D7): proves a message post or release is from
 * a person. Stored in the OS keychain under Tauri, or pasted by the person and
 * kept in localStorage in the browser.
 *
 * It is NEVER read from a build-time variable (it would land in the bundle),
 * and callers must never render or log it.
 */
import { isTauri } from "./runtime";

const STORAGE_SLOT = "kanban-viz.board-key";

type Invoke = (cmd: string, args?: Record<string, unknown>) => Promise<unknown>;

function tauriInvoke(): Invoke {
  const t = (window as unknown as { __TAURI__?: { core?: { invoke?: Invoke } } })
    .__TAURI__;
  const invoke = t?.core?.invoke;
  if (!invoke) throw new Error("Tauri invoke is not available");
  return invoke;
}

export async function getBoardKey(): Promise<string | null> {
  if (isTauri()) {
    const v = await tauriInvoke()("board_key_get");
    return typeof v === "string" && v ? v : null;
  }
  return localStorage.getItem(STORAGE_SLOT) || null;
}

export async function setBoardKey(key: string): Promise<void> {
  const trimmed = key.trim();
  if (!trimmed) return;
  if (isTauri()) {
    await tauriInvoke()("board_key_set", { key: trimmed });
    return;
  }
  localStorage.setItem(STORAGE_SLOT, trimmed);
}

export async function clearBoardKey(): Promise<void> {
  if (isTauri()) {
    await tauriInvoke()("board_key_clear");
    return;
  }
  localStorage.removeItem(STORAGE_SLOT);
}
