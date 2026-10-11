import type { Account, Approval, Catalog, Lab, LabRow, Msg, SessionInfo, Task } from "./types";

export type State = {
  accounts: Account[];
  refreshing: boolean;
  sessions: Record<string, SessionInfo>;
  telegram: { enabled: boolean; connected: boolean };
  approvals: Approval[];
  messages: Record<string, Msg[]>;
  activity: Record<string, string | null>;
  live: boolean;
  labs: Lab[];
  catalog: Catalog;
  labRows: Record<string, LabRow[]>;
  labTasks: Record<string, Task[]>;
};

export const initialState: State = {
  accounts: [],
  refreshing: false,
  sessions: {},
  telegram: { enabled: false, connected: false },
  approvals: [],
  messages: {},
  activity: {},
  live: false,
  labs: [],
  catalog: {},
  labRows: {},
  labTasks: {},
};

export type Action =
  | { type: "state"; data: any }
  | { type: "accounts"; accounts: Account[] }
  | { type: "refreshing"; value: boolean }
  | { type: "history"; key: string; rows: Msg[] }
  | { type: "live"; value: boolean }
  | { type: "labs"; labs: Lab[] }
  | { type: "catalog"; catalog: Catalog }
  | { type: "labRows"; lab: string; rows: LabRow[] }
  | { type: "labTasks"; lab: string; tasks: Task[] }
  | { type: "event"; event: any };

const base = (p?: string) => (p ? p.split("/").pop() || p : "");

/** One line describing what an agent is doing right now, from its raw stream event. */
export function describe(ev: any): string | null {
  if (ev?.type === "system" && ev.subtype === "init") return "准备中…";
  if (ev?.type !== "assistant") return null;
  for (const c of ev.message?.content ?? []) {
    if (c.type === "tool_use") {
      const i = c.input || {};
      switch (c.name) {
        case "Bash": return `运行：${i.description || i.command || ""}`;
        case "Read": return `读取：${base(i.file_path)}`;
        case "Write":
        case "Edit": return `修改：${base(i.file_path)}`;
        case "Grep":
        case "Glob": return `搜索：${i.pattern || ""}`;
        case "WebSearch": return `搜索网页：${i.query || ""}`;
        case "WebFetch": return "打开网页";
        default: return `使用 ${c.name}`;
      }
    }
    if (c.type === "thinking") return "思考中…";
    if (c.type === "text") return "整理回复…";
  }
  return null;
}

/** Same, for Codex's event stream. */
export function describeCodex(ev: any): string | null {
  const item = ev?.item;
  if (ev?.type === "turn.started") return "准备中…";
  if (!item) return null;
  switch (item.type) {
    case "reasoning": return "思考中…";
    case "command_execution": return `运行：${item.command ?? ""}`;
    case "file_change": return "修改文件";
    case "web_search": return `搜索网页：${item.query ?? ""}`;
    case "agent_message": return "整理回复…";
    default: return null;
  }
}

export function reducer(s: State, a: Action): State {
  switch (a.type) {
    case "state":
      return {
        ...s,
        sessions: a.data.sessions ?? {},
        telegram: a.data.telegram ?? s.telegram,
        approvals: a.data.approvals ?? [],
      };
    case "accounts":
      return { ...s, accounts: a.accounts };
    case "refreshing":
      return { ...s, refreshing: a.value };
    case "history":
      return { ...s, messages: { ...s.messages, [a.key]: a.rows } };
    case "live":
      return { ...s, live: a.value };
    case "labs":
      return { ...s, labs: a.labs };
    case "catalog":
      return { ...s, catalog: a.catalog };
    case "labRows":
      return { ...s, labRows: { ...s.labRows, [a.lab]: a.rows } };
    case "labTasks":
      return { ...s, labTasks: { ...s.labTasks, [a.lab]: a.tasks } };
    case "event":
      return onEvent(s, a.event);
  }
}

function onEvent(s: State, e: any): State {
  switch (e.type) {
    case "message": {
      const row: Msg = { role: e.role, text: e.text, via: e.via, label: e.label, ts: e.ts, turn_id: e.turn_id };
      return { ...s, messages: { ...s.messages, [e.key]: [...(s.messages[e.key] ?? []), row] } };
    }
    case "session_state": {
      const cur = s.sessions[e.key];
      const labs = s.labs.map((l) => ({ ...l, roles: l.roles.map((r) => (r.key === e.key ? { ...r, state: e.state } : r)) }));
      return {
        ...s,
        labs,
        sessions: cur ? { ...s.sessions, [e.key]: { ...cur, state: e.state } } : s.sessions,
        activity: e.state === "idle" ? { ...s.activity, [e.key]: null } : s.activity,
      };
    }
    case "labs":
      return { ...s, labs: e.labs };
    case "lab_event":
      return { ...s, labRows: { ...s.labRows, [e.lab]: [...(s.labRows[e.lab] ?? []), e.row] } };
    case "lab_tasks":
      return { ...s, labTasks: { ...s.labTasks, [e.lab]: e.tasks } };
    case "agent_event": {
      const line = describe(e.event) ?? describeCodex(e.event);
      return line ? { ...s, activity: { ...s.activity, [e.key]: line } } : s;
    }
    case "approval":
      if (e.status === "pending") {
        return s.approvals.some((x) => x.id === e.id) ? s : { ...s, approvals: [...s.approvals, { id: e.id, info: e.info, ts: e.ts }] };
      }
      return { ...s, approvals: s.approvals.filter((x) => x.id !== e.id) };
    case "accounts":
      return { ...s, accounts: e.accounts };
    case "telegram":
      return { ...s, telegram: { ...s.telegram, connected: e.status === "connected" } };
    case "session_updated":
      return { ...s, sessions: { ...s.sessions, [e.key]: { ...s.sessions[e.key], ...e.spec } } };
    default:
      return s;
  }
}
