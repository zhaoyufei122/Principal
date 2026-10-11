import type { Account, Approval, Msg, SessionInfo } from "./types";

export type State = {
  accounts: Account[];
  refreshing: boolean;
  sessions: Record<string, SessionInfo>;
  telegram: { enabled: boolean; connected: boolean };
  approvals: Approval[];
  messages: Record<string, Msg[]>;
  activity: Record<string, string | null>;
  live: boolean;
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
};

export type Action =
  | { type: "state"; data: any }
  | { type: "accounts"; accounts: Account[] }
  | { type: "refreshing"; value: boolean }
  | { type: "history"; key: string; rows: Msg[] }
  | { type: "live"; value: boolean }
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
      if (!cur) return s;
      return {
        ...s,
        sessions: { ...s.sessions, [e.key]: { ...cur, state: e.state } },
        activity: e.state === "idle" ? { ...s.activity, [e.key]: null } : s.activity,
      };
    }
    case "agent_event": {
      const line = describe(e.event);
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
