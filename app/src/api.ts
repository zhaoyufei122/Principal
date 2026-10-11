import type { Account, CoreInfo, Msg } from "./types";

declare global {
  interface Window {
    principal: { coreInfo: () => Promise<CoreInfo>; onCoreExit: (cb: (code: number) => void) => void };
  }
}

let port = 0;
let token = "";

export async function initApi(): Promise<CoreInfo> {
  const info = await window.principal.coreInfo();
  if (info && "port" in info) {
    port = info.port;
    token = info.token;
  }
  return info;
}

async function req<T>(method: string, path: string, body?: unknown): Promise<T> {
  const r = await fetch(`http://127.0.0.1:${port}${path}`, {
    method,
    headers: { "Content-Type": "application/json", "X-Lab-Token": token },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!r.ok) throw new Error(`${method} ${path}: ${r.status} ${await r.text()}`);
  return r.json() as Promise<T>;
}

export const api = {
  state: () => req<any>("GET", "/api/state"),
  accounts: () => req<Account[]>("GET", "/api/accounts"),
  refreshAccounts: () => req<Account[]>("POST", "/api/accounts/refresh"),
  history: (key: string) => req<Msg[]>("GET", `/api/sessions/${encodeURIComponent(key)}/history?limit=300`),
  send: (key: string, text: string) => req("POST", `/api/sessions/${encodeURIComponent(key)}/message`, { text }),
  cancel: (key: string) => req("POST", `/api/sessions/${encodeURIComponent(key)}/cancel`),
  patch: (key: string, body: { model?: string; effort?: string }) =>
    req("PATCH", `/api/sessions/${encodeURIComponent(key)}`, body),
  decide: (id: string, ok: boolean) => req("POST", `/api/approval/${id}`, { ok }),
};

/** Live events from core; reconnects on its own. onOpen fires on every (re)connect so callers can resync. */
export function connectEvents(onEvent: (e: any) => void, onOpen: () => void, onClose: () => void) {
  let ws: WebSocket | null = null;
  let stopped = false;
  let delay = 500;
  const open = () => {
    ws = new WebSocket(`ws://127.0.0.1:${port}/ws?token=${encodeURIComponent(token)}`);
    ws.onopen = () => { delay = 500; onOpen(); };
    ws.onmessage = (m) => { try { onEvent(JSON.parse(m.data)); } catch { /* ignore malformed */ } };
    ws.onclose = () => {
      onClose();
      if (!stopped) setTimeout(open, (delay = Math.min(delay * 2, 8000)));
    };
  };
  open();
  return () => { stopped = true; ws?.close(); };
}
