import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { api, errorText } from "../api";
import { act, getState, useStore } from "../store";
import { isOpen, statusLabel } from "../taskReview";
import type { Lab, Role, Task } from "../types";
import { I, Tile } from "./atoms";

// Both the owner and the person expecting a result must stay until the task is settled.
export function pendingFor(tasks: Task[], role: Role) {
  return tasks.filter((t) => isOpen(t)
    && (t.owner === role.id || t.by === role.key));
}

/** Several people in the same lab may share both a job title and a model. */
export function Member({ role }: { role: Role }) {
  const model = useStore((s) => s.catalog[role.provider]?.models.find((m) => m.id === role.model)?.name ?? role.model);
  return (
    <div className="pending-member">
      <Tile provider={role.provider} />
      <b title={role.title}>{role.title}</b>
      <span className="mono" title={`岗位编号 ${role.id}`}>{role.id}</span>
      <span title={model}>{model}{role.effort && ` · ${role.effort}`}</span>
    </div>
  );
}

export function PendingHeader({ role, count, onContinue }: { role: Role; count: number; onContinue: () => void }) {
  return (
    <div className="pending-header" tabIndex={-1}>
      <Member role={role} />
      <span role="status">{count ? `${count} 项未结任务` : "该成员已无未结任务"}</span>
      {!count && <button className="btn pri" onClick={onContinue}>继续移出</button>}
      <button className="clear-scope" onClick={() => act.focusTasks({})}>查看全部任务<I.x /></button>
    </div>
  );
}

type Step = "checking" | "pending" | "confirm" | "removing" | "error";

/** Keep the actual removal a separate decision, even if the last task completes while this dialog is open. */
export function MemberRemoval({ lab, role, tasks, onClose, onSuspend }: {
  lab: Lab; role: Role; tasks: Task[]; onClose: () => void; onSuspend: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [step, setStep] = useState<Step>("checking");
  const [error, setError] = useState("");
  const pending = pendingFor(tasks, role);
  const count = pending.length;
  const busy = step === "removing";
  const close = () => { if (!busy) onClose(); };

  useLayoutEffect(() => {
    const el = dialog.current!;
    el.showModal();
    return () => el.close();
  }, []);

  // Recheck before offering removal. An unread board isn't an empty board.
  useEffect(() => {
    if (step !== "checking") return;
    let active = true;
    act.loadTasks(lab.id).then(() => {
      if (active) setStep("confirm");
    }).catch(() => {
      if (active) {
        setError("暂时无法读取任务，请检查本地服务后重试。");
        setStep("error");
      }
    });
    return () => { active = false; };
  }, [lab.id, step]);

  useLayoutEffect(() => {
    if (count && step === "confirm") setStep("pending");
  }, [count, step]);

  const openTasks = (id?: number) => {
    onClose();
    act.focusTasks({ pendingFor: role.id, id });
  };
  const remove = async () => {
    if (step !== "confirm" || count) return;
    setStep("removing");
    try {
      await api.removeRole(lab.id, role.id);
      const state = getState();
      if (state.view === lab.id && state.taskFocus?.pendingFor === role.id) act.focusTasks({});
      if (state.target === role.key) act.pick(`lab:${lab.id}:pi`, false);
      onClose();
    } catch (e) {
      // A new assignment can race the click. Refresh the list and keep any other error in the dialog.
      try {
        await act.loadTasks(lab.id);
        if (pendingFor(getState().labTasks[lab.id] ?? [], role).length) return setStep("pending");
      } catch { /* show the original error */ }
      setError(errorText(e));
      setStep("error");
    }
  };
  const blocked = step === "pending" && count > 0;
  const confirming = step === "confirm" || busy;

  return (
    <dialog className="member-removal" ref={dialog} aria-labelledby="removal-title" aria-describedby="removal-who removal-note"
            onKeyDown={(e) => e.stopPropagation()} onCancel={(e) => { e.preventDefault(); close(); }}
            onClick={(e) => { if (e.target === e.currentTarget) close(); }}>
      <div className="removal-content">
        <header>
          <div className={`removal-icon${blocked ? " warning" : ""}`}>{blocked ? <I.alert /> : <I.branch />}</div>
          <div>
            <h3 id="removal-title">{blocked ? "暂时无法移出成员" : confirming ? "确认移出成员？" : "移出成员"}</h3>
            <div id="removal-who"><Member role={role} /></div>
          </div>
          <button className="ib" aria-label="关闭" disabled={busy} onClick={close}><I.x /></button>
        </header>

        <p id="removal-note" aria-live="polite">
          {blocked ? <>请先处理以下 <b className="num">{count}</b> 项未结束的任务</>
            : confirming ? <>将从「{lab.name}」移出这位成员。<br />对话记录保留在本机，历史任务仍显示原负责人。</>
            : step === "checking" ? "正在检查未结束的任务…"
            : step === "error" ? <span role="alert">{error}</span>
            : "该成员已无未结任务，可以继续移出。"}
        </p>
        {blocked && (
          <div className="removal-tasks" role="group" aria-label="未结束的任务">
            {pending.map((t) => {
              const owner = lab.roles.find((r) => r.id === t.owner);
              const source = t.by_label?.split(" · ").pop();
              const relation = t.by === role.key ? `派给 ${owner?.title ?? t.owner}` : source ? `${source} 派发` : "负责执行";
              const more = t.detail?.trimStart().startsWith(t.title) && t.detail.trim().length > t.title.length;
              return (
                <button key={t.id} onClick={() => openTasks(t.id)}>
                  <span className="removal-meta">
                    <b className="mono">#{t.id}</b>
                    <span className={`removal-status ${t.status}`}>{t.stale_since ? "疑似停滞" : statusLabel[t.status]}</span>
                    <span>{relation}</span>
                  </span>
                  <span className="removal-title">{t.title}{more && "…"}</span>
                  <I.chev />
                </button>
              );
            })}
          </div>
        )}
        <footer>
          {(blocked || confirming) && <button className="btn suspend" disabled={busy} onClick={onSuspend}>{role.suspended ? "恢复成员" : "暂时停用"}</button>}
          <button className="btn cancel" disabled={busy} onClick={close}>取消</button>
          {blocked ? <button className="btn pri" onClick={() => openTasks(count === 1 ? pending[0].id : undefined)}>前往任务板<I.back /></button>
            : confirming ? <button className="btn remove" disabled={busy} onClick={remove}>{busy ? "正在移出…" : "确认移出"}</button>
            : <button className="btn pri" disabled={step === "checking"} onClick={() => setStep("checking")}>
                {step === "error" ? "重新检查" : step === "checking" ? "检查中…" : "继续移出"}</button>}
        </footer>
      </div>
    </dialog>
  );
}
