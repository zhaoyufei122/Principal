import { useEffect, useState } from "react";
import type { Approval, SessionInfo } from "./types";

/** The secretary's look (Principal Secretary Visual System V1): eight states of one character, and a separate
 *  AI Core for the model she runs on. Art comes from tools/secretary_assets.py (pictures: SecretaryAvatar.tsx);
 *  the state only from real events. */

export const SEC_STATES = ["idle", "thinking", "working", "searching", "delegating", "waiting_approval", "completed", "error"] as const;
export type SecState = (typeof SEC_STATES)[number];
export const CORES = ["claude", "chatgpt", "gemini", "deepseek", "kimi"] as const;
export type CoreModel = (typeof CORES)[number];

export const STATE_LABEL: Record<SecState, string> = {
  idle: "空闲", thinking: "思考中", working: "工作中", searching: "查资料", delegating: "分派任务",
  waiting_approval: "等你确认", completed: "完成了", error: "出错了",
};
export const CORE_LABEL: Record<CoreModel, string> = {
  claude: "Claude", chatgpt: "ChatGPT", gemini: "Gemini", deepseek: "DeepSeek", kimi: "Kimi",
};
/** The glow around each core, picked from its art. */
export const CORE_GLOW: Record<CoreModel, string> = {
  claude: "#ff8a3d", chatgpt: "#2fd4c0", gemini: "#8b7cff", deepseek: "#3d8bff", kimi: "#d6dae6",
};
/** Principal's provider id -> the core she wears. */
export const CORE_OF: Record<string, CoreModel> = { claude: "claude", codex: "chatgpt", agy: "gemini", deepseek: "deepseek", kimi: "kimi" };

// ---- what she is doing, from the turn's own events ----
export type Phase = "thinking" | "working" | "searching" | "delegating";

const LOOKUP_CMD = /^\s*(cd\s+\S+\s*&&\s*)?(ls|cat|head|tail|less|grep|rg|find|fd|tree|wc|stat|du|df|nvidia-smi|git\s+(log|status|show|diff))\b/;

/** A shell command: asking or handing work to another role is delegating; looking things up is searching. */
function commandPhase(cmd: string): Phase {
  if (/\blab\s+(ask|assign|tell|report)\b/.test(cmd)) return "delegating";
  if (/\blab\s+(status|runs|run-log|tasks)\b/.test(cmd) || LOOKUP_CMD.test(cmd)) return "searching";
  return "working";
}

function toolPhase(name: string, input: any): Phase {
  switch (name) {
    case "Bash": return commandPhase(String(input?.command ?? ""));
    case "Read": case "Grep": case "Glob": case "WebSearch": case "WebFetch": case "ToolSearch": return "searching";
    case "Task": case "Agent": return "delegating";
    default: return "working";
  }
}

/** One streamed agent event (Claude, Codex or Gemini format) -> what it says she is doing; "reply" while she writes
 *  the answer; null when the event says nothing about it. */
export function phaseOf(ev: any): Phase | "reply" | null {
  if (ev?.type === "system" && ev.subtype === "init") return "thinking";
  if (ev?.type === "principal_tool") return toolPhase(ev.name, ev.input); // a terminal's tool, the moment it starts
  if (ev?.type === "assistant") {
    let out: Phase | "reply" | null = null;
    for (const c of ev.message?.content ?? []) {
      if (c.type === "tool_use") return toolPhase(c.name, c.input);
      if (c.type === "thinking") out = "thinking";
      if (c.type === "text") out = "reply";
    }
    return out;
  }
  if (ev?.event === "step_update") { // Gemini (agy)
    const b = ev.step_update || {};
    if (b.step_type === "tool") return b.tool_info?.parameters?.CommandLine ? commandPhase(b.tool_info.parameters.CommandLine) : "working";
    if (b.step_type === "agent_response") return "reply";
    return null;
  }
  if (ev?.type === "turn.started") return "thinking"; // Codex
  switch (ev?.item?.type) {
    case "reasoning": return "thinking";
    case "command_execution": return commandPhase(String(ev.item.command ?? ""));
    case "web_search": return "searching";
    case "file_change": return "working";
    case "agent_message": return "reply";
    default: return null;
  }
}

/** A turn's phase so far. `live`: an always-on terminal reports each tool as it starts (principal_tool); its
 *  session file repeats the same steps later, in a burst, and those must not drag the phase back. */
export type PhaseTrack = { phase: Phase | null; live: boolean };

export function trackPhase(cur: PhaseTrack | undefined, ev: any): PhaseTrack {
  const t = cur ?? { phase: null, live: false };
  const live = ev?.type === "principal_tool";
  if (t.live && !live) return t;
  const p = phaseOf(ev);
  // writing the answer after real work counts as working; with nothing done before it, she is still thinking
  const phase = p === "reply" ? (t.phase && t.phase !== "thinking" ? "working" : "thinking") : p ?? t.phase;
  return { phase, live: t.live || live };
}

const DONE_FOR = 10_000;        // "completed" shows this long after a turn ends well
const ERROR_FOR = 10 * 60_000;  // "error" until the next turn, or this long

/** The state to show, from the session, its live phase, approvals waiting on it and how its last turn ended. */
export function secretaryState(s: SessionInfo | undefined, phase: Phase | null | undefined, approvals: Approval[],
                               end: { role: string; ts: number } | undefined, now: number): SecState {
  if (approvals.some((a) => a.info.session_key === "secretary")) return "waiting_approval";
  if (s?.state === "working") return phase ?? "thinking";
  if (s?.state === "external") return phase ?? "working"; // a turn you started in her terminal
  if (end) {
    const ago = now - end.ts * 1000;
    if (end.role === "error" && ago < ERROR_FOR) return "error";
    if (end.role === "assistant" && ago < DONE_FOR) return "completed";
  }
  return "idle";
}

/** secretaryState, re-evaluated when "completed" or "error" runs out. */
export function useSecretaryState(s: SessionInfo | undefined, phase: Phase | null | undefined, approvals: Approval[],
                                  end: { role: string; ts: number } | undefined): SecState {
  const [, tick] = useState(0);
  const state = secretaryState(s, phase, approvals, end, Date.now());
  useEffect(() => {
    if (!end || (state !== "completed" && state !== "error")) return;
    const left = end.ts * 1000 + (state === "error" ? ERROR_FOR : DONE_FOR) - Date.now();
    const t = setTimeout(() => tick((n) => n + 1), Math.max(left, 0) + 50);
    return () => clearTimeout(t);
  }, [state, end]);
  return state;
}
