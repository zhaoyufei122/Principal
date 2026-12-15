import type { Task } from "./types";

export const isOpen = (t: Task) => ["todo", "doing", "review", "paused"].includes(t.status);
export const isHistory = (t: Task) => t.status === "archived" || t.status === "transferred";
export const boardStatus = (t: Task) => t.unverified ? "unverified" : t.status;
export const statusLabel: Record<Task["status"], string> = {
  todo: "待办", doing: "进行中", review: "待验收", done: "完成", failed: "失败", cancelled: "叫停",
  paused: "已暂停", transferred: "已转派", archived: "已归档",
};

export const issues = {
  stalled: "疑似停滞", successor: "接手线索", overdue: "长期待验收", blocked: "派发受阻", receipt: "回执待核对",
  unverified: "未核实回执",
};
export type Issue = keyof typeof issues;
export function flagged(t: Task, issue?: Issue): boolean {
  switch (issue) {
    case "stalled": return !!t.stale_since;
    case "successor": return !!t.possible_successor;
    case "overdue": return !t.unverified && !!t.review_due;
    case "blocked": return (isOpen(t) && t.status !== "review" && !t.activity && !!t.dispatch_block)
      || (t.status === "paused" && t.pause_reason === "额度不足");
    case "receipt": return !!t.similar_receipt;
    case "unverified": return !!t.unverified;
    default: return (Object.keys(issues) as Issue[]).some((i) => flagged(t, i));
  }
}

export function daysSince(ts: number) {
  return Math.max(0, Math.floor((Date.now() / 1000 - ts) / 86400)) + " 天";
}
