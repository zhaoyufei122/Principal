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

// ---- what she is doing: core says so with every step of a turn (core/live.py) ----
export type Phase = "thinking" | "working" | "searching" | "delegating";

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
