import { forwardRef, useEffect, useImperativeHandle, useLayoutEffect, useRef, useState } from "react";
import Markdown from "react-markdown";
import remarkBreaks from "remark-breaks";
import remarkGfm from "remark-gfm";
import type { Approval, Catalog, Command, Msg, SessionInfo } from "../types";
import { clock, externalBy, span, tenure, VENDOR_ICON } from "../util";
import { ApprovalCard } from "./HQ";
import { fileUrl, upload } from "../api";
import { ArrowUpIcon, CheckIcon, CopyIcon, FileIcon, MonitorIcon, PaperclipIcon, PhoneIcon, StopIcon, XIcon } from "./icons";
import { ProviderIcon } from "./Sidebar";
import { BrainPicker, Select, type Brain } from "./ui";
import { TerminalView } from "./Terminal";
import { api } from "../api";

function MenuItem({ onClick, children }: { onClick: () => void; children: React.ReactNode }) {
  return (
    <button onClick={onClick} className="flex w-full flex-col items-start px-3 py-1.5 text-left hover:bg-sunken [&>small]:text-[10.5px] [&>small]:text-muted">
      {children}
    </button>
  );
}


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

/** Where a message of yours came from, when it has no label of its own. */
const VIA: Record<string, string> = { telegram: "Telegram", feishu: "飞书", terminal: "终端", app: "APP" };

const IMAGE = /\.(png|jpe?g|gif|webp|bmp)$/i;
const ATTACHMENT = /^\[附件(?:已保存)?：(.+)\]$/;

/** "[附件已保存：/path]" lines (from the APP or Telegram) become thumbnails or file chips. */
function splitAttachments(text: string): { body: string; files: string[] } {
  const files: string[] = [];
  const body = text.split("\n").filter((line) => {
    const m = line.trim().match(ATTACHMENT);
    if (m) files.push(m[1].trim());
    return !m;
  }).join("\n").trim();
  return { body, files };
}

const baseName = (p: string) => p.split("/").pop()?.replace(/^\d{8}_\d{6}_(?:[0-9a-f]{4}_)?/, "") ?? p;

function Attachments({ files, onOpen, start = false }: { files: string[]; onOpen: (src: string) => void; start?: boolean }) {
  if (!files.length) return null;
  return (
    <div className={`mt-1.5 flex max-w-[88%] flex-wrap gap-1.5 ${start ? "justify-start" : "justify-end"}`}>
      {files.map((f) => IMAGE.test(f) ? (
        <button key={f} onClick={() => onOpen(fileUrl(f))} className="overflow-hidden rounded-xl ring-1 ring-line hover:ring-accent/50">
          <img src={fileUrl(f)} alt={baseName(f)} className="h-32 max-w-[220px] object-cover" loading="lazy" />
        </button>
      ) : (
        <span key={f} title={f} className="flex items-center gap-1.5 rounded-xl bg-panel px-2.5 py-1.5 text-[12px] text-ink2 ring-1 ring-line">
          <FileIcon className="h-3.5 w-3.5" /> {baseName(f)}
        </span>
      ))}
    </div>
  );
}

function CopyButton({ text, className = "" }: { text: string; className?: string }) {
  const [done, setDone] = useState(false);
  return (
    <button title="复制" className={`rounded-md p-1 text-muted hover:bg-sunken hover:text-ink ${className}`}
            onClick={() => { navigator.clipboard.writeText(text).then(() => { setDone(true); setTimeout(() => setDone(false), 1200); }); }}>
      {done ? <CheckIcon className="h-3.5 w-3.5 text-good" /> : <CopyIcon className="h-3.5 w-3.5" />}
    </button>
  );
}

/** Code blocks get a copy button, like the desktop chat apps. */
const MD_COMPONENTS = {
  pre: ({ children }: { children?: React.ReactNode }) => {
    const code = (children as any)?.props?.children;
    return (
      <div className="group/code relative">
        <pre>{children}</pre>
        {typeof code === "string" && <CopyButton text={code.replace(/\n$/, "")} className="absolute right-1.5 top-1.5 hidden bg-panel/80 group-hover/code:block" />}
      </div>
    );
  },
};

function Lightbox({ src, onClose }: { src: string; onClose: () => void }) {
  useEffect(() => {
    const k = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [onClose]);
  return (
    <div className="fixed inset-0 z-50 grid cursor-zoom-out place-items-center bg-black/70 p-8" onClick={onClose}>
      <img src={src} className="max-h-full max-w-full rounded-xl shadow-2xl" alt="" />
    </div>
  );
}

const CHANGE: Record<string, [string, string]> = { A: ["新增", "text-good"], M: ["修改", "text-accent"], D: ["删除", "text-critical"] };

/** What a turn changed in the lab's files: measured by Principal before and after the turn, and undoable. */
function Changes({ m }: { m: Msg }) {
  const [open, setOpen] = useState(false);
  const [done, setDone] = useState<string | null>(null);
  const files = m.files ?? [];
  const add = files.reduce((n, f) => n + (f.add ?? 0), 0);
  const del = files.reduce((n, f) => n + (f.del ?? 0), 0);
  const undo = async () => {
    if (!m.lab || !m.before || !m.after) return;
    if (!confirm(`把这 ${m.count} 个文件恢复到这一轮开始前的样子？\n这一轮之后又被改过的文件不会动。撤销前会先记录一次，撤销本身也能找回。`)) return;
    try {
      const r = await api.undo(m.lab, m.before, m.after);
      setDone(`已撤销 ${r.undone.length} 个文件${r.kept.length ? `；${r.kept.length} 个之后又被改过，没动` : ""}`);
    } catch (e) { setDone(String((e as Error).message ?? e)); }
  };
  return (
    <div className="text-[12px] text-muted">
      <button onClick={() => setOpen(!open)} className="flex max-w-full items-center gap-1.5 rounded-md px-1.5 py-0.5 hover:bg-sunken hover:text-ink2">
        <span className={`transition-transform ${open ? "rotate-90" : ""}`}>▸</span>
        <FileIcon className="h-3.5 w-3.5 shrink-0" />
        <span>改动了 {m.count} 个文件</span>
        {(add > 0 || del > 0) && <span className="font-mono text-[11px]"><span className="text-good">+{add}</span> <span className="text-critical">−{del}</span></span>}
      </button>
      {open && (
        <div className="ml-[7px] mt-1 space-y-1 border-l border-line pl-3">
          {files.map((f) => (
            <div key={f.path} className="flex items-center gap-2 font-mono text-[11px]">
              <span className={`w-7 shrink-0 font-sans ${CHANGE[f.status]?.[1]}`}>{CHANGE[f.status]?.[0] ?? f.status}</span>
              <span className="min-w-0 flex-1 truncate text-ink2" title={f.path}>{f.path}</span>
              {f.add !== null && <span className="shrink-0"><span className="text-good">+{f.add}</span> <span className="text-critical">−{f.del}</span></span>}
            </div>
          ))}
          {(m.count ?? 0) > files.length && <div className="text-[11px]">…一共 {m.count} 个</div>}
          {!!m.concurrent?.length && <div className="text-[11px]">这段时间 {m.concurrent.join("、")} 也在干活，可能包含它们的改动。</div>}
          <div className="flex items-center gap-2 pt-0.5 text-[11px]">
            <span>Principal 对比这一轮前后的文件得出</span>
            {done ? <span className="text-ink2">· {done}</span>
              : <button onClick={undo} className="rounded-full px-2 py-px text-critical ring-1 ring-critical/40 hover:bg-critical/10">撤销这些改动</button>}
          </div>
        </div>
      )}
    </div>
  );
}

function Message({ m, onOpen }: { m: Msg; onOpen: (src: string) => void }) {
  if (m.role === "changes") return <Changes m={m} />;
  if (m.role === "command") { // a slash command you ran: its output, never seen by the model
    return (
      <div>
        <div className="mb-1 flex items-center gap-1.5 font-mono text-[11.5px] text-muted">
          <span className="text-human">›</span><span className="text-ink2">{m.command}</span><span className="font-sans">· {clock(m.ts)}</span>
        </div>
        <div className="md rounded-xl bg-sunken/70 px-3.5 py-2.5 text-[12.5px] leading-5 ring-1 ring-line">
          <Markdown remarkPlugins={[remarkGfm]} components={MD_COMPONENTS}>{m.text}</Markdown>
        </div>
      </div>
    );
  }
  if (m.role === "user") {
    const fromAgent = m.via === "lab"; // another role talking to this one
    const Icon = m.via === "telegram" || m.via === "feishu" ? PhoneIcon : MonitorIcon;
    const { body, files } = splitAttachments(m.text);
    return (
      <div className="flex flex-col items-end">
        <div className="mb-1 flex items-center gap-1 text-[10.5px] text-muted">
          {!fromAgent && <Icon className="h-3 w-3" />}
          {m.label ?? (VIA[m.via ?? ""] ?? "APP")} · {clock(m.ts)}
        </div>
        {/* amber only for you; other roles' messages stay neutral */}
        {body && (
          <div className={`max-w-[88%] whitespace-pre-wrap rounded-2xl rounded-tr-md px-3.5 py-2 text-[13.5px] leading-6 ring-1 ${
            fromAgent ? "bg-sunken ring-line" : "bg-human-soft ring-human/25"}`}>
            {body}
          </div>
        )}
        <Attachments files={files} onOpen={onOpen} />
      </div>
    );
  }
  if (m.role === "sent") { // what it sent to your phone with `lab send`: shown here as well
    const { body, files } = splitAttachments(m.text);
    return (
      <div>
        <div className="mb-1 flex items-center gap-1 text-[10.5px] text-muted">
          <PhoneIcon className="h-3 w-3" /> 已发到{m.label ?? "手机"} · {clock(m.ts)}
        </div>
        {body && (
          <div className="md max-w-[88%] rounded-2xl rounded-tl-md bg-sunken/70 px-3.5 py-2 text-[13.5px] leading-6 ring-1 ring-line">
            <Markdown remarkPlugins={[remarkGfm, remarkBreaks]} components={MD_COMPONENTS}>{body}</Markdown>
          </div>
        )}
        <Attachments files={files} onOpen={onOpen} start />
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
    <div className="group/msg">
      <div className="md text-[13.5px] leading-6"><Markdown remarkPlugins={[remarkGfm, remarkBreaks]} components={MD_COMPONENTS}>{m.text}</Markdown></div>
      <div className="mt-0.5 flex h-6 items-center gap-1 text-[10.5px] text-muted">
        {clock(m.ts)}
        <CopyButton text={m.text} className="invisible group-hover/msg:visible" />
      </div>
    </div>
  );
}

type Tab = "chat" | "term" | "dev";
export type ChatHandle = { focus: () => void; show: (tab: Tab, key: string) => void };
type Pending = { id: string; name: string; preview?: string; path?: string; error?: string };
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
  onRotate?: () => void;             // a new person (session) in this role
  onAdopt?: () => void;              // lab roles only: continue an existing CLI session
  onLoadMore?: () => void;           // older messages exist beyond what is shown
  live?: Msg[];                      // the turn in progress, streamed
  onSend: (text: string, attachments: string[]) => Promise<void>;
  onCancel: () => void;
  onPatch: (body: { model?: string; effort?: string }) => void;
  onSwitch: (to: Brain) => void;     // another vendor: needs a new session, the parent confirms
  onDecide: (id: string, ok: boolean) => void;
  device?: React.ReactNode;          // a robot's keeper: your own terminal on the robot (直连)
}>(function ChatPanel(p, ref) {
  const [text, setText] = useState("");
  const [sending, setSending] = useState(false);
  const [menu, setMenu] = useState(false);
  const [files, setFiles] = useState<Pending[]>([]);
  const [dragging, setDragging] = useState(false);
  const [lightbox, setLightbox] = useState<string | null>(null);
  const [tabs, setTabs] = useState<Record<string, Tab>>({}); // which tab each conversation shows
  const [cmds, setCmds] = useState<Command[]>([]);   // slash commands this role offers
  const [pick, setPick] = useState(0);
  const [menuOff, setMenuOff] = useState(false);     // Esc closed the menu until the text changes
  const con = p.session?.console;
  const offered: Tab[] = p.viewing ? ["chat"] : ["chat", ...(con?.capable ? ["term" as const] : []), ...(p.device ? ["dev" as const] : [])];
  const tab = offered.includes(tabs[p.sessionKey] ?? "chat") ? tabs[p.sessionKey] ?? "chat" : "chat";
  const setTab = (t: Tab) => setTabs((cur) => ({ ...cur, [p.sessionKey]: t }));
  const picker = useRef<HTMLInputElement>(null);
  const uploading = files.some((f) => !f.path);

  const addFiles = (list: FileList | File[]) => {
    for (const file of Array.from(list)) {
      const id = Math.random().toString(36).slice(2);
      const name = file.name || `截图_${new Date().toTimeString().slice(0, 8).replace(/:/g, "")}.png`;
      const preview = file.type.startsWith("image/") ? URL.createObjectURL(file) : undefined;
      setFiles((cur) => [...cur, { id, name, preview }]);
      upload(file, name)
        .then((r) => setFiles((cur) => cur.map((f) => (f.id === id ? { ...f, path: r.path } : f))))
        .catch((e) => setFiles((cur) => cur.map((f) => (f.id === id ? { ...f, error: String(e.message || e) } : f))));
    }
  };
  const input = useRef<HTMLTextAreaElement>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const stick = useRef(true);
  const working = p.session?.state === "working";
  const isLab = p.sessionKey.startsWith("lab:");
  const isPI = p.sessionKey.endsWith(":pi");
  const past = [...(p.session?.past_sessions ?? [])].reverse();
  const on = tenure(p.session);

  useImperativeHandle(ref, () => ({
    focus: () => input.current?.focus(),
    show: (t, key) => setTabs((cur) => ({ ...cur, [key]: t })),
  }));

  // A conversation opens at its latest message: another role, an old session, or back from the terminal tab (the
  // list is drawn afresh then, from the top). Reading further up stops the following; coming back down resumes it.
  const opened = useRef("");
  useLayoutEffect(() => {
    const now = `${p.sessionKey}|${p.viewing ?? ""}|${tab}`;
    if (opened.current !== now) {  // noted while the terminal shows too: coming back is opening it again
      opened.current = now;
      stick.current = true;
    }
    const el = scroller.current;
    if (el && stick.current) el.scrollTop = el.scrollHeight;
  }, [p.messages.length, working, p.activity, p.approvals.length, p.sessionKey, p.viewing, p.live, tab]);

  useEffect(() => {
    const el = input.current;
    if (!el) return;
    el.style.height = "0px";
    el.style.height = `${Math.min(el.scrollHeight, 180)}px`;
  }, [text]);

  // slash commands, as in a CLI: a menu while typing "/", run without asking the model
  const termUp = con?.state === "ready" || con?.state === "busy";
  useEffect(() => {
    api.commands(p.sessionKey).then(setCmds).catch(() => setCmds([]));
  }, [p.sessionKey, p.session?.provider, termUp]);
  const q = text.toLowerCase();
  const menuOpen = !p.viewing && !menuOff && /^\/\S*$/.test(text);
  const matches = menuOpen ? [
    ...cmds.filter((c) => c.name.toLowerCase().startsWith(q)),
    ...cmds.filter((c) => !c.name.toLowerCase().startsWith(q) && q.length > 1 && c.name.toLowerCase().includes(q.slice(1))),
  ] : [];
  useEffect(() => setPick(0), [text]);
  const isCommand = (t: string) => /^\/[A-Za-z][\w:.-]*$/.test(t.split(/\s/)[0]); // not a path like /home/...
  const runCommand = async (t: string) => {
    if (sending) return;
    setSending(true);
    try {
      const r = await api.command(p.sessionKey, t);
      setText("");
      if (r.switch === "term") setTab("term");
      stick.current = true;
    } catch { /* the error shows as a row */ } finally {
      setSending(false);
    }
  };

  const send = async () => {
    const t = text.trim();
    const ready = files.filter((f) => f.path).map((f) => f.path!);
    if ((!t && !ready.length) || sending || uploading) return;
    if (!ready.length && isCommand(t)) return runCommand(t);
    setSending(true);
    try {
      await p.onSend(t, ready);
      setText("");
      files.forEach((f) => f.preview && URL.revokeObjectURL(f.preview));
      setFiles([]);
      stick.current = true;
    } finally {
      setSending(false);
    }
  };

  const mine = p.approvals.filter((a) => a.info.session_key === p.sessionKey);
  const placeholder = p.viewing ? "这是前任的记录，只能查看"
    : working ? (con?.state === "busy" || con?.state === "ready" ? "插话：它下一步就会看到…" : "这一轮结束后处理…")
    : isLab ? (isPI ? `给${p.sessionKey.startsWith("lab:robot") ? "负责人" : " PI "}下指示（最高优先级）` : "直接下指示（最高优先级，PI 会收到通知）")
    : "给秘书发消息…（输入 / 看命令）";

  return (
    <section className="relative flex min-h-0 flex-1 flex-col bg-panel"
             onDragOver={(e) => { if (!p.viewing && e.dataTransfer.types.includes("Files")) { e.preventDefault(); setDragging(true); } }}
             onDragLeave={(e) => { if (e.currentTarget === e.target) setDragging(false); }}
             onDrop={(e) => { e.preventDefault(); setDragging(false); if (!p.viewing && e.dataTransfer.files.length) addFiles(e.dataTransfer.files); }}>
      {dragging && (
        <div className="pointer-events-none absolute inset-2 z-30 grid place-items-center rounded-2xl border-2 border-dashed border-accent bg-accent-soft/70 text-[13px] font-medium text-accent">
          松开即可添加附件
        </div>
      )}
      {lightbox && <Lightbox src={lightbox} onClose={() => setLightbox(null)} />}
      <header className="drag flex h-14 shrink-0 items-center gap-2.5 border-b border-line pl-4 pr-[114px]">
        <ProviderIcon provider={VENDOR_ICON[p.session?.provider ?? "claude"] ?? "claude"} />
        <div className="min-w-0 flex-1">
          <Select value={p.sessionKey} title="切换对话对象" onChange={p.onTarget} className="-ml-1.5"
                  buttonClass="rounded-lg px-1.5 py-0.5 text-[14px] font-semibold text-ink hover:bg-sunken"
                  options={p.targets.map((t) => ({ value: t.key, label: t.label, group: t.group }))} />
          {working && <div className="truncate px-0.5 text-[11px] text-accent">工作中…</div>}
          {!working && p.session?.state !== "external" && on.since && (
            <div className="truncate px-0.5 text-[11px] text-muted" title="一个会话就是坐在这个岗位上的一个人">
              第 {on.n} 任 · 在岗 {span(Date.now() / 1000 - on.since)}
            </div>
          )}
          {p.session?.state === "external" && (() => {
            const by = externalBy(p.session.by, (k) => p.targets.find((t) => t.key === k)?.label ?? k);
            return <div className={`truncate px-0.5 text-[11px] ${by.yours ? "text-human" : "text-accent"}`}>{by.text} · 历史实时同步</div>;
          })()}
        </div>
        {offered.length > 1 && (
          <div className="flex shrink-0 rounded-lg bg-sunken p-0.5 text-[12px]">
            {offered.map((t) => (
              <button key={t} onClick={() => setTab(t)} title={t === "term" ? "它的 AI 终端" : t === "dev" ? "你自己直接连到机器人上操作，不经过 AI" : undefined}
                      className={`flex items-center gap-1.5 rounded-md px-2 py-1 ${tab === t ? "bg-panel font-medium text-ink shadow-sm" : "text-muted hover:text-ink"}`}>
                {t === "chat" ? "对话" : t === "term" ? "终端" : "直连"}
                {t === "term" && con && (
                  <span title={con.state === "ready" || con.state === "busy" ? (con.enabled ? "终端一直开着" : "终端开着（没事做时自动关）") : con.enabled ? "终端没开" : "终端按需打开：现在关着"}
                        className={`h-1.5 w-1.5 rounded-full ${con.state === "ready" || con.state === "busy" ? "bg-good" : con.state === "held" ? "bg-human" : "bg-line"}`} />
                )}
              </button>
            ))}
          </div>
        )}
        {(isLab || con?.capable || p.onRotate) && (
          <div className="relative">
            <button onClick={() => setMenu(!menu)} title="会话"
                    className="grid h-8 w-8 place-items-center rounded-lg text-[16px] leading-none text-muted hover:bg-sunken hover:text-ink">⋯</button>
            {menu && (
              <>
                <div className="fixed inset-0 z-30" onClick={() => setMenu(false)} />
                <div className="absolute right-0 top-9 z-40 w-60 rounded-xl bg-panel py-1.5 text-[12.5px] shadow-2xl ring-1 ring-line">
                  {con?.capable && (
                    <MenuItem onClick={() => { setMenu(false); api.console(p.sessionKey, !con.enabled).catch(() => {}); }}>
                      {con.enabled ? "终端改成按需打开" : "终端一直开着"}
                      <small>{con.enabled ? "没事做、也没人看时自动关掉，有消息或你打开终端时再开" : "定时任务、后台监控要它一直开着"}</small>
                    </MenuItem>
                  )}
                  {con?.capable && isLab && <div className="mx-3 my-1 border-t border-line" />}
                  {p.onRotate && <MenuItem onClick={() => { setMenu(false); p.onRotate?.(); }}>换一位新人<small>现在这位先写交接再离岗，记录保留</small></MenuItem>}
                  {p.onAdopt && <MenuItem onClick={() => { setMenu(false); p.onAdopt?.(); }}>接续已有会话…<small>接着你在终端里开过的会话</small></MenuItem>}
                  {past.length > 0 && <div className="mx-3 my-1 border-t border-line" />}
                  {past.length > 0 && <div className="px-3 pb-0.5 pt-1 text-[10.5px] text-muted">前任</div>}
                  {past.map((x, i) => (
                    <MenuItem key={x.id} onClick={() => { setMenu(false); p.onView(x.id); }}>
                      第 {past.length - i} 任<small>{clock(x.ended)} 离岗 · {x.id.slice(0, 8)}</small>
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
          <span>正在看第 {(p.session?.past_sessions ?? []).findIndex((x) => x.id === p.viewing) + 1} 任的记录（只读）</span>
          <button onClick={() => p.onView(null)} className="text-accent hover:underline">回到当前会话</button>
        </div>
      )}

      {tab === "term" && (
        <>
          {mine.length > 0 && (
            <div className="shrink-0 space-y-2 px-3 pt-3">
              {mine.map((a) => <ApprovalCard key={a.id} a={a} who={p.session?.label ?? "秘书"} compact onDecide={(ok) => p.onDecide(a.id, ok)} />)}
            </div>
          )}
          <TerminalView sessionKey={p.sessionKey} info={con} />
        </>
      )}
      {tab === "dev" && p.device}
      {tab === "chat" && <>
      <div ref={scroller} className="min-h-0 flex-1 space-y-5 overflow-y-auto px-4 py-4"
           onScroll={(e) => {
             const el = e.currentTarget;
             stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
           }}
           onLoadCapture={(e) => { if (stick.current) e.currentTarget.scrollTop = e.currentTarget.scrollHeight; }}>
        {p.messages.length === 0 && (
          <div className="mt-16 text-center text-[13px] text-muted">
            {isLab ? "这个岗位还没有对话。" : <>这里会显示你和秘书的全部对话，<br />包括从飞书、Telegram 发来的。</>}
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
          : <Message key={`${m.ts}-${i}`} m={m} onOpen={setLightbox} />)}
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

      <div className="relative shrink-0 border-t border-line p-3">
        {matches.length > 0 && (
          <div className="absolute inset-x-3 bottom-full z-30 mb-1.5 max-h-72 overflow-y-auto rounded-xl bg-panel py-1 shadow-2xl ring-1 ring-line">
            {matches.map((c, i) => (
              <button key={c.name} ref={i === pick ? (el) => el?.scrollIntoView({ block: "nearest" }) : undefined}
                      onMouseDown={(e) => { e.preventDefault(); runCommand(c.name); }} onMouseEnter={() => setPick(i)}
                      className={`flex w-full items-baseline gap-3 px-3 py-1.5 text-left ${i === pick ? "bg-sunken" : ""}`}>
                <span className="shrink-0 font-mono text-[12.5px] text-ink">{c.name}</span>
                <span className="min-w-0 truncate text-[11.5px] text-muted">{c.desc}</span>
                {c.kind === "terminal" && <span className="ml-auto shrink-0 text-[10px] text-muted">终端</span>}
              </button>
            ))}
          </div>
        )}
        <div className={`rounded-2xl bg-sunken px-3 pb-2 pt-2.5 ring-1 ring-line focus-within:ring-accent ${p.viewing ? "opacity-60" : ""}`}>
          {files.length > 0 && (
            <div className="mb-2 flex flex-wrap gap-1.5">
              {files.map((f) => (
                <div key={f.id} title={f.error ?? f.name}
                     className={`group/att relative flex h-14 items-center overflow-hidden rounded-xl bg-panel ring-1 ${f.error ? "ring-critical/50" : "ring-line"}`}>
                  {f.preview ? <img src={f.preview} className={`h-14 w-14 object-cover ${f.path ? "" : "opacity-50"}`} alt="" />
                    : <span className="flex items-center gap-1.5 px-2.5 text-[11.5px] text-ink2"><FileIcon className="h-3.5 w-3.5" /><span className="max-w-[120px] truncate">{f.name}</span></span>}
                  {!f.path && !f.error && <span className="absolute inset-0 grid place-items-center text-[10px] text-ink2">上传中…</span>}
                  <button onClick={() => setFiles((cur) => cur.filter((x) => x.id !== f.id))} title="移除"
                          className="absolute right-0.5 top-0.5 hidden rounded-full bg-ink/70 p-0.5 text-panel group-hover/att:block">
                    <XIcon className="h-3 w-3" />
                  </button>
                </div>
              ))}
            </div>
          )}
          <input ref={picker} type="file" multiple hidden onChange={(e) => { if (e.target.files) addFiles(e.target.files); e.target.value = ""; }} />
          <textarea ref={input} value={text} rows={1} placeholder={placeholder} disabled={!!p.viewing}
                    onPaste={(e) => {
                      const pasted = Array.from(e.clipboardData.files);
                      if (pasted.length) { e.preventDefault(); addFiles(pasted); }  // screenshots arrive as files
                    }}
                    onChange={(e) => { setText(e.target.value); setMenuOff(false); }}
                    onKeyDown={(e) => {
                      if (e.nativeEvent.isComposing) return;
                      if (matches.length) {
                        if (e.key === "ArrowDown" || e.key === "ArrowUp") {
                          e.preventDefault();
                          setPick((i) => (i + (e.key === "ArrowDown" ? 1 : matches.length - 1)) % matches.length);
                          return;
                        }
                        if (e.key === "Tab") { e.preventDefault(); setText(matches[pick].name + " "); return; }
                        if (e.key === "Escape") { e.preventDefault(); setMenuOff(true); return; }
                        if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); runCommand(matches[pick].name); return; }
                      }
                      if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); }
                    }}
                    className="block max-h-[180px] min-h-[24px] w-full resize-none bg-transparent text-[13.5px] leading-6 outline-none placeholder:text-muted" />
          <div className="mt-1.5 flex items-center gap-2">
            <button onClick={() => picker.current?.click()} disabled={!!p.viewing} title="添加图片或文件（也可以粘贴截图、拖进来）"
                    className="-ml-1 rounded-md p-1 text-muted hover:bg-panel hover:text-ink disabled:opacity-40">
              <PaperclipIcon className="h-4 w-4" />
            </button>
            {p.session && (
              <BrainPicker catalog={p.catalog} compact up
                           value={{ provider: p.session.provider, model: p.session.model, effort: p.session.effort }}
                           onChange={(b) => b.provider !== p.session!.provider ? p.onSwitch(b) : p.onPatch({ model: b.model, effort: b.effort })} />
            )}
            <div className="flex-1" />
            {working && !p.viewing ? (
              <button onClick={p.onCancel} title="叫停这一轮"
                      className="grid h-8 w-8 shrink-0 place-items-center rounded-full bg-ink text-panel hover:opacity-90">
                <StopIcon className="h-3.5 w-3.5" />
              </button>
            ) : (
              <button onClick={send} disabled={(!text.trim() && !files.some((f) => f.path)) || sending || uploading || !!p.viewing}
                    title={uploading ? "等附件上传完" : "发送 (Enter)"}
                      className="grid h-8 w-8 shrink-0 place-items-center rounded-full bg-accent text-white disabled:opacity-40">
                <ArrowUpIcon className="h-4 w-4" />
              </button>
            )}
          </div>
        </div>
      </div>
      </>}
    </section>
  );
});
