import { useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { api, errorText } from "../api";
import { act, useStore } from "../store";
import type { Lab, Role, Task } from "../types";
import { statusLabel } from "../taskReview";
import { I } from "./atoms";
import { Member } from "./MemberRemoval";

function Confirm({ title, sub, label, disabled, onClose, confirm, children }: {
  title: string; sub: ReactNode; label: string; disabled?: boolean;
  onClose: () => void; confirm: () => Promise<void>; children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useLayoutEffect(() => {
    const el = ref.current!;
    el.showModal();
    return () => el.close();
  }, []);
  const submit = async () => {
    if (busy || disabled) return;
    setBusy(true);
    try {
      await confirm();
      onClose();
    } catch (e) {
      setError(errorText(e));
      setBusy(false);
    }
  };
  return (
    <dialog ref={ref} className="member-removal manage-dialog" aria-labelledby="manage-title"
            onKeyDown={(e) => e.stopPropagation()} onCancel={(e) => { e.preventDefault(); if (!busy) onClose(); }}
            onClick={(e) => { if (e.target === e.currentTarget && !busy) onClose(); }}>
      <div className="removal-content">
        <header>
          <div className="removal-icon"><I.branch /></div>
          <div><h3 id="manage-title">{title}</h3>{sub}</div>
          <button className="ib" aria-label="关闭" disabled={busy} onClick={onClose}><I.x /></button>
        </header>
        <fieldset disabled={busy}>{children}</fieldset>
        {error && <p role="alert">{error}</p>}
        <footer>
          <button className="btn cancel" disabled={busy} onClick={onClose}>取消</button>
          <button className="btn pri" disabled={busy || disabled} onClick={submit}>{busy ? "处理中…" : label}</button>
        </footer>
      </div>
    </dialog>
  );
}

export function SuspensionDialog({ lab, role, onClose }: { lab: Lab; role: Role; onClose: () => void }) {
  const verb = role.suspended ? "恢复" : "停用";
  return (
    <Confirm title={verb + "成员"} sub={<Member role={role} />} label={"确认" + verb} onClose={onClose}
             confirm={async () => {
               await api.suspendRole(lab.id, role.id, !role.suspended);
               void act.loadTasks(lab.id).catch(() => {});
             }}>
      <p>{role.suspended ? "恢复后，秘书和同事可以再次派任务、提问和留言。已暂停的任务需要单独恢复。"
         : "停用后，秘书和同事不能再给这位成员派任务、提问或留言。已排队和执行中的工作会继续，你仍可直接对话。"}</p>
      <p className="manage-tip">成员和历史记录都会保留。随时可以在组织图中{role.suspended ? "再次停用" : "恢复接单"}。</p>
    </Confirm>
  );
}

const actions = { transfer: "转派", pause: "暂停", resume: "恢复", archive: "归档", remind: "提醒 PI", handover: "PI 跟进", check: "核对回执" };
type Action = keyof typeof actions;
const hints: Record<Action, string> = {
  check: "请对照原始交付核实两份回执。确认后两项都会移出回执提醒，保留原文和验收状态。",
  handover: "原执行人和工作进度保留。PI 接替原派发人跟进任务、接收结果，原派发人不再被这项任务占用。",
  transfer: "确认后立即派出新任务，沿用原要求和验收标准，可能消耗模型额度。原任务保留为转派记录。",
  pause: "暂停后仍是未结任务。恢复时会重新派给原成员。仅更新任务板，不停止外部程序。",
  resume: "确认后会把原任务重新派给原成员，可能消耗模型额度。请先核实已经完成的部分。",
  archive: "归档后解除未结占用，保留原记录，不计入完成。归档不能直接撤销，也不会停止外部程序。",
  remind: "给 PI 留一条验收提醒，下次工作时看到。不会立即调用模型，也不会自动通过验收。",
};

export function ManageTask({ lab, task: t, tasks, onClose, onDone }: {
  lab: Lab; task: Task; tasks: Task[]; onClose: () => void; onDone: (message: string, id?: number) => void;
}) {
  const catalog = useStore((s) => s.catalog);
  const accounts = useStore((s) => s.accounts);
  const scope = useStore((s) => s.taskFocus?.pendingFor);
  const assigner = lab.roles.find((r) => r.key === t.by && r.kind !== "pi");
  const canHandover = !!assigner && t.owner !== "pi" && t.status !== "failed";
  const [mode, setMode] = useState<Action>(t.similar_receipt ? "check" : canHandover && assigner.id === scope ? "handover"
    : t.status === "review" && !t.reminded ? "remind"
    : t.status === "paused" && !t.dispatch_block ? "resume" : t.possible_successor ? "archive" : "transfer");
  const [target, setTarget] = useState("");
  const [note, setNote] = useState("");
  const current = tasks.find((row) => row.id === t.id);
  const owner = lab.roles.find((r) => r.id === t.owner);
  const candidates = lab.roles.filter((r) => r.id !== t.owner && r.key !== t.by);
  const block = (r: Role) => r.suspended ? "已停用" : accounts.find((a) => a.id === r.provider)?.dispatch_block;
  const next = candidates.find((r) => r.id === target);
  const available: Action[] = ["transfer", "archive"];
  if (canHandover) available.unshift("handover");
  if (t.status === "doing" || t.status === "todo") available.unshift("pause");
  if (t.status === "paused") available.unshift("resume");
  if (t.status === "review" && !t.reminded) available.unshift("remind");
  if (t.status === "done") available.length = 0;
  if (t.similar_receipt) available.unshift("check");
  const problem = !current || current.revision !== t.revision ? "任务已变化，请关闭后重新核对。"
    : current.activity && mode !== "remind" && mode !== "check" ? "成员仍有活动，暂时无法整理 · " + current.activity
    : mode === "resume" && current.dispatch_block ? current.dispatch_block + "，请恢复后再派发。"
    : mode === "transfer" && !candidates.some((r) => !block(r)) ? "暂无其他可接单的成员，可在组织图中添加或恢复成员。"
    : "";
  const confirm = async () => {
    try {
      const result = await api.manageTask(lab.id, t, mode, mode === "transfer" ? target : mode === "check" ? String(t.similar_receipt) : "", note.trim());
      onDone(result.text, mode === "transfer" ? result.task : undefined);
    } finally {
      void act.loadTasks(lab.id).catch(() => {});
    }
  };
  return (
    <Confirm title={`整理任务 #${t.id} · ${t.unverified ? "未核实回执" : statusLabel[t.status]}`} sub={owner ? <Member role={owner} /> : t.owner}
             label={mode === "remind" ? "确认提醒" : mode === "handover" ? "确认交接" : "确认" + actions[mode]} onClose={onClose} confirm={confirm}
             disabled={!!problem || (mode === "transfer" && (!next || !!block(next)))}>
      <p className="manage-title">{t.title}</p>
      {available.length > 1 && <div className="manage-options">
        {available.map((a) => <button key={a} aria-pressed={a === mode} onClick={() => { setMode(a); setNote(""); }}>{actions[a]}</button>)}
      </div>}
      {mode === "check" && <div className="manage-tip">
        <b>相同回执 · #{t.similar_receipt} {tasks.find((row) => row.id === t.similar_receipt)?.title}</b>
        <p className="receipt-preview">{t.result}</p>
      </div>}
      {mode === "transfer" && (
        <label>接手成员
          <select value={target} onChange={(e) => setTarget(e.target.value)}>
            <option value="">选择同一实验室的成员</option>
            {candidates.map((r) => {
              const model = catalog[r.provider]?.models.find((m) => m.id === r.model)?.name ?? r.model;
              return <option key={r.id} value={r.id} disabled={!!block(r)}>
                {r.title} · {r.id} · {model}{r.kind === "reviewer" ? "（只读）" : ""}{block(r) ? " · " + block(r) : ""}
              </option>;
            })}
          </select>
        </label>
      )}
      {mode === "handover" && <p>跟进人 · {assigner?.title}（{assigner?.id}） → PI</p>}
      {mode !== "remind" && mode !== "resume" && mode !== "handover" && <label>
        {mode === "transfer" ? "交接说明" : mode === "check" ? "核对记录" : actions[mode] + "原因"}（选填）
        <input value={note} maxLength={500} onChange={(e) => setNote(e.target.value)}
               placeholder={mode === "transfer" ? "例如，先检查现有进度，避免重复运行" : "记录这次决定的依据"} />
      </label>}
      <p className="manage-tip">{hints[mode]}</p>
      {mode === "transfer" && owner?.kind === "reviewer" && next && next.kind !== "reviewer" &&
        <p className="manage-warning">原成员是只读复核，接手成员有权修改项目文件。</p>}
      {t.possible_successor && mode !== "remind" && <p className="manage-warning">任务 #{t.possible_successor} 可能已接手，请先核对两份记录。</p>}
      {problem && <p className="manage-warning">{problem}</p>}
    </Confirm>
  );
}
