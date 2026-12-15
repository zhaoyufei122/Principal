import type { About, Account, Catalog, Command, CoreInfo, Lab, LabRow, Page, Resource, Role, Run, Settings, Task, UpdateInfo } from "./types";

declare global {
  interface Window {
    principal: {
      coreInfo: () => Promise<CoreInfo>;
      onCoreExit: (cb: (code: number) => void) => void;
      pickFolder: () => Promise<string | null>;
      relaunch: () => Promise<void>;
      win?: { minimize: () => void; toggleMaximize: () => void; close: () => void; onState: (cb: (maximized: boolean) => void) => () => void };
      /** How many things wait for you (tray icon, taskbar badge) and, when one is new, a desktop notice about it. */
      attention?: (a: { count: number; icon?: string; notice?: { title: string; body: string } }) => void;
      onShow?: (cb: (what: string) => void) => () => void;
    };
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
  settings: () => req<Settings>("GET", "/api/settings"),
  update: (force = false) => req<UpdateInfo>("GET", `/api/update${force ? "?force=true" : ""}`),
  applyUpdate: () => req<{ ok: boolean; version?: string; error?: string }>("POST", "/api/update/apply"),
  about: () => req<About>("GET", "/api/about"),
  saveSettings: (body: Record<string, unknown>) => req<Settings>("POST", "/api/settings", body),
  accounts: () => req<Account[]>("GET", "/api/accounts"),
  refreshAccounts: (force = false) => req<Account[]>("POST", `/api/accounts/refresh${force ? "?force=true" : ""}`),
  /** A part of a conversation: the newest rows, the rows before a time (scrolling up), or all from a time on. */
  page: (key: string, o: { sessionId?: string | null; limit?: number; before?: number; after?: number } = {}) =>
    req<Page>("GET", `/api/sessions/${encodeURIComponent(key)}/history?limit=${o.limit ?? 120}`
      + (o.sessionId ? `&session_id=${o.sessionId}` : "") + (o.before != null ? `&before=${o.before}` : "")
      + (o.after != null ? `&after=${o.after}` : "")),
  /** Something that waits for you: answer a question, have a failed turn picked up again, or put it away. */
  attention: (id: string, action: "answer" | "retry" | "dismiss", text = "") => req("POST", `/api/attention/${id}`, { action, text }),
  send: (key: string, text: string, attachments: string[] = []) =>
    req("POST", `/api/sessions/${encodeURIComponent(key)}/message`, { text, attachments }),
  commands: (key: string) => req<Command[]>("GET", `/api/sessions/${encodeURIComponent(key)}/commands`),
  command: (key: string, text: string) =>
    req<{ text?: string; switch?: "term" }>("POST", `/api/sessions/${encodeURIComponent(key)}/command`, { text }),
  cancel: (key: string) => req("POST", `/api/sessions/${encodeURIComponent(key)}/cancel`),
  patch: (key: string, body: { model?: string; effort?: string }) =>
    req("PATCH", `/api/sessions/${encodeURIComponent(key)}`, body),
  decide: (id: string, ok: boolean) => req("POST", `/api/approval/${id}`, { ok }),
  console: (key: string, on: boolean) => req("POST", `/api/sessions/${encodeURIComponent(key)}/console`, { on }),
  switchVendor: (key: string, body: { provider: string; model: string; effort: string; handoff: boolean }) =>
    req<{ ok: boolean; handoff: boolean }>("POST", `/api/sessions/${encodeURIComponent(key)}/switch`, body),
  labOrder: (ids: string[]) => req("POST", "/api/labs/order", { ids }),
  resources: () => req<{ resources: Resource[]; kinds: Record<string, string>; keys: string[] }>("GET", "/api/resources"),
  saveResource: (body: Record<string, unknown>) => req<Resource>("POST", "/api/resources", body),
  removeResource: (id: string) => req("DELETE", `/api/resources/${id}`),
  saveRobot: (body: Record<string, unknown>) => req<Resource>("POST", "/api/robots", body),
  checkResources: (id?: string) => req<{ resources: Resource[] }>("POST", `/api/resources/check${id ? `?rid=${id}` : ""}`),
  /** Take back one use of a resource (`lease`), or all of them. */
  releaseResource: (id: string, lease?: string) =>
    req("POST", `/api/resources/${id}/release${lease ? `?lease=${encodeURIComponent(lease)}` : ""}`),
  resourceHistory: (id: string) => req<{ ts: number; who: string; what: string; detail: string }[]>("GET", `/api/resources/${id}/history`),
  providers: () => req<Catalog>("GET", "/api/providers"),
  labs: () => req<Lab[]>("GET", "/api/labs"),
  /** Who each template would start with besides the PI, on the CLIs this computer has (`was`: the vendor it
   *  would have had, not installed here). */
  labTemplates: (provider: string, model: string) =>
    req<Record<string, (Pick<Role, "id" | "title" | "kind" | "provider" | "model" | "effort"> & { was?: string })[]>>(
      "GET", `/api/labs/templates?provider=${encodeURIComponent(provider)}&model=${encodeURIComponent(model)}`),
  createLab: (body: { name: string; mode: "new" | "import"; path?: string; template: string; pi: { provider: string; model: string; effort: string } }) =>
    req<Lab>("POST", "/api/labs", body),
  removeLab: (id: string) => req("DELETE", `/api/labs/${id}`),
  addRole: (lab: string, body: { title: string; kind: string; duty: string; provider: string; model: string; effort: string;
                                  session_id?: string; session_title?: string }) =>
    req<Role>("POST", `/api/labs/${lab}/roles`, body),
  patchRole: (lab: string, role: string, body: { title?: string; duty?: string }) =>
    req<Role>("PATCH", `/api/labs/${lab}/roles/${role}`, body),
  /** Sessions of one CLI already in the lab's folder, for a new member to carry on. */
  labSessions: (lab: string, provider: string) =>
    req<{ id: string; title: string; updated: number; in_use: boolean }[]>("GET", `/api/labs/${lab}/sessions/${provider}`),
  removeRole: (lab: string, role: string) => req("DELETE", `/api/labs/${lab}/roles/${role}`),
  suspendRole: (lab: string, role: string, suspended: boolean) =>
    req("POST", `/api/labs/${lab}/roles/${role}/suspension`, { suspended }),
  /** A new person in the role; the current one writes a handover first unless handoff is false. */
  replace: (key: string, handoff: boolean) =>
    req<{ ok: boolean; tenure: number; handoff: boolean }>("POST", `/api/sessions/${encodeURIComponent(key)}/rotate`, { handoff }),
  labTranscript: (lab: string) => req<LabRow[]>("GET", `/api/labs/${lab}/transcript?limit=300`),
  labTasks: (lab: string) => req<Task[]>("GET", `/api/labs/${lab}/tasks`),
  undo: (lab: string, before: string, after: string, paths?: string[]) =>
    req<{ undone: string[]; kept: string[] }>("POST", "/api/checkpoints/undo", { lab, before, after, paths }),
  taskVerdict: (lab: string, task: number, verdict: "accept" | "reject" | "resend", text = "") =>
    req<{ text: string }>("POST", `/api/labs/${lab}/tasks/${task}/${verdict}`, { text }),
  manageTask: (lab: string, t: Task, action: "archive" | "pause" | "resume" | "transfer" | "remind" | "handover" | "check", target = "", text = "") =>
    req<{ text: string; task?: number }>("POST", `/api/labs/${lab}/tasks/${t.id}/${action}`, { revision: t.revision, target, text }),
  protect: (lab: string, path: string, on: boolean) => req("POST", `/api/labs/${lab}/protect`, { path, on }),
  labRuns: (lab: string) => req<Run[]>("GET", `/api/labs/${lab}/runs`),
  runLog: (lab: string, run: number, lines = 200) => req<{ text: string }>("GET", `/api/labs/${lab}/runs/${run}/log?lines=${lines}`),
  stopRun: (lab: string, run: number) => req<{ text: string }>("POST", `/api/labs/${lab}/runs/${run}/stop`),
  candidates: (lab: string, role: string) =>
    req<{ id: string; title: string; updated: number; in_use: boolean }[]>("GET", `/api/labs/${lab}/roles/${role}/candidates`),
  adopt: (lab: string, role: string, session_id: string, title: string) =>
    req("POST", `/api/labs/${lab}/roles/${role}/adopt`, { session_id, title }),
};

/** Upload one file (raw body); core stores it in data/inbox and returns its path. */
export async function upload(file: Blob, name: string): Promise<{ path: string; name: string; size: number }> {
  const r = await fetch(`http://127.0.0.1:${port}/api/upload?name=${encodeURIComponent(name)}`, {
    method: "POST", headers: { "X-Lab-Token": token }, body: file,
  });
  if (!r.ok) throw new Error(`上传失败：${r.status} ${await r.text()}`);
  return r.json();
}

/** URL the page can show for a file in data/inbox (img tags cannot send headers, so the token rides along). */
export const fileUrl = (path: string) =>
  `http://127.0.0.1:${port}/api/file?path=${encodeURIComponent(path)}&token=${encodeURIComponent(token)}`;

/** WebSocket of a role's always-on terminal: raw output out, keystrokes and size in. */
export const consoleUrl = (key: string) =>
  `ws://127.0.0.1:${port}/ws/console/${encodeURIComponent(key)}?token=${encodeURIComponent(token)}`;
export const shellUrl = (rid: string) =>
  `ws://127.0.0.1:${port}/ws/shell/${encodeURIComponent(rid)}?token=${encodeURIComponent(token)}`;

/** Error text from core (FastAPI puts it in "detail"). */
export function errorText(e: unknown): string {
  const m = String((e as Error)?.message ?? e).match(/\{"detail":"(.*)"\}$/);
  return m ? JSON.parse(`"${m[1]}"`) : String((e as Error)?.message ?? e);
}

/** Live events from core; reconnects on its own. `since` says which events are already known ("since=41&boot=ab12"):
 *  core then sends only what was missed, in a "hello" event saying whether everything must be loaded again. */
export function connectEvents(onEvent: (e: any) => void, onOpen: () => void, onClose: () => void, since: () => string = () => "") {
  let ws: WebSocket | null = null;
  let stopped = false;
  let delay = 500;
  const open = () => {
    ws = new WebSocket(`ws://127.0.0.1:${port}/ws?token=${encodeURIComponent(token)}${since() ? `&${since()}` : ""}`);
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
