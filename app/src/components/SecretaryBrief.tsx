import { useEffect, useState } from "react";
import { act, useStore } from "../store";
import { flagged, issues, type Issue } from "../taskReview";
import type { Lab, Task } from "../types";
import { I } from "./atoms";

const LATER = "principal.review.snooze";
const groups = Object.keys(issues) as Issue[];
const help: Record<Issue, string> = {
  stalled: "派出满 7 天，当前未发现本地活动。整理前请核实远程进度。",
  successor: "后续任务提到接手旧任务。请对照两份记录，再决定是否归档。",
  overdue: "结果已交回满 48 小时。可以提醒 PI 在下次工作时验收。",
  blocked: "成员已停用或额度不足。可以等恢复后再派，也可以转给其他成员。",
  receipt: "同一成员几乎同时交回相同内容。请先核对实际成果。",
  unverified: "任务板与岗位记录无法对应。请查看该成员的对话和交付物，确认后再安排后续工作。",
};

export function SecretaryBrief({ labs, boards }: { labs: Lab[]; boards: Record<string, Task[]> }) {
  const [issue, choose] = useState<Issue | null>(null);
  const [later, snooze] = useState(() => Number(localStorage.getItem(LATER)) || 0);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  const connected = useStore((s) => s.connected);
  useEffect(() => {
    if (!later) return;
    const timer = setTimeout(() => snooze(0), Math.max(0, later - Date.now()));
    return () => clearTimeout(timer);
  }, [later]);
  const defer = (ms: number) => {
    const end = ms ? Date.now() + ms : 0;
    localStorage.setItem(LATER, String(end));
    snooze(end);
    choose(null);
  };
  const refresh = async () => {
    setBusy(true);
    const results = await Promise.allSettled(labs.map((l) => act.loadTasks(l.id)));
    setFailed(results.some((r) => r.status === "rejected"));
    setBusy(false);
  };
  const entries = labs.map((lab) => ({ lab, tasks: (boards[lab.id] ?? []).filter((t) => flagged(t)) }));
  const all = entries.flatMap((e) => e.tasks);
  const counts = groups.map((key) => ({ key, count: all.filter((t) => flagged(t, key)).length }));
  const affected = entries.filter((e) => e.tasks.length);
  if (!labs.length || (!all.length && !failed && !busy)) return null;
  if (later > Date.now()) return (
    <button className="brief-later" onClick={() => defer(0)}><I.history />秘书简报已收起 · 立即查看</button>
  );
  return (
    <section className="secretary-brief" aria-label="秘书简报">
      <header>
        <I.branch /><b>秘书简报</b>
        <span title="同一任务可能出现在多个分类，合计只计一次">
          {!connected || failed ? "部分数据待刷新" : `${affected.length} 个实验室 · ${all.length} 项待核对`}
        </span>
        <button className="ib" aria-label="刷新巡检" data-tip="在本机重新巡检，不调用模型" disabled={busy} onClick={refresh}><I.refresh /></button>
        <button className="brief-defer" onClick={() => defer(4 * 3600_000)}>4 小时后提醒</button>
      </header>
      <div className="brief-stats">
        {counts.filter(({ count }) => count > 0).map(({ key, count }) => (
          <button key={key} aria-expanded={issue === key} onClick={() => choose(issue === key ? null : key)}>
            <b className="num">{count}</b>{issues[key]}<I.chev />
          </button>
        ))}
      </div>
      {issue && <div className="brief-detail">
        <p>{help[issue]}</p>
        {affected.map(({ lab, tasks }) => {
          const list = tasks.filter((t) => flagged(t, issue));
          if (!list.length) return null;
          return (
            <button key={lab.id} onClick={() => act.openLab(lab.id, { issue })}>
              <b>{lab.name}</b><span>{list.slice(0, 3).map((t) => "#" + t.id).join("、")}{list.length > 3 ? "…" : ""}</span>
              <span>查看 {list.length} 项</span><I.back />
            </button>
          );
        })}
      </div>}
    </section>
  );
}
