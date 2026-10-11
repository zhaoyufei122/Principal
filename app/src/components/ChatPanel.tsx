import { forwardRef, useEffect, useImperativeHandle, useLayoutEffect, useRef, useState } from "react";
import Markdown from "react-markdown";
import remarkBreaks from "remark-breaks";
import remarkGfm from "remark-gfm";
import type { Approval, Catalog, Msg, SessionInfo } from "../types";
import { clock } from "../util";
import { ApprovalCard } from "./HQ";
import { ArrowUpIcon, MonitorIcon, PhoneIcon, StopIcon } from "./icons";
import { ProviderIcon } from "./Sidebar";
import { BrainPicker } from "./ui";

function MenuItem({ onClick, children }: { onClick: () => void; children: React.ReactNode }) {
  return (
    <button onClick={onClick} className="flex w-full flex-col items-start px-3 py-1.5 text-left hover:bg-sunken [&>small]:text-[10.5px] [&>small]:text-muted">
      {children}
    </button>
  );
}

const ICON: Record<string, string> = { claude: "claude", codex: "openai" };

function ThinkingStep({ m }: { m: Msg }) {
  const [open, setOpen] = useState(false);
  const has = !!m.text.trim();
  return (
    <div>
      <button disabled={!has} onClick={() => setOpen(!open)}
              className="flex max-w-full items-center gap-1.5 text-left hover:text-ink2 disabled:cursor-default">
        <span className="shrink-0 text-human">✻</span>
        <span className="shrink-0">思考</span>
        {has && !open && <span className="truncate opacity-80">· {m.text.trim().split("\n")[0]}</span>}
        {!has && <span className="opacity-60">（内容未公开）</span>}
      </button>
      {open && <div className="mt-1 whitespace-pre-wrap border-l-2 border-line pl-3 text-[12px] italic leading-5 text-ink2">{m.text}</div>}
    </div>
  );
}

function ToolStep({ m }: { m: Msg }) {
  const [open, setOpen] = useState(false);
  const dot = m.pending ? "animate-pulse bg-accent" : m.detail?.ok === false ? "bg-critical" : "bg-good";
  return (
    <div>
      <button onClick={() => setOpen(!open)} className="flex max-w-full items-center gap-2 text-left hover:text-ink2">
        <span className={`h-1.5 w-1.5 shrink-0 rounded-full ${dot}`} />
        <span className="truncate" title={m.text}>{m.text}</span>
      </button>
      {open && (
        <div className="ml-3.5 mt-1 space-y-1.5">
          {m.detail?.input && (
            <pre className="max-h-40 overflow-auto whitespace-pre-wrap rounded-lg bg-sunken px-2.5 py-1.5 font-mono text-[11px] leading-[1.5] text-ink">{m.detail.input}</pre>
          )}
          {m.pending ? <div className="text-[11px] text-muted">运行中…</div> : m.detail?.output !== undefined && (
            <pre className={`max-h-60 overflow-auto whitespace-pre-wrap rounded-lg px-2.5 py-1.5 font-mono text-[11px] leading-[1.5] ring-1 ${
              m.detail.ok === false ? "bg-critical/5 text-ink ring-critical/30" : "bg-panel text-ink2 ring-line"}`}>{m.detail.output || "（没有输出）"}</pre>
          )}
        </div>
      )}
    </div>
  );
}

/** A run of thinking and tool steps, folded like a terminal transcript; the live one starts open. */
function Steps({ steps, live = false }: { steps: Msg[]; live?: boolean }) {
  const [open, setOpen] = useState(live);
  useEffect(() => { if (live) setOpen(true); }, [live]);
  const tools = steps.filter((x) => x.role === "tool").length;
  const thought = steps.some((x) => x.role === "thinking");
  const label = [thought ? "思考" : "", tools ? `${tools} 个操作` : ""].filter(Boolean).join("与 ");
  const last = steps[steps.length - 1];
  const running = live && steps.some((x) => x.pending);
  return (
    <div className="text-[12px] text-muted">
      <button onClick={() => setOpen(!open)} className="flex max-w-full items-center gap-1.5 rounded-md px-1.5 py-0.5 hover:bg-sunken hover:text-ink2">
        <span className={`transition-transform ${open ? "rotate-90" : ""}`}>▸</span>
        <span className="shrink-0">{label}</span>
        {running && <span className="h-1.5 w-1.5 shrink-0 animate-pulse rounded-full bg-accent" />}
        {!open && last && <span className="truncate opacity-80">· {last.role === "tool" ? last.text : "思考"}</span>}
      </button>
      {open && (
        <div className="ml-[7px] mt-1 space-y-1.5 border-l border-line pl-3">
          {steps.map((x, i) => x.role === "tool" ? <ToolStep key={i} m={x} /> : <ThinkingStep key={i} m={x} />)}
        </div>
      )}
    </div>
  );
}

function group(messages: Msg[]): (Msg | Msg[])[] {
  const out: (Msg | Msg[])[] = [];
  for (const m of messages) {
    const last = out[out.length - 1];
    if (m.role === "tool" || m.role === "thinking") {
      if (Array.isArray(last)) last.push(m);
      else out.push([m]);
    } else out.push(m);
  }
  return out;
}

function Message({ m }: { m: Msg }) {
  if (m.role === "user") {
    const fromAgent = m.via === "lab"; // another role talking to this one
    const Icon = m.via === "telegram" ? PhoneIcon : MonitorIcon;
    return (
      <div className="flex flex-col items-end">
        <div className="mb-1 flex items-center gap-1 text-[10.5px] text-muted">
          {!fromAgent && <Icon className="h-3 w-3" />}
          {m.label ?? (m.via === "telegram" ? "Telegram" : m.via === "terminal" ? "终端" : "APP")} · {clock(m.ts)}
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
  onLoadMore?: () => void;           // older messages exist beyond what is shown
  live?: Msg[];                      // the turn in progress, streamed
  onSend: (text: string) => Promise<void>;
  onCancel: () => void;
  onPatch: (body: { model?: string; effort?: string }) => void;
  onDecide: (id: string, ok: boolean) => void;
}>(function ChatPanel(p, ref) {
  const [text, setText] = useState("");
  const [sending, setSending] = useState(false);
  const [menu, setMenu] = useState(false);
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
  }, [p.messages.length, working, p.activity, p.approvals.length, p.sessionKey, p.viewing, p.live]);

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
    : "给秘书发消息…";

  return (
    <section className="flex min-h-0 flex-1 flex-col bg-panel">
      <header className="flex h-14 shrink-0 items-center gap-3 border-b border-line px-4">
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
        {isLab && (
          <div className="relative">
            <button onClick={() => setMenu(!menu)} title="会话"
                    className="grid h-8 w-8 place-items-center rounded-lg text-[16px] leading-none text-muted hover:bg-sunken hover:text-ink">⋯</button>
            {menu && (
              <>
                <div className="fixed inset-0 z-30" onClick={() => setMenu(false)} />
                <div className="absolute right-0 top-9 z-40 w-60 rounded-xl bg-panel py-1.5 text-[12.5px] shadow-2xl ring-1 ring-line">
                  {p.onRotate && <MenuItem onClick={() => { setMenu(false); p.onRotate?.(); }}>开新会话<small>旧会话保留，可随时翻看</small></MenuItem>}
                  {p.onAdopt && <MenuItem onClick={() => { setMenu(false); p.onAdopt?.(); }}>接续已有会话…<small>接着你在终端里开过的会话</small></MenuItem>}
                  {past.length > 0 && <div className="mx-3 my-1 border-t border-line" />}
                  {past.map((x) => (
                    <MenuItem key={x.id} onClick={() => { setMenu(false); p.onView(x.id); }}>
                      旧会话<small>{clock(x.ended)} 结束 · {x.id.slice(0, 8)}</small>
                    </MenuItem>
                  ))}
                </div>
              </>
            )}
          </div>
        )}
      </header>
      {p.viewing && (
        <div className="flex shrink-0 items-center justify-between gap-2 bg-sunken px-4 py-1.5 text-[11.5px] text-ink2">
          <span>正在查看旧会话（只读）</span>
          <button onClick={() => p.onView(null)} className="text-accent hover:underline">回到当前会话</button>
        </div>
      )}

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
        {p.onLoadMore && (
          <div className="text-center">
            <button onClick={() => { stick.current = false; p.onLoadMore?.(); }}
                    className="rounded-full px-3 py-1 text-[11.5px] text-muted ring-1 ring-line hover:bg-sunken hover:text-ink">
              加载更早的消息
            </button>
          </div>
        )}
        {group(p.messages).map((m, i) => Array.isArray(m)
          ? <Steps key={`s-${m[0].ts}-${i}`} steps={m} />
          : <Message key={`${m.ts}-${i}`} m={m} />)}
        {!p.viewing && p.live && group(p.live).map((m, i, all) => Array.isArray(m)
          ? <Steps key={`ls-${i}`} steps={m} live={working && i === all.length - 1} />
          : <div key={`lt-${i}`} className="md text-[13.5px] leading-6"><Markdown remarkPlugins={[remarkGfm, remarkBreaks]}>{m.text}</Markdown></div>)}
        {working && !p.viewing && !p.live?.length && (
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
        <div className={`rounded-2xl bg-sunken px-3 pb-2 pt-2.5 ring-1 ring-line focus-within:ring-accent ${p.viewing ? "opacity-60" : ""}`}>
          <textarea ref={input} value={text} rows={1} placeholder={placeholder} disabled={!!p.viewing}
                    onChange={(e) => setText(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); send(); }
                    }}
                    className="block max-h-[180px] min-h-[24px] w-full resize-none bg-transparent text-[13.5px] leading-6 outline-none placeholder:text-muted" />
          <div className="mt-1.5 flex items-center gap-2">
            {p.session && (
              <BrainPicker catalog={p.catalog} lockProvider compact
                           value={{ provider: p.session.provider, model: p.session.model, effort: p.session.effort }}
                           onChange={(b) => p.onPatch({ model: b.model, effort: b.effort })} />
            )}
            <div className="flex-1" />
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
      </div>
    </section>
  );
});
