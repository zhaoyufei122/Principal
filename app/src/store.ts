import { trackPhase, type PhaseTrack } from "./secretary";
import type { Account, Approval, Catalog, Channels, Lab, LabRow, Msg, Resource, Run, SessionInfo, Task } from "./types";

export type State = {
  accounts: Account[];
  refreshing: boolean;
  sessions: Record<string, SessionInfo>;
  channels: Channels; // chat apps that are on (Telegram, 飞书)
  approvals: Approval[];
  messages: Record<string, Msg[]>;
  activity: Record<string, string | null>;
  live: boolean;
  labs: Lab[];
  catalog: Catalog;
  labRows: Record<string, LabRow[]>;
  labTasks: Record<string, Task[]>;
  labRuns: Record<string, Run[]>;
  turns: Record<string, Live>; // the turn in progress per session, built from streamed events
  phase: Record<string, PhaseTrack>;                     // what the running turn is doing, by kind (secretary.ts)
  turnEnd: Record<string, { role: string; ts: number }>; // how each session's last turn ended, and when
  resources: Resource[];                                 // the company's equipment (core/resources.py)
};

/** The running turn: thinking, text and tool steps in order, with stream block index -> step. */
export type Live = { steps: Msg[]; idx: Record<number, number>; started?: number };

export const initialState: State = {
  accounts: [],
  refreshing: false,
  sessions: {},
  channels: {},
  approvals: [],
  messages: {},
  activity: {},
  live: false,
  labs: [],
  catalog: {},
  labRows: {},
  labTasks: {},
  labRuns: {},
  turns: {},
  phase: {},
  turnEnd: {},
  resources: [],
};

export type Action =
  | { type: "state"; data: any }
  | { type: "accounts"; accounts: Account[] }
  | { type: "refreshing"; value: boolean }
  | { type: "history"; key: string; rows: Msg[] }
  | { type: "live"; value: boolean }
  | { type: "labs"; labs: Lab[] }
  | { type: "resources"; resources: Resource[] }
  | { type: "catalog"; catalog: Catalog }
  | { type: "labRows"; lab: string; rows: LabRow[] }
  | { type: "labTasks"; lab: string; tasks: Task[] }
  | { type: "labRuns"; lab: string; runs: Run[] }
  | { type: "event"; event: any };

const TURN_END = new Set(["assistant", "error", "cancelled"]);

const base = (p?: string) => (p ? p.split("/").pop() || p : "");

/** One-line summary of a Claude tool call (same wording as core/history.py). */
export function toolSummary(name: string, i: any): string {
  i = i || {};
  switch (name) {
    case "Bash": return `运行：${i.description || i.command || ""}`;
    case "Read": return `读取：${base(i.file_path)}`;
    case "Write": case "Edit": case "MultiEdit": case "NotebookEdit": return `修改：${base(i.file_path || i.notebook_path)}`;
    case "Grep": case "Glob": return `搜索：${i.pattern || ""}`;
    case "WebSearch": return `搜索网页：${i.query || ""}`;
    case "WebFetch": return `打开网页：${i.url || ""}`;
    case "Task": case "Agent": return `派子任务：${i.description || ""}`;
    default: return `使用 ${name}`;
  }
}

function toolInput(name: string, i: any): string {
  i = i || {};
  if (name === "Bash") return i.command || "";
  if (name === "Read") return i.file_path || "";
  if (name === "Edit") return `${i.file_path || ""}\n--- 原文\n${i.old_string || ""}\n+++ 改为\n${i.new_string || ""}`;
  if (name === "Write") return `${i.file_path || ""}\n${i.content || ""}`;
  if (name === "Grep" || name === "Glob") return `${i.pattern || ""}  ${i.path || ""}`.trim();
  return JSON.stringify(i, null, 1);
}

function outputText(c: any): string {
  if (typeof c === "string") return c;
  if (Array.isArray(c)) return c.map((x) => (x?.type === "image" ? "[图片]" : x?.text ?? "")).join("\n");
  return "";
}

/** Fold one streamed agent event into the live turn (Claude stream-json with partial messages, or Codex --json). */
function liveStep(live: Live | undefined, ev: any): Live {
  const L: Live = live ? { ...live, steps: [...live.steps], idx: { ...live.idx } } : { steps: [], idx: {} };
  const put = (i: number, patch: Partial<Msg>) => { L.steps[i] = { ...L.steps[i], ...patch }; };
  const now = Date.now() / 1000;
  if (ev?.type === "stream_event") {
    const e = ev.event || {};
    if (e.type === "message_start") L.idx = {};
    if (e.type === "content_block_start") {
      const b = e.content_block || {};
      const role = b.type === "tool_use" ? "tool" : b.type === "thinking" ? "thinking" : b.type === "text" ? "assistant" : null;
      if (role) {
        L.steps.push({ role, text: role === "tool" ? `使用 ${b.name}` : "", ts: now, turn_id: b.id, pending: role === "tool",
                       detail: role === "tool" ? { input: "" } : undefined, label: b.name });
        L.idx[e.index] = L.steps.length - 1;
      }
    }
    if (e.type === "content_block_delta" && L.idx[e.index] !== undefined) {
      const i = L.idx[e.index], s = L.steps[i], d = e.delta || {};
      if (d.type === "text_delta") put(i, { text: s.text + (d.text || "") });
      if (d.type === "thinking_delta") put(i, { text: s.text + (d.thinking || "") });
      if (d.type === "input_json_delta") put(i, { detail: { ...s.detail, input: (s.detail?.input || "") + (d.partial_json || "") } });
    }
    return L;
  }
  if (ev?.type === "assistant") { // the finished block: exact text, or the tool's full input
    for (const b of ev.message?.content ?? []) {
      if (b.type === "tool_use") {
        const i = L.steps.findIndex((s) => s.role === "tool" && s.turn_id === b.id);
        const patch = { text: toolSummary(b.name, b.input), detail: { input: toolInput(b.name, b.input) } };
        if (i >= 0) put(i, patch); else L.steps.push({ role: "tool", ts: now, turn_id: b.id, pending: true, ...patch });
      } else if (b.type === "text" || b.type === "thinking") {
        const role = b.type === "text" ? "assistant" : "thinking";
        const text = b.type === "text" ? b.text : b.thinking;
        let i = -1;
        for (let k = L.steps.length - 1; k >= 0; k--) if (L.steps[k].role === role) { i = k; break; }
        if (i >= 0 && text.startsWith(L.steps[i].text.slice(0, 20))) put(i, { text }); else if (text?.trim()) L.steps.push({ role, text, ts: now });
      }
    }
    return L;
  }
  if (ev?.type === "user") { // tool results come back on the next user message
    for (const b of Array.isArray(ev.message?.content) ? ev.message.content : []) {
      if (b.type !== "tool_result") continue;
      const i = L.steps.findIndex((s) => s.role === "tool" && s.turn_id === b.tool_use_id);
      if (i >= 0) put(i, { pending: false, detail: { ...L.steps[i].detail, output: outputText(b.content), ok: !b.is_error } });
    }
    return L;
  }
  // Kimi --print stream-json: whole messages (thinking, text, tool calls), then tool results
  if (ev?.role === "assistant" && (Array.isArray(ev.content) || typeof ev.content === "string")) {
    for (const c of typeof ev.content === "string" ? [{ type: "text", text: ev.content }] : ev.content) {
      if (c?.type === "think" && c.think?.trim()) L.steps.push({ role: "thinking", text: c.think, ts: now });
      if (c?.type === "text" && c.text?.trim()) L.steps.push({ role: "assistant", text: c.text, ts: now });
    }
    for (const tc of ev.tool_calls ?? []) {
      let args: any = {};
      try { args = JSON.parse(tc.function?.arguments || "{}"); } catch { /* partial */ }
      const cmd = tc.function?.name === "Shell" ? args.command : undefined;
      L.steps.push({ role: "tool", ts: now, turn_id: tc.id, pending: true,
                     text: cmd ? `运行：${cmd}` : `使用 ${tc.function?.name}`,
                     detail: { input: cmd ?? JSON.stringify(args, null, 1) } });
    }
    return L;
  }
  if (ev?.role === "tool" && ev.tool_call_id) {
    const i = L.steps.findIndex((s) => s.turn_id === ev.tool_call_id);
    const out = typeof ev.content === "string" ? ev.content : (ev.content ?? []).map((c: any) => c?.text ?? "").join("\n");
    if (i >= 0) put(i, { pending: false, detail: { ...L.steps[i].detail, output: out.replace(/^<system>.*?<\/system>\n?/, ""),
                                                  ok: !out.includes("<system>ERROR") && !out.includes("Blocked by") } });
    return L;
  }
  // agy stream-json: step_update with text deltas and tool steps (no thinking in its stream)
  if (ev?.event === "step_update") {
    const b = ev.step_update || {};
    const sid = `agy-${b.step_index}`;
    const i = L.steps.findIndex((s) => s.turn_id === sid);
    if (b.step_type === "agent_response" && b.text_delta) {
      if (i >= 0) put(i, { text: L.steps[i].text + b.text_delta }); else L.steps.push({ role: "assistant", text: b.text_delta, ts: now, turn_id: sid });
    } else if (b.step_type === "tool") {
      const info = b.tool_info || {};
      const cmd = info.parameters?.CommandLine;
      const patch: Partial<Msg> = { role: "tool", turn_id: sid, ts: now, pending: b.state !== "DONE",
        text: cmd ? `运行：${cmd}` : `使用 ${info.name ?? b.tool_name}`,
        detail: { input: cmd ?? JSON.stringify(info.parameters ?? {}, null, 1), ...(b.state === "DONE" ? { output: info.output ?? "", ok: !info.error } : {}) } };
      if (i >= 0) put(i, patch); else L.steps.push(patch as Msg);
    }
    return L;
  }
  // Codex --json
  const item = ev?.item;
  if (item && (ev.type === "item.started" || ev.type === "item.completed")) {
    const i = L.steps.findIndex((s) => s.turn_id === item.id);
    if (item.type === "command_execution") {
      const patch: Partial<Msg> = { role: "tool", text: `运行：${item.command ?? ""}`, turn_id: item.id, ts: now,
                                    detail: { input: item.command ?? "" }, pending: ev.type === "item.started" };
      if (ev.type === "item.completed") patch.detail = { input: item.command ?? "", output: item.aggregated_output ?? "", ok: item.exit_code === 0 };
      if (i >= 0) put(i, patch); else L.steps.push(patch as Msg);
    } else if (item.type === "reasoning" && ev.type === "item.completed") {
      L.steps.push({ role: "thinking", text: item.text ?? "", ts: now, turn_id: item.id });
    } else if (item.type === "agent_message" && ev.type === "item.completed") {
      L.steps.push({ role: "assistant", text: item.text ?? "", ts: now, turn_id: item.id });
    }
  }
  return L;
}

/** One line describing what an agent is doing right now, from its raw stream event. */
export function describe(ev: any): string | null {
  if (ev?.type === "principal_wait_external") return "等终端里正在进行的这一轮结束，再把消息送进去…";
  if (ev?.type === "principal_compacting") return `${ev.cli} 上下文快满了，正在压缩，压完就处理这条消息…`;
  if (ev?.type === "principal_tool") return toolSummary(ev.name, ev.input); // a terminal's tool, as it starts
  if (ev?.type === "principal_retry") return `网络中断，${ev.wait} 秒后重试（第 ${ev.attempt}/${ev.of} 次）`;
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

/** Same, for Codex's and agy's event streams. */
export function describeCodex(ev: any): string | null {
  if (ev?.event === "step_update") {
    const b = ev.step_update || {};
    if (b.step_type === "tool") return b.tool_info?.parameters?.CommandLine ? `运行：${b.tool_info.parameters.CommandLine}` : `使用 ${b.tool_name}`;
    if (b.step_type === "agent_response") return "整理回复…";
    return null;
  }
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
        channels: a.data.channels ?? s.channels,
        approvals: a.data.approvals ?? [],
      };
    case "accounts":
      return { ...s, accounts: a.accounts };
    case "refreshing":
      return { ...s, refreshing: a.value };
    case "history": {
      // the finished turn is now in the real history: drop its live copy
      const turns = { ...s.turns };
      if (s.sessions[a.key]?.state !== "working") delete turns[a.key];
      const end = [...a.rows].reverse().find((m) => TURN_END.has(m.role));
      const known = s.turnEnd[a.key];
      const turnEnd = end && (!known || end.ts > known.ts) ? { ...s.turnEnd, [a.key]: { role: end.role, ts: end.ts } } : s.turnEnd;
      return { ...s, turns, turnEnd, messages: { ...s.messages, [a.key]: a.rows } };
    }
    case "live":
      return { ...s, live: a.value };
    case "resources":
      return { ...s, resources: a.resources };
    case "labs":
      return { ...s, labs: a.labs };
    case "catalog":
      return { ...s, catalog: a.catalog };
    case "labRows":
      return { ...s, labRows: { ...s.labRows, [a.lab]: a.rows } };
    case "labTasks":
      return { ...s, labTasks: { ...s.labTasks, [a.lab]: a.tasks } };
    case "labRuns":
      return { ...s, labRuns: { ...s.labRuns, [a.lab]: a.runs } };
    case "event":
      return onEvent(s, a.event);
  }
}

function onEvent(s: State, e: any): State {
  switch (e.type) {
    case "message": {
      if (TURN_END.has(e.role)) s = { ...s, turnEnd: { ...s.turnEnd, [e.key]: { role: e.role, ts: e.ts } } };
      if (e.role === "assistant" && s.turns[e.key]?.steps.length) return s; // already on screen live; history reload brings it
      const row: Msg = { role: e.role, text: e.text, via: e.via, label: e.label, ts: e.ts, turn_id: e.turn_id };
      return { ...s, messages: { ...s.messages, [e.key]: [...(s.messages[e.key] ?? []), row] } };
    }
    case "session_state": {
      const cur = s.sessions[e.key];
      const labs = s.labs.map((l) => ({ ...l, roles: l.roles.map((r) => (r.key === e.key ? { ...r, state: e.state, by: e.by } : r)) }));
      return {
        ...s,
        labs,
        sessions: cur ? { ...s.sessions, [e.key]: { ...cur, state: e.state, by: e.by } } : s.sessions,
        activity: e.state === "idle" ? { ...s.activity, [e.key]: null } : s.activity,
        phase: { ...s.phase, [e.key]: { phase: null, live: false } },
        turns: e.state === "working" ? { ...s.turns, [e.key]: { steps: [], idx: {}, started: e.started ?? e.ts } } : s.turns,
      };
    }
    case "resources":
      return { ...s, resources: e.resources };
    case "labs":
      return { ...s, labs: e.labs };
    case "lab_event":
      return { ...s, labRows: { ...s.labRows, [e.lab]: [...(s.labRows[e.lab] ?? []), e.row] } };
    case "lab_tasks":
      return { ...s, labTasks: { ...s.labTasks, [e.lab]: e.tasks } };
    case "lab_runs":
      return { ...s, labRuns: { ...s.labRuns, [e.lab]: e.runs } };
    case "agent_event": {
      const line = describe(e.event) ?? describeCodex(e.event);
      const turns = { ...s.turns, [e.key]: liveStep(s.turns[e.key], e.event) };
      const phase = { ...s.phase, [e.key]: trackPhase(s.phase[e.key], e.event) };
      return line ? { ...s, turns, phase, activity: { ...s.activity, [e.key]: line } } : { ...s, turns, phase };
    }
    case "approval":
      if (e.status === "pending") {
        return s.approvals.some((x) => x.id === e.id) ? s : { ...s, approvals: [...s.approvals, { id: e.id, info: e.info, ts: e.ts }] };
      }
      return { ...s, approvals: s.approvals.filter((x) => x.id !== e.id) };
    case "accounts":
      return { ...s, accounts: e.accounts };
    case "channel":
      return { ...s, channels: { ...s.channels, [e.name]: { label: e.label, connected: e.connected } } };
    case "console": {
      const cur = s.sessions[e.key];
      return cur ? { ...s, sessions: { ...s.sessions, [e.key]: { ...cur, console: e.console } } } : s;
    }
    case "session_updated":
      return { ...s, sessions: { ...s.sessions, [e.key]: { ...s.sessions[e.key], ...e.spec } } };
    default:
      return s;
  }
}
