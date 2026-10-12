import { useState } from "react";
import { api, errorText } from "../api";
import { Button, Modal } from "./ui";

/** A new person in a role (a new session). The current one can write a handover for the newcomer first. */
export function NewPersonModal({ sessionKey, who, n, onClose }: { sessionKey: string; who: string; n: number; onClose: () => void }) {
  const [handoff, setHandoff] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const go = async () => {
    setBusy(true); setError("");
    try { await api.replace(sessionKey, handoff); onClose(); } catch (e) { setError(errorText(e)); setBusy(false); }
  };
  return (
    <Modal title={`给「${who}」换一位新人`} onClose={busy ? () => {} : onClose}
           footer={<><Button onClick={onClose} disabled={busy}>取消</Button>
                     <Button kind="primary" onClick={go} disabled={busy}>{busy ? (handoff ? "前任正在写交接…" : "换人中…") : "换人"}</Button></>}>
      <div className="space-y-3 text-[12.5px] leading-5 text-ink2">
        <p>
          现在这位是第 {n} 任。换人后它离岗，和它的对话记录都保留，随时可以在 ⋯ 菜单里翻看。
          第 {n + 1} 任看不到之前的对话，开工前会先读岗位说明{sessionKey.startsWith("lab:") ? "和实验室的 .lab/ 档案" : "和你让秘书记下的备忘"}。
        </p>
        <label className="flex cursor-pointer items-start gap-2.5 rounded-xl bg-sunken/70 px-3 py-2.5 ring-1 ring-line">
          <input type="checkbox" checked={handoff} onChange={(e) => setHandoff(e.target.checked)} disabled={busy} className="mt-1 accent-[rgb(var(--accent))]" />
          <span>
            <span className="font-medium text-ink">先让第 {n} 任写一份交接</span>（推荐）
            <span className="block text-[11.5px] text-muted">你是谁、在做哪些事、没做完的、你们的约定和要注意的地方。它要多跑一轮，可能要一两分钟。</span>
          </span>
        </label>
        {error && <div className="text-critical">{error}</div>}
      </div>
    </Modal>
  );
}
