import chatgpt from "./assets/providers/chatgpt.svg";
import claude from "./assets/providers/claude.svg";
import deepseek from "./assets/providers/deepseek.svg";
import gemini from "./assets/providers/gemini.svg";
import kimi from "./assets/providers/kimi.png";

export const PROVIDER_ICON: Record<string, string> = { claude, openai: chatgpt, kimi, deepseek, gemini };

/** Which icon a role's vendor (adapter name) shows. */
export const VENDOR_ICON: Record<string, string> = { claude: "claude", codex: "openai", agy: "gemini", deepseek: "deepseek", kimi: "kimi" };

export const CLAUDE_MODELS: { id: string; name: string }[] = [
  { id: "claude-opus-5-5", name: "Opus 5.5" },
  { id: "claude-fable-5-1", name: "Fable 5.1" },
  { id: "claude-sonnet-5-5", name: "Sonnet 5.5" },
  { id: "claude-haiku-5-5", name: "Haiku 5.5" },
];
export const EFFORTS = ["low", "medium", "high", "xhigh", "max"];

export function modelName(id: string): string {
  return CLAUDE_MODELS.find((m) => m.id === id)?.name ?? id;
}

export function clock(ts: number): string {
  const d = new Date(ts * 1000);
  const now = new Date();
  const hm = d.toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit", hour12: false });
  if (d.toDateString() === now.toDateString()) return hm;
  return `${d.getMonth() + 1}月${d.getDate()}日 ${hm}`;
}

/** "3 小时后" / "2 天后" for a future epoch-seconds timestamp. */
export function until(ts: number | null): string | null {
  if (!ts) return null;
  const s = ts - Date.now() / 1000;
  if (s <= 60) return "即将";
  if (s < 3600) return `${Math.round(s / 60)} 分钟后`;
  if (s < 86400 * 2) return `${Math.round(s / 3600)} 小时后`;
  return `${Math.round(s / 86400)} 天后`;
}

export function ago(ts: number | null): string {
  if (!ts) return "未更新";
  const s = Date.now() / 1000 - ts;
  if (s < 60) return "刚刚更新";
  if (s < 3600) return `${Math.round(s / 60)} 分钟前更新`;
  return `${Math.round(s / 3600)} 小时前更新`;
}
