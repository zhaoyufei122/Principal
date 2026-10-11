import { forwardRef, useEffect, useImperativeHandle, useLayoutEffect, useRef, useState } from "react";
import Markdown from "react-markdown";
import remarkBreaks from "remark-breaks";
import remarkGfm from "remark-gfm";
import type { Approval, Msg, SessionInfo } from "../types";
import { CLAUDE_MODELS, clock, EFFORTS } from "../util";
import { ApprovalCard } from "./HQ";
import { ArrowUpIcon, MonitorIcon, PhoneIcon, StopIcon } from "./icons";
import { ProviderIcon } from "./Sidebar";

function Source({ m }: { m: Msg }) {
  const tg = m.via === "telegram";
  const Icon = tg ? PhoneIcon : MonitorIcon;
  return (
    <span className="flex items-center gap-1">
      <Icon className="h-3 w-3" />
      {m.label ?? (tg ? "Telegram" : "APP")} · {clock(m.ts)}
    </span>
  );
}

function Message({ m }: { m: Msg }) {
  if (m.role === "user") {
    return (
      <div className="flex flex-col items-end">
        <div className="mb-1 text-[10.5px] text-muted"><Source m={m} /></div>
        {/* amber tint: this is you */}
        <div className="max-w-[88%] whitespace-pre-wrap rounded-2xl rounded-tr-md bg-human-soft px-3.5 py-2 text-[13.5px] leading-6 ring-1 ring-human/25">
          {m.text}
        </div>
      </div>
    );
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

export const ChatPanel = forwardRef<ChatHandle, {
  sessionKey: string;
  title: string;
  session?: SessionInfo;
  messages: Msg[];
  activity: string | null;
  approvals: Approval[];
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

  useImperativeHandle(ref, () => ({ focus: () => input.current?.focus() }));

  useLayoutEffect(() => {
    const el = scroller.current;
    if (el && stick.current) el.scrollTop = el.scrollHeight;
  }, [p.messages.length, working, p.activity, p.approvals.length]);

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

  return (
    <section className="flex min-h-0 flex-col border-l border-line bg-panel">
      <header className="flex h-16 shrink-0 items-center gap-3 border-b border-line px-4">
        <ProviderIcon provider={p.session?.provider ?? "claude"} />
        <div className="min-w-0 flex-1">
          <div className="text-[14px] font-semibold">{p.title}</div>
          <div className="text-[11px] text-muted">{working ? "工作中…" : "和 Telegram 是同一个会话"}</div>
        </div>
        {p.session && (
          <div className="flex items-center gap-1.5">
            <select value={p.session.model} onChange={(e) => p.onPatch({ model: e.target.value })} title="模型"
                    className="rounded-lg bg-sunken px-2 py-1 text-[12px] text-ink outline-none ring-1 ring-line focus:ring-accent">
              {CLAUDE_MODELS.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
            </select>
            <select value={p.session.effort} onChange={(e) => p.onPatch({ effort: e.target.value })} title="effort"
                    className="rounded-lg bg-sunken px-2 py-1 text-[12px] text-ink outline-none ring-1 ring-line focus:ring-accent">
              {EFFORTS.map((e) => <option key={e} value={e}>{e}</option>)}
            </select>
          </div>
        )}
      </header>

      <div ref={scroller} className="min-h-0 flex-1 space-y-5 overflow-y-auto px-4 py-4"
           onScroll={(e) => {
             const el = e.currentTarget;
             stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
           }}>
        {p.messages.length === 0 && (
          <div className="mt-16 text-center text-[13px] text-muted">这里会显示你和秘书的全部对话，<br />包括从 Telegram 发来的。</div>
        )}
        {p.messages.map((m, i) => <Message key={`${m.ts}-${i}`} m={m} />)}
        {working && (
          <div className="flex items-center gap-2 text-[12.5px] text-ink2">
            <span className="flex gap-0.5">
              {[0, 1, 2].map((i) => <span key={i} className="h-1.5 w-1.5 animate-bounce rounded-full bg-accent" style={{ animationDelay: `${i * 120}ms` }} />)}
            </span>
            <span className="truncate">{p.activity ?? "思考中…"}</span>
          </div>
        )}
        {mine.map((a) => <ApprovalCard key={a.id} a={a} compact onDecide={(ok) => p.onDecide(a.id, ok)} />)}
      </div>

      <div className="shrink-0 border-t border-line p-3">
        <div className="flex items-end gap-2 rounded-2xl bg-sunken px-3 py-2 ring-1 ring-line focus-within:ring-accent">
          <textarea ref={input} value={text} rows={1} placeholder={`给${p.title}发消息…`}
                    onChange={(e) => setText(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); send(); }
                    }}
                    className="max-h-[180px] min-h-[24px] flex-1 resize-none bg-transparent py-1 text-[13.5px] leading-6 outline-none placeholder:text-muted" />
          {working ? (
            <button onClick={p.onCancel} title="叫停这一轮"
                    className="grid h-8 w-8 shrink-0 place-items-center rounded-full bg-ink text-panel hover:opacity-90">
              <StopIcon className="h-3.5 w-3.5" />
            </button>
          ) : (
            <button onClick={send} disabled={!text.trim() || sending} title="发送 (Enter)"
                    className="grid h-8 w-8 shrink-0 place-items-center rounded-full bg-accent text-white disabled:opacity-40">
              <ArrowUpIcon className="h-4 w-4" />
            </button>
          )}
        </div>
        <div className="mt-1.5 px-1 text-[10.5px] text-muted">Enter 发送 · Shift+Enter 换行{working ? " · 现在发的消息会排在这一轮之后" : ""}</div>
      </div>
    </section>
  );
});
