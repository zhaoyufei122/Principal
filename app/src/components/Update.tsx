import { useState } from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { api, errorText } from "../api";
import type { UpdateInfo } from "../types";
import { ChatBubbleIcon } from "./icons";
import { Button, Modal } from "./ui";

/** Bottom of the left column: the version (a new one shows as a pill) and the feedback button. */
export function VersionBar({ info, onOpen }: { info: UpdateInfo | null; onOpen: () => void }) {
  return (
    <>
      <button onClick={feedback} title="反馈问题或建议（打开 GitHub）" className="rounded-md p-1.5 text-muted hover:bg-sunken hover:text-ink">
        <ChatBubbleIcon className="h-4 w-4" />
      </button>
      {info?.newer ? (
        <button onClick={onOpen} className="ml-1 rounded-full bg-accent-soft px-2 py-0.5 text-[11px] font-medium text-accent hover:brightness-95">
          新版本 v{info.latest}
        </button>
      ) : (
        <button onClick={onOpen} title="检查更新" className="ml-1 rounded-md px-1 text-[10.5px] text-muted hover:text-ink">
          v{info?.current ?? ""}
        </button>
      )}
    </>
  );
}

/** Feedback without a server: a new GitHub issue with the version, system and recent warnings filled in. */
export async function feedback() {
  try {
    const a = await api.about();
    if (!a.repo) { alert("这份 Principal 还没有设置 GitHub 仓库地址，没法打开反馈页面。"); return; }
    const env = [
      `版本：v${a.version}`,
      `系统：${a.system}`,
      `AI 工具：${Object.entries(a.clis).map(([k, v]) => `${k} ${v}`).join("；") || "无"}`,
      a.warnings.length ? `最近的警告（每种只留最后一次）：\n${a.warnings.join("\n")}` : "最近没有警告",
    ].join("\n");
    window.open(`${a.repo}/issues/new?template=bug.yml&env=${encodeURIComponent(env.slice(0, 5000))}`);
  } catch (e) {
    alert(errorText(e));
  }
}

export function UpdateModal({ info, onClose, onChecked }: { info: UpdateInfo | null; onClose: () => void; onChecked: (i: UpdateInfo) => void }) {
  const [busy, setBusy] = useState<"" | "check" | "apply">("");
  const [error, setError] = useState("");
  const check = async () => {
    setBusy("check"); setError("");
    try { onChecked(await api.update(true)); } catch (e) { setError(errorText(e)); } finally { setBusy(""); }
  };
  const apply = async () => {
    setBusy("apply"); setError("");
    try {
      const r = await api.applyUpdate();
      if (r.ok) await window.principal.relaunch();
      else setError(r.error ?? "更新失败");
    } catch (e) { setError(errorText(e)); } finally { setBusy(""); }
  };
  const newer = info?.newer;
  return (
    <Modal title={newer ? `新版本 v${info!.latest}` : "检查更新"} onClose={busy === "apply" ? () => {} : onClose}
           footer={newer
             ? <><Button onClick={onClose} disabled={busy === "apply"}>稍后</Button>
                 <Button kind="primary" onClick={apply} disabled={!!busy}>{busy === "apply" ? "更新中…" : "更新并重启"}</Button></>
             : <><Button onClick={onClose}>关闭</Button>
                 <Button kind="primary" onClick={check} disabled={!!busy}>{busy === "check" ? "检查中…" : "现在检查"}</Button></>}>
      <div className="max-h-[60vh] space-y-3 overflow-y-auto text-[12.5px] leading-5">
        <div className="text-ink2">
          现在是 v{info?.current}。{newer ? "" : info?.error ? info.error : "已经是最新版本。"}
        </div>
        {newer && (
          <>
            <div className="md rounded-xl bg-sunken/70 px-3.5 py-2.5 ring-1 ring-line">
              <Markdown remarkPlugins={[remarkGfm]}>{info!.notes || "（这个版本没写更新说明）"}</Markdown>
            </div>
            <div className="text-[11.5px] text-muted">
              更新会拉取新版本、重装需要的依赖（可能要几分钟），然后重启 APP。你的设置、对话记录和各项目的 .lab/ 不会动。
            </div>
          </>
        )}
        {busy === "apply" && <div className="text-accent">正在更新，请不要关闭 APP…</div>}
        {error && <div className="whitespace-pre-wrap rounded-lg bg-critical/10 px-3 py-2 text-critical">{error}</div>}
        {/* the legal notices an interactive program shows (AGPL section 5(d)): copyright, license, no warranty, source */}
        <div className="border-t border-line pt-2.5 text-[11px] leading-5 text-muted">
          Principal · Copyright © 2026 Yufei Zhao<br />
          以 {info?.repo
            ? <a href={`${info.repo}/blob/main/LICENSE`} target="_blank" rel="noreferrer" className="text-accent hover:underline">AGPL-3.0-only</a>
            : "AGPL-3.0-only"} 许可发布，不提供任何担保。
          {info?.repo && <> · <a href={info.repo} target="_blank" rel="noreferrer" className="text-accent hover:underline">源码（GitHub）</a></>}
        </div>
      </div>
    </Modal>
  );
}
