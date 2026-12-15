/** Everything the APP knows, in one place outside React.
 *
 *  Components read slices with useStore(selector) and re-render only when their slice changes; the functions in
 *  `act` are everything that changes it. Core's events are numbered: after a short disconnect core sends what was
 *  missed, and only when that is no longer possible is everything loaded again (resync).
 *
 *  A conversation is `rows` (its history, loaded in pages) plus, while a turn runs, `turns[key].steps` (the same
 *  shape, sent by core as they happen, whatever the CLI). When the turn ends its steps stay on screen until the
 *  history that replaces them has arrived, so nothing flickers.
 */
import { useRef, useSyncExternalStore } from "react";
import { isOpen, type Issue } from "./taskReview";
import { api, connectEvents, initApi } from "./api";
import type { Account, Approval, Attention, Catalog, Channels, Cli, CoreInfo, Lab, LabRow, Msg, Resource, Run, Sandbox,
              SessionInfo, Task, Turn, UpdateInfo } from "./types";

export const SECRETARY = "secretary";
export const labOfKey = (key: string) => (key.startsWith("lab:") ? key.split(":")[1] : null);
const TURN_END = new Set(["assistant", "error", "cancelled"]);
const PAGE = 120;

export type PendingFile = { id: string; name: string; preview?: string; path?: string; error?: string };
export type TaskFocus = { id?: number; review?: boolean; pendingFor?: string; issue?: Issue };

export type State = {
  info: CoreInfo | null;
  connected: boolean;
  synced: boolean;                  // the state has been read from core at least once
  accounts: Account[];
  refreshing: boolean;
  sessions: Record<string, SessionInfo>;
  channels: Channels;
  approvals: Approval[];
  attention: Attention[];
  clis: Cli[];                      // each vendor's command-line tool: installed, version, still compatible
  sandbox: Sandbox | null;          // whether read-only roles run under the system sandbox here
  labs: Lab[];
  catalog: Catalog;
  resources: Resource[];
  labRows: Record<string, LabRow[]>;
  labTasks: Record<string, Task[]>;
  taskFocus: TaskFocus | null;
  drafts: Record<string, { text?: string; files?: PendingFile[] }>;
  labRuns: Record<string, Run[]>;
  rows: Record<string, Msg[]>;      // the loaded part of each conversation (the role's current session)
  more: Record<string, boolean>;    // there is more of it further back
  turns: Record<string, Turn>;
  turnEnd: Record<string, { role: string; ts: number }>;
  update: UpdateInfo | null;
  // where you are
  view: string;                     // "hq" or a lab id
  pane: "page" | "chat";            // what the window shows beside the rail: that place, or one conversation
  target: string;                   // whose conversation it is (kept while a page is shown)
  viewing: string | null;           // an old session of the target, being read
  oldRows: Msg[];
  oldMore: boolean;
};

let state: State = {
  info: null, connected: false, synced: false, accounts: [], refreshing: false, sessions: {}, channels: {}, approvals: [], attention: [], clis: [], sandbox: null,
  labs: [], catalog: {}, resources: [], labRows: {}, labTasks: {}, taskFocus: null, drafts: {}, labRuns: {}, rows: {}, more: {}, turns: {}, turnEnd: {},
  update: null, view: "hq", pane: "page", target: SECRETARY, viewing: null, oldRows: [], oldMore: false,
};
const subs = new Set<() => void>();

export const getState = () => state;

/** Both secretary inputs address the same session. A replacement has its own draft, even in the same role.
 *  Codex can give the same session a new id during its first turn. */
export function draftKey(s: State, key: string) {
  const x = s.sessions[key];
  return key + "/" + (x?.session_aliases?.[x.session_id] ?? x?.session_id ?? "");
}
function set(patch: Partial<State> | ((s: State) => Partial<State>)) {
  const p = typeof patch === "function" ? patch(state) : patch;
  state = { ...state, ...p };
  subs.forEach((f) => f());
}
const subscribe = (f: () => void) => { subs.add(f); return () => { subs.delete(f); }; };

export function shallow<T>(a: T, b: T): boolean {
  if (Object.is(a, b)) return true;
  if (!a || !b || typeof a !== "object" || typeof b !== "object") return false;
  const ka = Object.keys(a as object), kb = Object.keys(b as object);
  return ka.length === kb.length && ka.every((k) => Object.is((a as any)[k], (b as any)[k]));
}

/** A slice of the state. The component re-renders when the slice changes by `equal` (identity; pass `shallow` for a
 *  selector that builds an object or an array). */
export function useStore<T>(selector: (s: State) => T, equal: (a: T, b: T) => boolean = Object.is): T {
  const last = useRef<{ s: State; sel: (s: State) => T; v: T } | null>(null);
  return useSyncExternalStore(subscribe, () => {
    const c = last.current;
    if (c && c.s === state && c.sel === selector) return c.v;
    const v = selector(state);
    last.current = { s: state, sel: selector, v: c && equal(c.v, v) ? c.v : v };
    return last.current.v;
  });
}

// ---------------------------------------------------------------- conversations
const anchor: Record<string, number> = {};   // rows older than this are settled; a refresh reloads from here on
const ask: Record<string, number> = {};      // the newest request per conversation: an older answer is dropped
const timers: Record<string, ReturnType<typeof setTimeout>> = {};
const idle = (key: string) => (state.sessions[key]?.state ?? "idle") === "idle";

function settle(key: string, rows: Msg[]) {
  // the finished turn is now in the history: its live copy goes
  const t = state.turns[key];
  const turns = t && (t.done || idle(key)) ? without(state.turns, key) : state.turns;
  const end = [...rows].reverse().find((m) => TURN_END.has(m.role));
  const known = state.turnEnd[key];
  const turnEnd = end && (!known || end.ts > known.ts) ? { ...state.turnEnd, [key]: { role: end.role, ts: end.ts } } : state.turnEnd;
  anchor[key] = rows.length ? (idle(key) ? rows[rows.length - 1].ts : Math.min(anchor[key] ?? Infinity, rows[0].ts)) : 0;
  return { turns, turnEnd };
}

function without<T>(o: Record<string, T>, key: string): Record<string, T> {
  const { [key]: _gone, ...rest } = o;
  return rest;
}

/** The newest page of a conversation (first look, or the role now has another session). */
async function loadHistory(key: string) {
  const n = (ask[key] = (ask[key] ?? 0) + 1);
  try {
    const page = await api.page(key, { limit: PAGE });
    if (ask[key] !== n) return;
    delete anchor[key];
    set((s) => ({ rows: { ...s.rows, [key]: page.rows }, more: { ...s.more, [key]: page.more }, ...settle(key, page.rows) }));
  } catch { /* core restarting; the next event tries again */ }
}

/** What was added or changed at the end of a conversation since it was last settled. */
async function refreshTail(key: string) {
  if (anchor[key] == null || !state.rows[key]) return loadHistory(key);
  const from = anchor[key], n = (ask[key] = (ask[key] ?? 0) + 1);
  try {
    const page = await api.page(key, { after: from });
    if (ask[key] !== n) return;
    set((s) => {
      const rows = [...(s.rows[key] ?? []).filter((m) => m.ts < from), ...page.rows];
      return { rows: { ...s.rows, [key]: rows }, ...settle(key, rows) };
    });
  } catch { /* as above */ }
}

function refreshSoon(key: string, ms = 120) {
  clearTimeout(timers[key]);
  timers[key] = setTimeout(() => refreshTail(key), ms);
}

async function loadOld(key: string, sessionId: string, before?: number) {
  try {
    const page = await api.page(key, { sessionId, limit: PAGE, before });
    if (state.target !== key || state.viewing !== sessionId) return;
    set((s) => ({ oldRows: before == null ? page.rows : [...page.rows, ...s.oldRows], oldMore: page.more }));
  } catch { set({ oldRows: [], oldMore: false }); }
}

// ---------------------------------------------------------------- events from core
let lastSeq = 0, boot = "", syncing = false, held: any[] = [];
let lastAccounts = 0;

function applyOps(t: Turn, e: any): Turn {
  const steps = t.steps.slice();
  for (const op of e.ops ?? []) {
    if (op.op === "put") steps[op.i] = op.step;
    else if (steps[op.i] && op.op === "add") steps[op.i] = { ...steps[op.i], text: steps[op.i].text + op.text };
    else if (steps[op.i] && op.op === "arg") {
      steps[op.i] = { ...steps[op.i], detail: { ...steps[op.i].detail, input: (steps[op.i].detail?.input ?? "") + op.text } };
    }
  }
  return { ...t, steps, activity: e.activity ?? null, phase: e.phase ?? null };
}

function apply(e: any) {
  const s = state;
  switch (e.type) {
    case "turn": {
      const t = s.turns[e.key] ?? { turn_id: e.turn_id, started: e.ts, steps: [], activity: null, phase: null,
                                    external: s.sessions[e.key]?.state === "external" };
      if (t.done) return;
      return set({ turns: { ...s.turns, [e.key]: applyOps(t, e) } });
    }
    case "session_state": {
      const cur = s.sessions[e.key];
      const labs = s.labs.map((l) => (l.roles.some((r) => r.key === e.key)
        ? { ...l, roles: l.roles.map((r) => (r.key === e.key ? { ...r, state: e.state, by: e.by } : r)) } : l));
      let turns = s.turns;
      if (e.state === "working") {
        turns = { ...turns, [e.key]: { turn_id: e.turn_id ?? "", started: e.started ?? e.ts, steps: [], activity: null, phase: null, external: false } };
      } else if (e.state === "external") {
        turns = { ...turns, [e.key]: { turn_id: "", started: e.ts, steps: [], activity: null, phase: null, external: true } };
      } else if (turns[e.key]) {
        // ended: an own turn keeps its steps until the history has them (if that conversation is loaded at all)
        turns = turns[e.key].external || !s.rows[e.key] ? without(turns, e.key)
          : { ...turns, [e.key]: { ...turns[e.key], done: true, activity: null } };
      }
      set({ labs, turns, sessions: cur ? { ...s.sessions, [e.key]: { ...cur, state: e.state, by: e.by, busy: e.state !== "idle",
                                                                        turn_started: e.started ?? null } } : s.sessions });
      if (e.state === "idle") {
        if (state.rows[e.key]) refreshSoon(e.key, 400);  // the turn's last message follows at once and brings it sooner
        if (Date.now() - lastAccounts > 60_000) act.refreshAccounts();  // quota moves with every turn
      }
      return tasksSoon(labOfKey(e.key));
    }
    case "message": {
      // the last words of whoever had the role before (a new person came in while it was answering): its own record
      if (e.former) return;
      const turnEnd = TURN_END.has(e.role) ? { ...s.turnEnd, [e.key]: { role: e.role, ts: e.ts } } : s.turnEnd;
      const live = e.role === "assistant" && s.turns[e.key]?.steps.length;  // already on screen as the turn's last step
      const row: Msg = { role: e.role, text: e.text, via: e.via, label: e.label, mid: e.mid, queued: e.queued, ts: e.ts, turn_id: e.turn_id };
      set({ turnEnd, rows: s.rows[e.key] && !live ? { ...s.rows, [e.key]: [...s.rows[e.key], row] } : s.rows });
      if (TURN_END.has(e.role) && state.rows[e.key]) refreshSoon(e.key);
      return;
    }
    case "history_changed":
      if (state.rows[e.key] && (e.key === s.target || anchor[e.key] != null)) refreshSoon(e.key);
      return;
    case "session_updated": {
      const was = s.sessions[e.key]?.session_id;
      set({ sessions: { ...s.sessions, [e.key]: { ...s.sessions[e.key], ...e.spec } } });
      if (was && e.spec?.session_id && was !== e.spec.session_id && state.rows[e.key]) loadHistory(e.key);  // another person now
      return;
    }
    case "console": {
      const cur = s.sessions[e.key];
      return cur ? set({ sessions: { ...s.sessions, [e.key]: { ...cur, console: e.console } } }) : undefined;
    }
    case "approval":
      set({ approvals: e.status === "pending" ? (s.approvals.some((x) => x.id === e.id) ? s.approvals : [...s.approvals, { id: e.id, info: e.info, ts: e.ts }])
                                              : s.approvals.filter((x) => x.id !== e.id) });
      return tasksSoon(labOfKey(e.info?.session_key ?? "") ?? s.view);
    case "attention": return set({ attention: e.items ?? [] });
    case "clis": return set({ clis: e.clis ?? [] });
    case "labs":
      set({ labs: e.labs });
      return void api.state().then((d) => set({ sessions: d.sessions ?? state.sessions })).catch(() => {});  // a new role has a new session
    case "lab_event": return set({ labRows: { ...s.labRows, [e.lab]: [...(s.labRows[e.lab] ?? []), e.row] } });
    case "lab_tasks": return setTasks(e.lab, e.tasks);
    case "lab_runs":
      tasksSoon(e.lab);
      return set({ labRuns: { ...s.labRuns, [e.lab]: e.runs } });
    case "resources": return set({ resources: e.resources });
    case "accounts":
      if (s.accounts.some((a) => a.dispatch_block) || e.accounts.some((a: Account) => a.dispatch_block)) refreshOpenBoards();
      return set({ accounts: e.accounts });
    case "channel": return set({ channels: { ...s.channels, [e.name]: { label: e.label, connected: e.connected } } });
    case "update": return set({ update: e.info });
    case "catalog": return void api.providers().then((catalog) => set({ catalog })).catch(() => {});
  }
}

/** The task board says what open tasks wait for; that moves with the roles' state and with approvals. */
function setTasks(lab: string, tasks: Task[]) {
  set((s) => ({ labTasks: { ...s.labTasks, [lab]: tasks } }));
}

/** An older fetch must not overwrite an event that arrived while it was in flight. */
async function loadTasks(lab: string) {
  const before = state.labTasks[lab];
  const tasks = await api.labTasks(lab);
  if (state.labTasks[lab] === before) setTasks(lab, tasks);
}

const taskTimers = new Map<string, ReturnType<typeof setTimeout>>();
function tasksSoon(lab: string | null) {
  if (!lab || lab === "hq" || (lab !== state.view && !state.labTasks[lab]?.some(isOpen))) return;
  clearTimeout(taskTimers.get(lab));
  taskTimers.set(lab, setTimeout(() => {
    taskTimers.delete(lab);
    loadTasks(lab).catch(() => {});
  }, 400));
}

// Time alone can bring a task into the secretary's brief. Only refresh boards with unfinished work.
function refreshOpenBoards() {
  for (const l of state.labs) {
    if (state.labTasks[l.id]?.some(isOpen)) tasksSoon(l.id);
  }
}

function onWire(e: any) {
  if (e.type === "hello") {
    if (e.resync || e.boot !== boot) resync();
    return;
  }
  if (syncing) return void held.push(e);
  if (e.seq) {
    if (e.seq <= lastSeq) return;                      // already known (sent again after a reconnect)
    if (e.seq > lastSeq + 1) return void resync();     // something was dropped on the way: start over
    lastSeq = e.seq;
  }
  apply(e);
}

/** Load everything again: first connect, a restarted core, or more missed than core still keeps. */
async function resync() {
  if (syncing) return;
  syncing = true;
  held = [];
  try {
    const d = await api.state();
    lastSeq = d.seq ?? 0;
    boot = d.boot ?? "";
    const turns: Record<string, Turn> = {};
    for (const [key, t] of Object.entries<any>(d.live ?? {})) turns[key] = { ...t, steps: t.steps ?? [] };
    set({ sessions: d.sessions ?? {}, channels: d.channels ?? state.channels, approvals: d.approvals ?? [], attention: d.attention ?? [], clis: d.clis ?? state.clis, sandbox: d.sandbox ?? state.sandbox, turns, synced: true });
    // each on its own: a model list that cannot be read must not leave the labs looking gone
    api.providers().then((catalog) => set({ catalog })).catch(() => {});
    api.accounts().then((accounts) => set({ accounts })).catch(() => {});
    set({ labs: await api.labs(), labTasks: {} });
    api.resources().then((r) => set({ resources: r.resources })).catch(() => {});
    for (const key of Object.keys(state.rows)) delete anchor[key];  // whatever was loaded may be stale
    set({ rows: {}, more: {} });
    loadHistory(state.target);
    if (state.view !== "hq") loadLab(state.view);
  } catch { /* core restarting; the socket reconnects and asks again */ }
  finally {
    syncing = false;
    const queue = held;
    held = [];
    for (const e of queue) {
      if (e.seq && e.seq <= lastSeq) continue;
      if (e.seq) lastSeq = e.seq;
      apply(e);
    }
  }
}

function loadLab(lab: string) {
  api.labTranscript(lab).then((rows) => set((s) => ({ labRows: { ...s.labRows, [lab]: rows } }))).catch(() => {});
  loadTasks(lab).catch(() => {});
  api.labRuns(lab).then((runs) => set((s) => ({ labRuns: { ...s.labRuns, [lab]: runs } }))).catch(() => {});
}

let started = false;
/** Find core and follow it. Returns what stops following (the root component's cleanup). */
export function startStore(): () => void {
  if (started) return () => {};
  started = true;
  let stop = () => {};
  initApi().then((info) => {
    set({ info });
    if (!info || "error" in info) return;
    api.update().then((update) => set({ update })).catch(() => {});
    stop = connectEvents(onWire, () => set({ connected: true }), () => set({ connected: false }),
                         () => (boot ? `since=${lastSeq}&boot=${boot}` : ""));
  }).catch((e) => set({ info: { error: String(e) } }));
  const timer = setInterval(refreshOpenBoards, 5 * 60_000);
  return () => {
    clearInterval(timer);
    taskTimers.forEach(clearTimeout);
    taskTimers.clear();
    stop();
    started = false;
  };
}

// ---------------------------------------------------------------- what you do
export const act = {
  /** Open someone's conversation: it takes the place of the page. A lab member's lab becomes the place you go
   *  back to (the secretary's is headquarters). `open: false` only changes whose conversation would open. */
  pick(key: string, open = true) {
    const lab = labOfKey(key);
    const view = lab ?? (open ? "hq" : state.view);
    if (lab && lab !== state.view) loadLab(lab);
    set({ target: key, viewing: null, oldRows: [], oldMore: false, view, ...(open ? { pane: "chat" as const, taskFocus: null } : {}) });
    refreshTail(key);
  },
  /** A lab's page. */
  openLab(id: string, taskFocus: TaskFocus | null = null) {
    set({ view: id, pane: "page", taskFocus });
    loadLab(id);
  },
  focusTasks(taskFocus: TaskFocus) { set({ taskFocus }); },
  home() { set({ view: "hq", pane: "page", taskFocus: null }); },
  setDraft(id: string, text: string, expected?: string) {
    const draft = state.drafts[id];
    if (expected !== undefined && (draft?.text ?? "") !== expected) return;
    set({ drafts: { ...state.drafts, [id]: { ...draft, text } } });
  },
  editFiles(id: string, update: (files: PendingFile[]) => PendingFile[]) {
    const draft = state.drafts[id], old = draft?.files ?? [];
    const files = update(old);
    for (const f of old) if (f.preview && !files.some((x) => x.id === f.id)) URL.revokeObjectURL(f.preview);
    set({ drafts: { ...state.drafts, [id]: { ...draft, files } } });
  },
  /** Read an old session of the target (null: back to the current one). */
  viewSession(sessionId: string | null) {
    set({ viewing: sessionId, oldRows: [], oldMore: false });
    if (sessionId) loadOld(state.target, sessionId);
  },
  /** One more page further back in the conversation on screen. */
  async loadOlder() {
    const key = state.target;
    if (state.viewing) return loadOld(key, state.viewing, state.oldRows[0]?.ts);
    const first = state.rows[key]?.[0];
    if (!first) return;
    try {
      const page = await api.page(key, { limit: PAGE, before: first.ts });
      set((s) => ({ rows: { ...s.rows, [key]: [...page.rows, ...(s.rows[key] ?? [])] }, more: { ...s.more, [key]: page.more } }));
    } catch { /* stays as it is */ }
  },
  reload(key: string) { return loadHistory(key); },
  send: (key: string, text: string, attachments: string[] = []) => api.send(key, text, attachments),
  cancel: (key: string) => api.cancel(key).catch(() => {}),
  patch: (key: string, body: { model?: string; effort?: string }) => api.patch(key, body).catch(() => {}),
  decide: (id: string, ok: boolean) => api.decide(id, ok).catch(() => {}),
  answer: (id: string, text: string) => api.attention(id, "answer", text),
  retry: (id: string) => api.attention(id, "retry"),
  dismiss: (id: string) => api.attention(id, "dismiss").catch(() => {}),
  async refreshAccounts(force = false) {
    lastAccounts = Date.now();
    set({ refreshing: true });
    try { set({ accounts: await api.refreshAccounts(force) }); } catch { /* keep the last numbers */ }
    finally { set({ refreshing: false }); }
  },
  reorderLabs(ids: string[]) {
    set((s) => ({ labs: [...ids.map((id) => s.labs.find((l) => l.id === id)!).filter(Boolean), ...s.labs.filter((l) => !ids.includes(l.id))] }));
  },
  setUpdate(update: UpdateInfo | null) { set({ update }); },
  loadTasks,
  /** After something that changes sessions without an event of its own (a vendor switch). */
  syncSessions: () => api.state().then((d) => set({ sessions: d.sessions ?? state.sessions })).catch(() => {}),
};

// ---------------------------------------------------------------- derived
/** How one role looks everywhere: working, waiting for you, or nothing. */
export type Mood = "work" | "wait" | "idle";
export function moodOf(s: Pick<State, "approvals" | "attention">, key: string, state_: string | undefined): Mood {
  if (s.approvals.some((a) => a.info.session_key === key) || s.attention.some((a) => a.key === key)) return "wait";
  return state_ && state_ !== "idle" ? "work" : "idle";
}
export const needCount = (s: Pick<State, "approvals" | "attention">) => s.approvals.length + s.attention.length;

/** The conversation on screen: the loaded history, with the running turn's steps in place of what the CLI's file
 *  already holds of it. */
export function threadOf(rows: Msg[], turn: Turn | undefined): Msg[] {
  if (!turn || turn.external || !turn.steps.length) return rows;
  const own = new Set(["user", "system", "changes", "command", "sent", "error", "cancelled"]);
  return [...rows.filter((m) => own.has(m.role) || m.ts < turn.started - 1), ...turn.steps];
}
