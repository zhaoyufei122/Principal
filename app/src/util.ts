import chatgpt from "./assets/providers/chatgpt.svg";
import claude from "./assets/providers/claude.svg";
import deepseek from "./assets/providers/deepseek.svg";
import gemini from "./assets/providers/gemini.svg";
import kimi from "./assets/providers/kimi.png";
import type { Catalog } from "./types";

export const PROVIDER_ICON: Record<string, string> = { claude, openai: chatgpt, kimi, deepseek, gemini };

/** Which icon a role's vendor (adapter name) shows. */
export const VENDOR_ICON: Record<string, string> = { claude: "claude", codex: "openai", agy: "gemini", deepseek: "deepseek", kimi: "kimi" };

export const CLAUDE_MODELS: { id: string; name: string }[] = [
  { id: "claude-opus-5-5", name: "Opus 5.5" },
  { id: "claude-fable-5-1", name: "Fable 5.1" },
  { id: "claude-sonnet-5-5", name: "Sonnet 5.5" },
  { id: "claude-haiku-5-5", name: "Haiku 5.5" },
];
export const EFFORTS = ["low", "medium", "high", "xhigh", "max", "ultra"];  // weakest first; a vendor may have others

/** Nearest effort a model supports: the same one, else the closest by rank; a level not known here only if there is
 *  nothing else (it can be picked, but is not chosen for you). */
export function fitEffort(effort: string, allowed: string[]): string {
  if (!allowed.length || allowed.includes(effort)) return effort;
  const want = EFFORTS.indexOf(EFFORTS.includes(effort) ? effort : "high");
  const far = (e: string) => (EFFORTS.includes(e) ? Math.abs(EFFORTS.indexOf(e) - want) : 99);
  return [...allowed].sort((a, b) => far(a) - far(b))[0];
}

/** A provider's combined list is a fallback for models that don't report their own levels. */
export function effortsOf(catalog: Catalog, provider: string, model: string): string[] {
  const info = catalog[provider], levels = info?.models.find((m) => m.id === model)?.efforts;
  return levels?.length ? levels : info?.efforts ?? [];
}

/** A default brain (vendor, model, effort) on a CLI this computer has: the one wanted if its vendor is installed, else
 *  the first vendor there is (a friend may have only Codex). The catalog lists only installed CLIs. */
export function placed<B extends { provider: string; model: string; effort: string }>(catalog: Catalog, want: B): B {
  const have = Object.keys(catalog);
  if (!have.length) return want;
  const provider = catalog[want.provider] ? want.provider : have[0];
  const models = catalog[provider].models;
  const model = models.some((m) => m.id === want.model) ? want.model : models[0]?.id ?? "";
  return { ...want, provider, model, effort: fitEffort(want.effort, effortsOf(catalog, provider, model)) };
}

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

/** When a quota comes back: "1 小时 18 分后重置 · 15:41", "明天 08:00 重置", farther off by date "10-18 周日 22:00 重置". */
export function resetText(ts: number | null): string | null {
  if (!ts) return null;
  const s = ts - Date.now() / 1000;
  if (s <= 60) return "即将重置";
  const d = new Date(ts * 1000);
  const hm = d.toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit", hour12: false });
  if (s < 3600) return `${Math.ceil(s / 60)} 分钟后重置 · ${hm}`;
  if (s < 86400) {
    const h = Math.floor(s / 3600), m = Math.round((s % 3600) / 60);
    return `${h} 小时${m ? ` ${m} 分` : ""}后重置 · ${hm}`;
  }
  const tomorrow = new Date(); tomorrow.setDate(tomorrow.getDate() + 1);
  if (d.toDateString() === tomorrow.toDateString()) return `明天 ${hm} 重置`;
  const md = `${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  return `${md} 周${"日一二三四五六"[d.getDay()]} ${hm} 重置`;
}

export function ago(ts: number | null): string {
  if (!ts) return "未更新";
  const s = Date.now() / 1000 - ts;
  if (s < 60) return "刚刚更新";
  if (s < 3600) return `${Math.round(s / 60)} 分钟前更新`;
  return `${Math.round(s / 3600)} 小时前更新`;
}

/** A session is the person in a role: which one this is, and since when (the last one left, or the role began). */
export function tenure(s?: { past_sessions?: { id: string; ended: number }[]; created?: number }) {
  const past = s?.past_sessions ?? [];
  return { n: past.length + 1, since: past.length ? past[past.length - 1].ended : s?.created ?? null };
}

/** "15 分钟" / "3 小时" / "2 天" */
export function span(seconds: number): string {
  if (seconds < 3600) return `${Math.max(1, Math.round(seconds / 60))} 分钟`;
  if (seconds < 86400 * 2) return `${Math.round(seconds / 3600)} 小时`;
  return `${Math.round(seconds / 86400)} 天`;
}

/** Who is running a session from outside Principal, for its card and header. */
export function externalBy(by: string | null | undefined, titleOf: (key: string) => string): { text: string; yours: boolean } {
  if (by?.startsWith("role:")) return { text: `${titleOf(by.slice(5))} 在直接调用它`, yours: false };
  if (by === "auto") return { text: "定时任务运行中", yours: false };
  return { text: "你在终端里用它", yours: true };
}
