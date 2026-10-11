import { forwardRef, useEffect, useImperativeHandle, useLayoutEffect, useRef, useState } from "react";
import Markdown from "react-markdown";
import remarkBreaks from "remark-breaks";
import remarkGfm from "remark-gfm";
import type { Approval, Catalog, Msg, SessionInfo } from "../types";
import { clock } from "../util";
import { ApprovalCard } from "./HQ";
import { ArrowUpIcon, MonitorIcon, PhoneIcon, RefreshIcon, StopIcon } from "./icons";
import { ProviderIcon } from "./Sidebar";
import { BrainPicker, selectCls } from "./ui";

const ICON: Record<string, string> = { claude: "claude", codex: "openai" };

function Message({ m }: { m: Msg }) {
  if (m.role === "user") {
    const fromAgent = m.via === "lab"; // another role talking to this one
    const Icon = m.via === "telegram" ? PhoneIcon : MonitorIcon;
    return (
      <div className="flex flex-col items-end">
        <div className="mb-1 flex items-center gap-1 text-[10.5px] text-muted">
          {!fromAgent && <Icon className="h-3 w-3" />}
          {m.label ?? (m.via === "telegram" ? "Telegram" : "APP")} · {clock(m.ts)}
        </div>
        {/* amber only for you; other roles' messages stay neutral */}
        <div className={`max-w-[88%] whitespace-pre-wrap rounded-2xl rounded-tr-md px-3.5 py-2 text-[13.5px] leading-6 ring-1 ${
          fromAgent ? "bg-sunken ring-line" : "bg-human-soft ring-human/25"}`}>
          {m.text}
        </div>
      </div>
    );
  }
  if (m.role === "system") {
    return <div className="mx-auto max-w-[90%] text-center text-[11.5px] leading-5 text-muted">{m.text}</div>;
  }
  if (m.role === "cancelled") {
    return <div className="text-center text-[11.5px] text-muted">⏹ 已叫停 · {clock(m.ts)}</div>;
  }
  if (m.role === "error") {
    return (
      <div className="rounded-xl bg-critical/10 px-3.5 py-2.5 text-[12.5px] leading-5 text-ink ring-1 ring-critical/30">
        <div className="mb-1 font-medium">这一轮出错了</div>
        <pre className="whitespace-pre-wrap font-mono text-[11.5px] text-ink2">{m.text}</pre>
      </div>
    );
  }
  return (
    <div>
      <div className="md text-[13.5px] leading-6"><Markdown remarkPlugins={[remarkGfm, remarkBreaks]}>{m.text}</Markdown></div>
      <div className="mt-1 text-[10.5px] text-muted">{clock(m.ts)}</div>
    </div>
  );
}

export type ChatHandle = { focus: () => void };
export type Target = { key: string; label: string; group: string };

export const ChatPanel = forwardRef<ChatHandle, {
  sessionKey: string;
  session?: SessionInfo;
  catalog: Catalog;
  targets: Target[];
  messages: Msg[];
  activity: string | null;
  approvals: Approval[];
  viewing: string | null;            // an old session being read, or null for the current one
  onTarget: (key: string) => void;
  onView: (sessionId: string | null) => void;
  onRotate?: () => void;             // lab roles only
  onAdopt?: () => void;              // lab roles only: continue an existing CLI session
  onSend: (text: string) => Promise<void>;
  onCancel: () => void;
  onPatch: (body: { model?: string; effort?: string }) => void;
  onDecide: (id: string, ok: boolean) => void;
}>(function ChatPanel(p, ref) {
  const [text, setText] = useState("");
  const [sending, setSending] = useState(false);
  const input = useRef<HTMLTextAreaElement>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const stick = useRef(true);
  const working = p.session?.state === "working";
  const isLab = p.sessionKey.startsWith("lab:");
  const isPI = p.sessionKey.endsWith(":pi");
  const past = [...(p.session?.past_sessions ?? [])].reverse();

  useImperativeHandle(ref, () => ({ focus: () => input.current?.focus() }));

  useEffect(() => { stick.current = true; }, [p.sessionKey, p.viewing]);
  useLayoutEffect(() => {
    const el = scroller.current;
    if (el && stick.current) el.scrollTop = el.scrollHeight;
  }, [p.messages.length, working, p.activity, p.approvals.length, p.sessionKey, p.viewing]);

  useEffect(() => {
    const el = input.current;
    if (!el) return;
    el.style.height = "0px";
    el.style.height = `${Math.min(el.scrollHeight, 180)}px`;
  }, [text]);

  const send = async () => {
    const t = text.trim();
    if (!t || sending) return;
    setSending(true);
    try {
      await p.onSend(t);
      setText("");
      stick.current = true;
    } finally {
      setSending(false);
    }
  };

  const mine = p.approvals.filter((a) => a.info.session_key === p.sessionKey);
  const groups = [...new Set(p.targets.map((t) => t.group))];
  const placeholder = p.viewing ? "这是旧会话，只能查看"
    : working ? "这一轮结束后处理…"
    : isLab ? (isPI ? "给 PI 下指示（最高优先级）" : "直接下指示（最高优先级，PI 会收到通知）")
    : "给秘书发消息（Shift+Enter 换行）";

  return (
    <section className="flex min-h-0 flex-1 flex-col bg-panel">
      <header className="shrink-0 border-b border-line px-4 py-3">
        <div className="flex items-center gap-3">
          <ProviderIcon provider={ICON[p.session?.provider ?? "claude"] ?? "claude"} />
          <div className="min-w-0 flex-1">
            <select value={p.sessionKey} onChange={(e) => p.onTarget(e.target.value)} title="切换对话对象"
                    className="-ml-1 max-w-full cursor-pointer truncate rounded-md bg-transparent px-1 py-0.5 text-[14px] font-semibold outline-none hover:bg-sunken">
              {groups.map((g) => (
                <optgroup key={g} label={g}>
                  {p.targets.filter((t) => t.group === g).map((t) => <option key={t.key} value={t.key}>{t.label}</option>)}
                </optgroup>
              ))}
            </select>
            {working && <div className="px-0.5 text-[11px] text-accent">工作中…</div>}
          </div>
        </div>
        {p.session && (
          <div className="mt-2 flex flex-wrap items-center gap-1.5">
            <BrainPicker catalog={p.catalog} lockProvider
                         value={{ provider: p.session.provider, model: p.session.model, effort: p.session.effort }}
                         onChange={(b) => p.onPatch({ model: b.model, effort: b.effort })} />
            {isLab && (
              <>
                <select className={selectCls} value={p.viewing ?? ""} title="会话" onChange={(e) => p.onView(e.target.value || null)}>
                  <option value="">当前会话</option>
                  {past.map((s) => <option key={s.id} value={s.id}>旧会话 · {clock(s.ended)} 结束</option>)}
                </select>
                {p.onAdopt && (
                  <button onClick={p.onAdopt} title="接续本机已有的会话"
                          className="rounded-lg px-2 py-1 text-[12px] text-ink2 ring-1 ring-line hover:bg-sunken hover:text-ink">接续…</button>
                )}
                {p.onRotate && (
                  <button onClick={p.onRotate} title="开新会话（旧会话保留）"
                          className="rounded-lg p-1.5 text-muted ring-1 ring-line hover:bg-sunken hover:text-ink">
                    <RefreshIcon className="h-3.5 w-3.5" />
                  </button>
                )}
              </>
            )}
          </div>
        )}
      </header>

      <div ref={scroller} className="min-h-0 flex-1 space-y-5 overflow-y-auto px-4 py-4"
           onScroll={(e) => {
             const el = e.currentTarget;
             stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
           }}>
        {p.messages.length === 0 && (
          <div className="mt-16 text-center text-[13px] text-muted">
            {isLab ? "这个岗位还没有对话。" : <>这里会显示你和秘书的全部对话，<br />包括从 Telegram 发来的。</>}
          </div>
        )}
        {p.messages.map((m, i) => <Message key={`${m.ts}-${i}`} m={m} />)}
        {working && !p.viewing && (
          <div className="flex items-center gap-2 text-[12.5px] text-ink2">
            <span className="flex gap-0.5">
              {[0, 1, 2].map((i) => <span key={i} className="h-1.5 w-1.5 animate-bounce rounded-full bg-accent" style={{ animationDelay: `${i * 120}ms` }} />)}
            </span>
            <span className="truncate">{p.activity ?? "思考中…"}</span>
          </div>
        )}
        {!p.viewing && mine.map((a) => (
          <ApprovalCard key={a.id} a={a} who={p.session?.label ?? "秘书"} compact onDecide={(ok) => p.onDecide(a.id, ok)} />
        ))}
      </div>

      <div className="shrink-0 border-t border-line p-3">
        <div className={`flex items-end gap-2 rounded-2xl bg-sunken px-3 py-2 ring-1 ring-line focus-within:ring-accent ${p.viewing ? "opacity-60" : ""}`}>
          <textarea ref={input} value={text} rows={1} placeholder={placeholder} disabled={!!p.viewing}
                    onChange={(e) => setText(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); send(); }
                    }}
                    className="max-h-[180px] min-h-[24px] flex-1 resize-none bg-transparent py-1 text-[13.5px] leading-6 outline-none placeholder:text-muted" />
          {working && !p.viewing ? (
            <button onClick={p.onCancel} title="叫停这一轮"
                    className="grid h-8 w-8 shrink-0 place-items-center rounded-full bg-ink text-panel hover:opacity-90">
              <StopIcon className="h-3.5 w-3.5" />
            </button>
          ) : (
            <button onClick={send} disabled={!text.trim() || sending || !!p.viewing} title="发送 (Enter)"
                    className="grid h-8 w-8 shrink-0 place-items-center rounded-full bg-accent text-white disabled:opacity-40">
              <ArrowUpIcon className="h-4 w-4" />
            </button>
          )}
        </div>
      </div>
    </section>
  );
});
