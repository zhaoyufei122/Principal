/** One conversation with one person: it takes the whole panel beside the rail, in place of the page.
 *
 *  On top the way back (their lab, or headquarters), who it is (the name opens the list of everyone else),
 *  对话 | 终端 | 直连 and the session menu. The conversation is a thread down the middle of the panel, in which a
 *  turn of the role is one block: what it said, with its steps folded into a line ("跑了 3 个命令 · 读了 2 个文件");
 *  while it works they roll by in a small box. Under the thread the box you write in, and one line saying what is
 *  going on right now. 终端 is the role's real CLI.
 *
 *  Everything shown comes from store.ts. A long history costs little: rows keep their identity from one event to
 *  the next (stable keys, items shared between builds), a closed fold has no content, and what is far up the
 *  thread is skipped by the browser until it scrolls into view (chat.css).
 */
import { forwardRef, memo, useCallback, useEffect, useImperativeHandle, useLayoutEffect, useMemo, useRef, useState,
         type AnimationEvent, type MutableRefObject, type ReactNode, type RefObject } from "react";
import { createPortal } from "react-dom";
import Markdown from "react-markdown";
import remarkBreaks from "remark-breaks";
import remarkGfm from "remark-gfm";
import { api, consoleUrl, errorText, fileUrl, upload } from "../api";
import { act, getState, labOfKey, moodOf, SECRETARY, shallow, threadOf, useStore, type State } from "../store";
import { useSecretaryState } from "../secretary";
import type { Catalog, Command, ConsoleInfo, Msg, Turn } from "../types";
import { clock, externalBy, modelName, span, tenure } from "../util";
import { Glyph, I, Pop, SecHead, StateTail, TabMark, Tile, Timer } from "./atoms";
import { NeedList } from "./HQ";
import { XTerm } from "./Terminal";
import { fitEffort, type Brain } from "./ui";
import "./chat.css";

type Tab = "chat" | "term" | "dev";
export type ChatHandle = { focus: () => void; show: (tab: Tab, key?: string) => void };
type Pending = { id: string; name: string; preview?: string; path?: string; error?: string };
type Step = Msg & { id?: string };  // a live step carries the id core gave it (core/live.py)

const NONE: Msg[] = [];
const NO_FILES: Pending[] = [];
const cls = (...names: (string | false | null | undefined)[]) => names.filter(Boolean).join(" ");
const two = (n: number) => String(n).padStart(2, "0");
const hm = (ts: number) => { const d = new Date(ts * 1000); return `${two(d.getHours())}:${two(d.getMinutes())}`; };
/** It happened just now: only such a row may animate in. History never does. */
const young = (ts: number) => Date.now() / 1000 - ts < 3;

/** A row that came just now enters once (`.in`): the mark goes when the entrance has played, so that nothing
 *  plays it again later (the browser restarts the animations of what it had skipped far up the thread). */
function useEntrance(first: () => boolean): [boolean, (e: AnimationEvent<HTMLElement>) => void] {
  const [fresh, setFresh] = useState(first);
  return [fresh, useCallback((e: AnimationEvent<HTMLElement>) => { if (e.target === e.currentTarget) setFresh(false); }, [])];
}

function dayLabel(ts: number): string {
  const d = new Date(ts * 1000), now = new Date();
  const midnight = (x: Date) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
  const days = Math.round((midnight(now) - midnight(d)) / 86400000);
  if (days === 0) return "今天";
  if (days === 1) return "昨天";
  const md = `${d.getMonth() + 1}月${d.getDate()}日 周${"日一二三四五六"[d.getDay()]}`;
  return d.getFullYear() === now.getFullYear() ? md : `${d.getFullYear()}年${md}`;
}

// ---------------------------------------------------------------- the thread as a list of items
/** One row of the conversation with the key it keeps for as long as it is on screen. */
type Row = { key: string; m: Msg; live: boolean };  // live: a step of the running turn, not yet a row of the history
type ToolsPart = { k: "tools"; key: string; steps: Row[]; live: boolean };  // live: shown open, it is still at it
type MsgPart = { k: "text" | "changes" | "sent"; key: string; m: Msg; live: boolean };
type Part = ToolsPart | MsgPart;
type SayItem = { t: "say"; key: string; parts: Part[]; from: number; to: number; live: boolean };
type MeItem = { t: "me"; key: string; m: Msg; mark: "" | "ij" | "wait" };
type RowItem = { t: "sys" | "stop" | "err" | "cmd" | "chg"; key: string; m: Msg };
type DayItem = { t: "day"; key: string; text: string };
type Item = SayItem | MeItem | RowItem | DayItem;

/** What core types into a running turn (core/sessions.py INTERJECT): your own messages, from the APP or the phone. */

/** The conversation in the order to show it, each row with its key.
 *  A history row is known by its time, its kind and its place among the rows of that moment (the blocks of one
 *  message share a time); a live step by its turn and the id core gave it. What came while the turn runs (an
 *  interjection, something sent to the phone, how it ended) goes where it happened among the turn's steps:
 *  threadOf puts all of that before them. */
function arrange(rows: Msg[], turn: Turn | undefined): Row[] {
  const keys = new Map<Msg, string>(), met = new Map<string, number>();
  for (const m of rows) {
    const base = `${m.ts}|${m.role}`, n = met.get(base) ?? 0;
    met.set(base, n + 1);
    keys.set(m, `${base}|${n}`);
  }
  const used = new Set<string>();
  let i = 0;
  const all: Row[] = [];
  for (const m of threadOf(rows, turn)) {
    if (!m) continue;  // steps arrive by index: a place not filled yet
    const known = keys.get(m);
    if (known) { all.push({ key: known, m, live: false }); continue; }
    let key = `L${turn?.turn_id ?? ""}|${(m as Step).id ?? i}`;
    if (used.has(key)) key += `#${i}`;
    used.add(key);
    i++;
    all.push({ key, m, live: true });
  }
  const first = all.findIndex((r) => r.live);
  if (first < 0 || !turn) return all;
  const late = all.slice(0, first).filter((r) => r.m.ts > turn.started);
  if (!late.length) return all;
  const out = all.slice(0, first).filter((r) => r.m.ts <= turn.started);
  let a = 0;
  for (const step of all.slice(first)) {
    while (a < late.length && late[a].m.ts < step.m.ts) out.push(late[a++]);
    out.push(step);
  }
  return out.concat(late.slice(a));
}

/** Rows -> what the thread draws: a line for each new day, your messages, notices, and one block per stretch of
 *  the role's own rows, in which runs of tool and thinking steps are one fold. */
function build(all: Row[], turn: Turn | undefined): Item[] {
  const items: Item[] = [];
  const running = !!turn && !turn.external && !turn.done;
  const since = turn && !turn.external ? turn.started : Infinity;  // what is later than this came while that turn ran
  let say: SayItem | null = null, dayEnd = -Infinity;
  const block = (r: Row): SayItem => {
    if (!say) {
      say = { t: "say", key: `S${r.key}`, parts: [], from: r.m.ts, to: r.m.ts, live: false };
      items.push(say);
    }
    say.to = Math.max(say.to, r.m.ts);
    if (r.live && running) say.live = true;
    return say;
  };
  for (const r of all) {
    const m = r.m;
    if (m.ts && !(m.ts < dayEnd)) {
      const d = new Date(m.ts * 1000);
      dayEnd = new Date(d.getFullYear(), d.getMonth(), d.getDate() + 1).getTime() / 1000;
      say = null;
      items.push({ t: "day", key: `D${dayEnd}`, text: dayLabel(m.ts) });
    }
    switch (m.role) {
      case "tool": case "thinking": {
        const b = block(r), last = b.parts[b.parts.length - 1];
        if (last?.k === "tools") last.steps.push(r);
        else b.parts.push({ k: "tools", key: `T${r.key}`, steps: [r], live: false });
        break;
      }
      case "changes":
        // under what the turn said; after a stop or an error there is nothing to put it under
        if (say) (say as SayItem).parts.push({ k: "changes", key: r.key, m, live: r.live });
        else items.push({ t: "chg", key: r.key, m });
        break;
      case "sent":
        block(r).parts.push({ k: "sent", key: r.key, m, live: r.live });
        break;
      case "user": {
        say = null;
        // An interjection went into the running turn: the row says so (`mid`, from core as it types it in and from
        // the session file afterwards). What waits for the turn to end says so too (`queued`): being later than
        // the turn's start is not enough, the CLI dates the very message a turn answers a moment after it began.
        const mark = m.mid ? "ij" : m.queued && m.ts > since && running ? "wait" : "";
        items.push({ t: "me", key: r.key, m, mark });
        break;
      }
      case "system": say = null; items.push({ t: "sys", key: r.key, m }); break;
      case "cancelled": say = null; items.push({ t: "stop", key: r.key, m }); break;
      case "error": say = null; items.push({ t: "err", key: r.key, m }); break;
      case "command": say = null; items.push({ t: "cmd", key: r.key, m }); break;
      default:
        block(r).parts.push({ k: "text", key: r.key, m, live: r.live });
    }
  }
  if (running) {
    // open while it works: a fold with a step still running, and the one it is adding to right now
    for (const it of items) {
      if (it.t !== "say" || !it.live) continue;
      for (const p of it.parts) if (p.k === "tools" && p.steps.some((s) => s.live && s.m.pending)) p.live = true;
    }
    const end = items[items.length - 1];
    if (end?.t === "say" && end.live) {
      const p = end.parts[end.parts.length - 1];
      if (p?.k === "tools") p.live = true;
    }
  }
  return items;
}

/** The same row, though core may have sent it again as another object. */
function sameMsg(a: Msg, b: Msg): boolean {
  return a === b || (a.ts === b.ts && a.role === b.role && a.text === b.text && a.pending === b.pending && a.via === b.via
    && a.label === b.label && a.command === b.command && a.count === b.count && a.before === b.before && a.after === b.after
    && a.detail?.input === b.detail?.input && a.detail?.output === b.detail?.output && a.detail?.ok === b.detail?.ok
    && (a.files?.length ?? 0) === (b.files?.length ?? 0) && (a.concurrent?.length ?? 0) === (b.concurrent?.length ?? 0));
}

function keepPart(old: Part | undefined, p: Part): Part {
  if (!old || old.k !== p.k) return p;
  if (p.k !== "tools") return sameMsg((old as MsgPart).m, p.m) ? old : p;
  const was = old as ToolsPart;
  let same = was.steps.length === p.steps.length && was.live === p.live;
  const steps = p.steps.map((s, i) => {
    const w = was.steps[i];
    if (w && w.key === s.key && sameMsg(w.m, s.m)) return w;
    same = false;
    return s;
  });
  return same ? was : { ...p, steps };
}

/** The new list, with every item, part and step that did not change taken from the list before: what React
 *  compares is then the very same object, and nothing that did not change is drawn again. */
function keep(old: Map<string, Item>, next: Item[]): Item[] {
  return next.map((it) => {
    const o = old.get(it.key);
    if (!o || o.t !== it.t) return it;
    if (it.t === "day") return (o as DayItem).text === it.text ? o : it;
    if (it.t === "me") return (o as MeItem).mark === it.mark && sameMsg((o as MeItem).m, it.m) ? o : it;
    if (it.t !== "say") return sameMsg((o as RowItem).m, it.m) ? o : it;
    const was = o as SayItem, byKey = new Map(was.parts.map((p) => [p.key, p]));
    let same = was.parts.length === it.parts.length && was.from === it.from && was.to === it.to && was.live === it.live;
    const parts = it.parts.map((p, i) => {
      const kept = keepPart(byKey.get(p.key), p);
      if (kept !== was.parts[i]) same = false;
      return kept;
    });
    return same ? was : { ...it, parts };
  });
}

// ---------------------------------------------------------------- pieces of a message
function CopyButton({ text }: { text: string }) {
  const [done, setDone] = useState(false);
  return (
    <button className={cls("ib copy", done && "ok")} data-tip="复制" aria-label="复制"
            onClick={() => { navigator.clipboard.writeText(text).then(() => { setDone(true); setTimeout(() => setDone(false), 1200); }).catch(() => {}); }}>
      {done ? <I.check /> : <I.copy />}
    </button>
  );
}

const GFM = [remarkGfm], GFM_BREAKS = [remarkGfm, remarkBreaks];
/** Code blocks get a copy button, like the desktop chat apps. */
const MD_COMPONENTS = {
  pre: ({ children }: { children?: ReactNode }) => {
    const code = (children as any)?.props?.children;
    return (
      <div className="codewrap">
        <pre>{children}</pre>
        {typeof code === "string" && <CopyButton text={code.replace(/\n$/, "")} />}
      </div>
    );
  },
};
/** Markdown. `plain`: a command's output, where a line break is not a paragraph's. */
const Words = memo(function Words({ text, plain }: { text: string; plain?: boolean }) {
  return <Markdown remarkPlugins={plain ? GFM : GFM_BREAKS} components={MD_COMPONENTS}>{text}</Markdown>;
});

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
    <div className={cls("atts", start && "start")}>
      {files.map((f) => IMAGE.test(f) ? (
        <button key={f} className="att-img" onClick={() => onOpen(fileUrl(f))}><img src={fileUrl(f)} alt={baseName(f)} loading="lazy" /></button>
      ) : (
        <span key={f} className="att-file" data-tip={f}><I.file />{baseName(f)}</span>
      ))}
    </div>
  );
}

function Lightbox({ src, onClose }: { src: string; onClose: () => void }) {
  useEffect(() => {
    const k = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [onClose]);
  return <div className="c-lightbox" onClick={onClose}><img src={src} alt="" /></div>;
}

/** A step, read from how core words it (core/history.py: "运行：pytest -q", "读取：eval.py", "使用 Monitor"): what
 *  kind it is (its icon), the verb, what it acted on (the first line of it) and how many more lines that has. */
type Kind = "run" | "read" | "edit" | "find" | "web" | "sub" | "tool";
const KINDS: [string, Kind][] = [["运行", "run"], ["读取", "read"], ["修改", "edit"], ["搜索", "find"], ["搜索网页", "web"], ["打开网页", "web"], ["派子任务", "sub"]];
const KIND_ICON: Record<Kind, (p: { className?: string }) => JSX.Element> = {
  run: I.prompt, read: I.eye, edit: I.pen, find: I.search, web: I.globe, sub: I.branch, tool: I.tool,
};
function stepOf(text: string): { kind: Kind; verb: string; what: string; more: number } {
  if (text.startsWith("使用 ")) return { kind: "tool", verb: "使用", what: text.slice(3), more: 0 };
  if (text === "运行脚本") return { kind: "run", verb: text, what: "", more: 0 };
  const cut = text.indexOf("：");
  const known = cut > 0 ? KINDS.find(([verb]) => verb === text.slice(0, cut)) : undefined;
  if (!known) return { kind: "tool", verb: "", what: text.split("\n")[0], more: 0 };
  const lines = text.slice(cut + 1).split("\n").filter((l) => l.trim());
  return { kind: known[1], verb: known[0], what: (lines[0] ?? "").trim(), more: Math.max(0, lines.length - 1) };
}
/** Written in Chinese (a command's description, a subtask's title): set as text, not as code. */
const prose = (s: string) => /[㐀-鿿]/.test(s.slice(0, 16));

type EditLine = [" " | "+" | "-", string];
/** An edit's input as lines taken out and lines put in, where it can be read that way: Claude Code's "--- 原文 /
 *  +++ 改为" (core/history.py), the + and − lines of a patch (Codex writes one inside a script, its line breaks
 *  spelled \n), or a whole file written (the path, then its lines). */
function editLines(text: string): EditLine[] | null {
  const a = text.indexOf("\n--- 原文\n"), b = text.indexOf("\n+++ 改为\n");
  if (a >= 0 && b > a) {
    return [[" ", text.slice(0, a)], ...text.slice(a + 8, b).split("\n").map((l): EditLine => ["-", l]),
            ...text.slice(b + 8).split("\n").map((l): EditLine => ["+", l])];
  }
  if (text.includes("*** Begin Patch") || /^@@/m.test(text)) {
    const t = text.split("\n").length < 4 ? text.replace(/\\n/g, "\n") : text;
    return t.split("\n").map((l): EditLine => (/^\+(?!\+\+)/.test(l) ? ["+", l.slice(1)] : /^-(?!--)/.test(l) ? ["-", l.slice(1)] : [" ", l]));
  }
  if (text.startsWith("{") || !text.includes("\n")) return null;
  const [path, ...body] = text.split("\n");
  return [[" ", path], ...body.map((l): EditLine => ["+", l])];
}

const EditInput = memo(function EditInput({ text }: { text: string }) {
  const rows = useMemo(() => editLines(text), [text]);
  if (!rows) return <pre>{text}</pre>;
  return (
    <pre className="diff">
      {rows.map(([mark, line], i) => <span key={i} className={mark === "+" ? "add" : mark === "-" ? "del" : undefined}>{mark === " " ? "" : `${mark} `}{line}</span>)}
    </pre>
  );
});

/** One tool call: what it did, the first line of what came back, and all of both on a click. */
const ToolLine = memo(function ToolLine({ row, running }: { row: Row; running: boolean }) {
  const m = row.m;
  const [open, setOpen] = useState(false);
  const [fresh, entered] = useEntrance(() => row.live && young(m.ts));
  const [late, setLate] = useState(!!m.pending);  // seen running first: its result fades in when it comes
  const run = running && !!m.pending, bad = m.detail?.ok === false, out = m.detail?.output;
  const step = useMemo(() => stepOf(m.text), [m.text]);
  const Icon = KIND_ICON[step.kind];
  const lines = useMemo(() => (out === undefined ? null : out.split("\n").filter((l) => l.trim())), [out]);
  // an edit says how much it changed; what the tool answered ("the file has been updated") says nothing more
  const delta = useMemo(() => {
    if (step.kind !== "edit" || !m.detail?.input || /\n…（还有 \d+ 字）$/.test(m.detail.input)) return null;  // cut short by core: no true count
    const rows = editLines(m.detail.input) ?? [], add = rows.filter((r) => r[0] === "+").length, del = rows.filter((r) => r[0] === "-").length;
    return add || del ? { add, del } : null;
  }, [step.kind, m.detail?.input]);
  const quiet = step.kind === "edit" && !bad;
  return (
    <>
      <div className={cls("tl", run && "run", bad && "bad", fresh && "in")} role="button" aria-expanded={open} onAnimationEnd={entered}
           data-tip={m.text.length > 90 ? m.text.slice(0, 600) : undefined} onClick={() => setOpen(!open)}>
        <span className="b"><Icon /></span>
        <span className="c">
          {step.verb && <b>{step.verb}</b>}
          {step.what && <span className={cls("a", prose(step.what) && "p", run && "shim")}>{step.what}</span>}
        </span>
        {step.more > 0 && <span className="ml num">+{step.more} 行</span>}
        {delta && !bad && <span className="ml pm"><b>+{delta.add}</b> −{delta.del}</span>}
        {bad && <span className="ml">没成功</span>}
      </div>
      {!open && !m.pending && lines && !quiet && (
        <div className={cls("to", bad && "bad", late && "in")} onAnimationEnd={() => setLate(false)}>
          <span className="elbow">⎿</span>
          <span className="o1">{lines.length ? lines[0].trim().slice(0, 200) : "（没有输出）"}</span>
          {lines.length > 1 && <span className="more num">+{lines.length - 1} 行</span>}
        </div>
      )}
      {open && (
        <div className="tdetail">
          {m.detail?.input && (step.kind === "edit" ? <EditInput text={m.detail.input} /> : <pre>{m.detail.input}</pre>)}
          {m.pending ? run && <div className="muted">运行中…</div> : <pre className={cls("out", bad && "bad")}>{out || "（没有输出）"}</pre>}
        </div>
      )}
    </>
  );
});

/** What it thought, where the model lets that be read (ToolGroup leaves out the thinking that has no text: most
 *  models keep theirs to themselves, and a line saying so for each would bury the steps). Two lines of it, all of
 *  it on a click; while it is being written, its last lines, moving up as more comes. */
const ThinkLine = memo(function ThinkLine({ row, writing }: { row: Row; writing: boolean }) {
  const [open, setOpen] = useState(false);
  const [fresh, entered] = useEntrance(() => row.live && young(row.m.ts));
  return (
    <div className={cls("tk", open && "x", writing && !open && "run", fresh && "in")} role="button" aria-expanded={open}
         onAnimationEnd={entered} onClick={() => setOpen(!open)}>
      <span className="b">✻</span>
      <div className="tk-t"><span>{row.m.text.trim()}</span></div>
    </div>
  );
});

/** Shown in a fold: a tool call, or thinking that can be read. */
const visible = (r: Row) => r.m.role === "tool" || !!r.m.text.trim();

/** "跑了 3 个命令 · 读了 2 个文件 · 改了 1 个文件", from how core words its steps (core/history.py). */
function summary(steps: Row[]): string {
  let cmd = 0, find = 0, web = 0, sub = 0, other = 0, think = 0, bad = 0;
  const read = new Set<string>(), edit = new Set<string>();
  for (const { m } of steps) {
    if (m.role !== "tool") { if (m.text.trim()) think++; continue; }
    if (m.detail?.ok === false) bad++;
    const t = m.text;
    if (t.startsWith("运行：")) cmd++;
    else if (t.startsWith("读取：")) read.add(t);
    else if (t.startsWith("修改：")) edit.add(t);
    else if (t.startsWith("搜索：")) find++;
    else if (t.startsWith("搜索网页：") || t.startsWith("打开网页：")) web++;
    else if (t.startsWith("派子任务：")) sub++;
    else other++;
  }
  const did = [cmd && `跑了 ${cmd} 个命令`, read.size && `读了 ${read.size} 个文件`, edit.size && `改了 ${edit.size} 个文件`, find && `搜了 ${find} 次`,
               web && `查了 ${web} 次网页`, sub && `派了 ${sub} 个子任务`, other && `用了 ${other} 次工具`].filter(Boolean);
  if (!did.length) return think > 1 ? `想了 ${think} 段` : "想了一下";
  const n = steps.reduce((sum, { m }) => sum + (m.role === "tool" ? 1 : 0), 0);
  // a long turn uses every kind of tool: the line names the first three and says how many steps there were
  return (did.length > 3 ? `${did.slice(0, 3).join(" · ")} 等 ${n} 步` : did.join(" · ")) + (bad ? ` · ${bad} 个没成功` : "");
}

const RECENT = 30;  // while it works its latest steps roll by in a small box; the ones before are a click away

/** A run of tool and thinking steps: one line when it is over. While the role is at it, a box of a few lines in
 *  which the steps roll by as they come, the newest at the bottom (scroll it, or open the line, to see them
 *  all), so a long piece of work does not push the conversation away. A closed one has no content at all, so a
 *  history full of tool calls costs nothing. */
const ToolGroup = memo(function ToolGroup({ part }: { part: ToolsPart }) {
  const [open, setOpen] = useState(false);
  const [all, setAll] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const follow = useRef(true);  // you scrolled up inside the box: it stops rolling until you are back at its end
  const steps = useMemo(() => part.steps.filter(visible), [part.steps]);
  const sum = useMemo(() => summary(part.steps), [part.steps]);
  const rolling = part.live && !open;
  const hidden = rolling && !all ? Math.max(0, steps.length - RECENT) : 0;
  const last = part.steps[part.steps.length - 1];
  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    if (rolling && follow.current) el.scrollTop = el.scrollHeight;
    if (!rolling) el.classList.remove("over");
  });
  if (!steps.length) return null;  // only thinking that is not shown
  return (
    <div className={cls("tg", open && "x", part.live && "live")}>
      <button className="tg-h" aria-expanded={open} onClick={() => setOpen(!open)}><span className="tw">▶</span><span className="sum">{sum}</span></button>
      <div className="tg-b" ref={box}
           onScroll={rolling ? (e) => {
             const el = e.currentTarget;
             follow.current = el.scrollHeight - el.scrollTop - el.clientHeight < 24;
             el.classList.toggle("over", el.scrollTop > 2);  // something has rolled out at the top: it fades there
           } : undefined}>
        {hidden > 0 && <button className="tg-more" onClick={() => setAll(true)}>前面还有 {hidden} 步</button>}
        {(open || part.live) && steps.slice(hidden).map((r) => r.m.role === "tool"
          ? <ToolLine key={r.key} row={r} running={part.live} />
          : <ThinkLine key={r.key} row={r} writing={part.live && r === last && r.live} />)}
      </div>
    </div>
  );
});

const CHANGE: Record<string, string> = { A: "新增", M: "修改", D: "删除" };

/** What a turn changed in the lab's files: measured by Principal before and after the turn, and undoable, all of
 *  it or one file. */
const Changes = memo(function Changes({ m }: { m: Msg }) {
  const [open, setOpen] = useState(false);
  const [done, setDone] = useState<string | null>(null);
  const [each, setEach] = useState<Record<string, "undone" | "kept">>({});
  const [fail, setFail] = useState("");
  const files = m.files ?? [], count = m.count ?? files.length;
  const add = files.reduce((n, f) => n + (f.add ?? 0), 0), del = files.reduce((n, f) => n + (f.del ?? 0), 0);
  const can = !!(m.lab && m.before && m.after);
  const names = files.map((f) => f.path.split("/").pop()).join(", ") + (count > files.length ? ` 等 ${count} 个` : "");
  const undo = async (path?: string) => {
    if (!m.lab || !m.before || !m.after) return;
    const what = path ? `把 ${path} 恢复到这一轮开始前的样子？` : `把这 ${count} 个文件恢复到这一轮开始前的样子？`;
    if (!confirm(`${what}\n这一轮之后又被改过的文件不会动。撤销前会先记录一次，撤销本身也能找回。`)) return;
    setFail("");
    try {
      const r = await api.undo(m.lab, m.before, m.after, path ? [path] : undefined);
      if (path) return setEach((cur) => ({ ...cur, [path]: r.undone.includes(path) ? "undone" : "kept" }));
      setDone(`已撤销 ${r.undone.length} 个文件${r.kept.length ? `；${r.kept.length} 个之后又被改过，没动` : ""}`);
      setEach((cur) => ({ ...cur, ...Object.fromEntries(r.undone.map((f) => [f, "undone" as const])), ...Object.fromEntries(r.kept.map((f) => [f, "kept" as const])) }));
    } catch (e) { setFail(errorText(e)); }
  };
  return (
    <>
      <div className="ckpt">
        <I.undo />
        {done ? <span className="done" data-tip={done}>{done}</span> : can ? <button onClick={() => undo()}>撤销这些改动</button> : <span className="done">改动了 {count} 个文件</span>}
        <span className="files" role="button" tabIndex={0} aria-expanded={open} data-tip={`改动了 ${count} 个文件${open ? "" : " · 点开看是哪些"}`}
              onClick={() => setOpen(!open)} onKeyDown={(e) => { if (e.key === "Enter") setOpen(!open); }}>
          {names || `${count} 个文件`}
        </span>
        {(add > 0 || del > 0) && <span className="pm"><b>+{add}</b> −{del}</span>}
      </div>
      {open && (
        <div className="ckfiles">
          {files.map((f) => (
            <div key={f.path} className={cls("cf", each[f.path] === "undone" && "gone")}>
              <span className="st">{CHANGE[f.status] ?? f.status}</span>
              <span className="pa" data-tip={f.path}>{f.path}</span>
              {f.add !== null && <span className="pm"><b>+{f.add}</b> −{f.del}</span>}
              {each[f.path] ? <em>{each[f.path] === "undone" ? "已撤销" : "之后又被改过，没动"}</em>
                : can && !done && <button data-tip="只撤销这一个文件" onClick={() => undo(f.path)}>撤销</button>}
            </div>
          ))}
          {count > files.length && <div>…一共 {count} 个</div>}
          {!!m.concurrent?.length && <div>这段时间 {m.concurrent.join("、")} 也在干活，可能包含它们的改动。</div>}
          <div>Principal 对比这一轮前后的文件得出</div>
        </div>
      )}
      {fail && <div className="ckfiles"><div style={{ color: "rgb(var(--red))" }}>{fail}</div></div>}
    </>
  );
});

/** What it said. Said just now, it comes in from its first line to its last, the longer the slower, as if being
 *  written: most CLIs hand over a whole message at once. */
const TextPart = memo(function TextPart({ m, live }: { m: Msg; live: boolean }) {
  const [fresh, entered] = useEntrance(() => live && young(m.ts));
  const pace = useRef(`${Math.min(1.8, 0.3 + m.text.length / 500).toFixed(2)}s`);  // as long as it was when it came
  return (
    <div className={cls("ptext md", fresh && "in")} style={fresh ? { ["--rvd" as string]: pace.current } : undefined} onAnimationEnd={entered}>
      <Words text={m.text} /><CopyButton text={m.text} />
    </div>
  );
});

/** What it sent to your phone with `lab send`: shown here as well. */
const SentPart = memo(function SentPart({ m, onOpen }: { m: Msg; onOpen: (src: string) => void }) {
  const { body, files } = useMemo(() => splitAttachments(m.text), [m.text]);
  return (
    <div className="sentp">
      <div className="src"><I.phone />已发到{m.label ?? "手机"} · <span className="num">{hm(m.ts)}</span></div>
      {body && <div className="sentbox md"><Words text={body} /></div>}
      <Attachments files={files} onOpen={onOpen} start />
    </div>
  );
});

/** Your message rises once when it goes up, not again when the history's copy of it takes the place of the first
 *  (two rows, moments apart). */
const sighted = new Map<string, number>();
function firstSight(id: string): boolean {
  const now = Date.now();
  for (const [key, t] of sighted) if (now - t > 20_000) sighted.delete(key);
  if (!sighted.has(id)) sighted.set(id, now);
  return now - sighted.get(id)! < 80;
}

/** Who a message to this role is from, when that is worth a line: the phone, a terminal, another role. Your own
 *  from the APP says nothing. */
function sourceOf(m: Msg): string {
  if (m.via === "lab") return m.label ?? "其他成员";
  if (m.via === "telegram" || m.via === "feishu" || m.via === "terminal") return m.label ?? VIA[m.via];
  if (m.label && !m.label.startsWith("用户直接指示")) return m.label;  // "系统 · 交接"
  return m.via && !VIA[m.via] ? m.via : "";
}

function Mine({ item, onOpen }: { item: MeItem; onOpen: (src: string) => void }) {
  const { m, mark } = item;
  const [fresh, entered] = useEntrance(() => young(m.ts) && firstSight(`${m.via ?? ""}|${m.text.slice(0, 200)}`));
  const { body, files } = useMemo(() => splitAttachments(m.text), [m.text]);
  const from = sourceOf(m);
  const Icon = m.via === "telegram" || m.via === "feishu" ? I.phone : m.via === "terminal" ? I.term : null;
  return (
    <div className={cls("msg me", mark === "ij" && "ij", m.via === "lab" && "peer", fresh && "in")} onAnimationEnd={entered}>
      {(mark || from) && (
        <div className="src">
          {mark === "ij" && <span className="ij">插话</span>}
          {mark === "wait" && <span className="q">排队中，这一轮结束后处理</span>}
          {mark && from ? "·" : null}
          {from && <>{Icon && <Icon />}<span>{from}</span>·<span className="num">{hm(m.ts)}</span></>}
        </div>
      )}
      {/* accent only for an interjection; another role's message is an outline */}
      {body && <div className="bubble" data-tip={from ? undefined : clock(m.ts)}>{body}</div>}
      <Attachments files={files} onOpen={onOpen} />
    </div>
  );
}

function Say({ item, name, provider, sec, onOpen }: { item: SayItem; name: string; provider: string; sec: boolean; onOpen: (src: string) => void }) {
  const [fresh, entered] = useEntrance(() => item.live && young(item.from));
  return (
    <div className={cls("msg", fresh && "in")} onAnimationEnd={entered}>
      <div className="who">
        {sec ? <SecHead /> : <Tile provider={provider} lg />}
        <b>{name}</b>
        <span className="meta num">{hm(item.from)}{!item.live && item.to - item.from >= 60 ? ` – ${hm(item.to)}` : ""}</span>
      </div>
      <div className="body">
        {item.parts.map((p) => p.k === "tools" ? <ToolGroup key={p.key} part={p} />
          : p.k === "text" ? <TextPart key={p.key} m={p.m} live={p.live} />
          : p.k === "changes" ? <Changes key={p.key} m={p.m} />
          : <SentPart key={p.key} m={p.m} onOpen={onOpen} />)}
      </div>
    </div>
  );
}

const ItemView = memo(function ItemView({ item, name, provider, sec, onOpen }: {
  item: Item; name: string; provider: string; sec: boolean; onOpen: (src: string) => void;
}) {
  switch (item.t) {
    case "day": return <div className="daysep">{item.text}</div>;
    case "sys": return <div className="sysrow">{item.m.text}</div>;
    case "stop": return <div className="stopped">⎿ 已叫停 · <span className="num">{hm(item.m.ts)}</span> · 想改什么直接说</div>;
    case "chg": return <div className="lone"><Changes m={item.m} /></div>;
    case "err": return <div className="errbox"><b>这一轮出错了</b><pre>{item.m.text}</pre></div>;
    case "cmd": // a slash command you ran: its output, never seen by the model
      return (
        <div className="cmdrow">
          <div className="cl"><i>›</i><b>{item.m.command}</b><span className="num">· {hm(item.m.ts)}</span></div>
          {item.m.text && <div className="cbox md"><Words text={item.m.text} plain /></div>}
        </div>
      );
    case "me": return <Mine item={item} onOpen={onOpen} />;
    case "say": return <Say item={item} name={name} provider={provider} sec={sec} onOpen={onOpen} />;
  }
});

// ---------------------------------------------------------------- the thread
const selRows = (s: State) => (s.viewing ? s.oldRows : s.rows[s.target]);
const selTurn = (s: State) => (s.viewing ? undefined : s.turns[s.target]);
const selMore = (s: State) => (s.viewing ? s.oldMore : !!s.more[s.target]);
const selWho = (s: State) => {
  const x = s.sessions[s.target], lab = labOfKey(s.target);
  const title = lab ? s.labs.find((l) => l.id === lab)?.roles.find((r) => r.key === s.target)?.title : undefined;
  return { provider: x?.provider ?? "", name: s.target === SECRETARY ? "秘书" : title ?? x?.label ?? s.target };
};

type Scroll = { toBottom: () => void };

/** The conversation. It opens at its latest message and stays there while you are there; reading further up
 *  stops the following, coming back down resumes it. */
const Thread = memo(function Thread({ onOpen, ctl }: { onOpen: (src: string) => void; ctl: MutableRefObject<Scroll> }) {
  const k = useStore((s) => s.target);
  const viewing = useStore((s) => s.viewing);
  const rows = useStore(selRows);
  const turn = useStore(selTurn);
  const more = useStore(selMore);
  const who = useStore(selWho, shallow);
  const last = useRef(new Map<string, Item>());
  const items = useMemo(() => {
    const next = keep(last.current, build(arrange(rows ?? NONE, turn), turn));
    last.current = new Map(next.map((it) => [it.key, it]));
    return next;
  }, [rows, turn]);

  const scroller = useRef<HTMLDivElement>(null), inner = useRef<HTMLDivElement>(null);
  const stick = useRef(true);
  const seen = useRef({ first: "", height: 0, top: 0 });  // the thread as it last was, to tell when rows came in above
  const [away, setAway] = useState(false);
  const [loading, setLoading] = useState(false);
  /** Follow the end of the thread, or stop. While following, the browser must not move the thread on its own
   *  (it keeps a row in place when what is around it changes size, and that looks like you scrolling away);
   *  while you read further up, that is exactly what keeps your place. */
  const follow = useCallback((on: boolean, jump = on) => {
    stick.current = on;
    const el = scroller.current;
    if (!el) return;
    el.style.overflowAnchor = on ? "none" : "";
    if (jump) el.scrollTop = el.scrollHeight;
  }, []);
  const toBottom = useCallback(() => { follow(true); setAway(false); }, [follow]);
  useEffect(() => {
    ctl.current.toBottom = toBottom;
    return () => { ctl.current.toBottom = () => {}; };
  }, [ctl, toBottom]);

  const first = items.find((it) => it.t !== "day")?.key ?? "";
  const end = items[items.length - 1];
  const said = end?.t === "err" ? end.m.text : undefined;  // a failure the thread ends with: its card does not repeat it
  useLayoutEffect(() => {
    const el = scroller.current;
    if (!el) return;
    const was = seen.current;
    if (stick.current) follow(true);
    else if (was.first && first !== was.first) el.scrollTop = was.top + (el.scrollHeight - was.height);  // older rows above: what you were reading stays put
    seen.current = { first, height: el.scrollHeight, top: el.scrollTop };
  }, [items, first, follow]);
  // whatever changes the height without a new row (a picture arriving, a fold, a card at the end, the column's
  // width, the box below growing): still at the end while following
  useEffect(() => {
    const el = scroller.current, box = inner.current;
    if (!el || !box) return;
    const ro = new ResizeObserver(() => {
      if (stick.current) el.scrollTop = el.scrollHeight;
      seen.current.height = el.scrollHeight;
      seen.current.top = el.scrollTop;
    });
    ro.observe(box);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  const older = async () => {
    follow(false);
    setLoading(true);
    try { await act.loadOlder(); } finally { setLoading(false); }
  };

  return (
    <>
      <div className="thread" ref={scroller}
           onScroll={(e) => {
             const el = e.currentTarget, far = el.scrollHeight - el.scrollTop - el.clientHeight >= 80;
             // only going up, away from the end, stops the following; more below does not (it is caught up with)
             if (!far) { if (!stick.current) follow(true, false); }
             else if (stick.current && el.scrollTop < seen.current.top - 1) follow(false);
             seen.current.height = el.scrollHeight;
             seen.current.top = el.scrollTop;
             setAway(far && !stick.current);
           }}>
        <div className="thread-in" ref={inner}>
          {more && <button className="earlier" disabled={loading} onClick={older}>{loading ? "正在加载…" : "加载更早"}</button>}
          {rows === undefined && <div className="thread-empty late">正在读取对话…</div>}
          {rows !== undefined && !items.length && (
            <div className="thread-empty">
              {viewing ? "这一任没有留下对话记录。" : k.startsWith("lab:") ? "这个岗位还没有对话。" : <>这里会显示你和秘书的全部对话，<br />包括从飞书、Telegram 发来的。</>}
            </div>
          )}
          {items.map((it) => <ItemView key={it.key} item={it} name={who.name} provider={who.provider} sec={k === SECRETARY} onOpen={onOpen} />)}
          {!viewing && <NeedList only={k} said={said} />}
        </div>
      </div>
      {away && <div className="tolatest-w"><button className="tolatest" onClick={toBottom}><I.chev />回到最新</button></div>}
    </>
  );
});

// ---------------------------------------------------------------- the box you write in
/** One line about right now: what it is doing and for how long, that it waits for you, or which keys do what. */
function Status({ k, focus, canInject, note, error, termTab }: {
  k: string; focus: boolean; canInject: boolean; note: "" | "ij" | "queued"; error: string; termTab: boolean;
}) {
  const st = useStore((s) => {
    const x = s.sessions[k], t = s.turns[k];
    return { state: x?.state ?? "idle", by: x?.by ?? null, since: t?.started ?? x?.turn_started ?? null, doing: t?.activity ?? null,
             mood: moodOf(s, k, x?.state), approval: s.approvals.some((a) => a.info.session_key === k),
             asked: s.attention.find((a) => a.key === k)?.kind ?? "" };
  }, shallow);
  const viewing = useStore((s) => !!s.viewing);
  const lab = k.startsWith("lab:");
  let body: ReactNode = null;
  if (viewing) body = null;
  else if (error) body = <span className="bad">{error}</span>;
  else if (st.mood === "wait") {
    body = <>
      <i className="dot wait" /><span>{st.approval ? "等你批准一条命令" : st.asked === "failed" ? "出错了，等你处理" : "等你答复"}</span>
      {st.state === "working" && <Timer since={st.since} className="meta" />}
    </>;
  } else if (st.state === "working") {
    body = note === "ij" ? <><Glyph /><span className="ijl">收到插话，下一步回答你</span><Timer since={st.since} className="meta" /></> : <>
      <Glyph /><span className="shim">{st.doing ?? "思考中…"}</span><Timer since={st.since} className="meta" />
      {note === "queued" ? <span className="keys">已排队，这一轮结束后处理</span>
        : focus ? <span className="keys">{canInject ? "可以直接插话" : "现在发的会排到这一轮之后"}</span> : null}
    </>;
  } else if (st.state === "external") {
    // a turn Principal did not send: you in its terminal, a scheduled task, another role calling its CLI
    const by = externalBy(st.by, (key) => getState().sessions[key]?.label ?? key);
    body = <><Glyph /><span className={st.doing ? "shim" : undefined}>{st.doing ?? by.text}</span><span className="meta">{st.doing ? `${by.text} · ` : ""}历史实时同步</span></>;
  } else if (focus) {
    body = <>
      {lab && <span>直接指示 · 最高优先级{k.endsWith(":pi") ? "" : " · PI 会收到通知"}</span>}
      <span className="keys" style={lab ? undefined : { marginLeft: 0 }}>Enter 发送 · / 命令{termTab ? " · Ctrl+` 终端" : ""}{lab ? "" : " · 拖文件进来当附件"}</span>
    </>;
  }
  return <div className="status">{body}</div>;
}

/** Model and effort change in place; another vendor needs a new session, which the window asks about. */
function BrainMenu({ k, catalog, value, onSwitch }: { k: string; catalog: Catalog; value: Brain; onSwitch: (b: Brain) => void }) {
  const effortsOf = (pid: string, mid: string) => {
    const p = catalog[pid], m = p?.models.find((x) => x.id === mid);
    return m?.efforts?.length ? m.efforts : p?.efforts ?? [];
  };
  const models = (catalog[value.provider]?.models ?? []).map((m) => ({ id: m.id, name: m.name }));
  if (!models.some((m) => m.id === value.model)) models.push({ id: value.model, name: value.model });
  const listed = effortsOf(value.provider, value.model);
  const efforts = (listed.includes(value.effort) ? listed : [...listed, value.effort]).filter(Boolean);
  const others = Object.entries(catalog).filter(([id]) => id !== value.provider);
  return (
    <>
      <div className="lbl">模型</div>
      {models.map((m) => (
        <button key={m.id} className={cls("mrow", m.id === value.model && "on")}
                onClick={() => { if (m.id !== value.model) act.patch(k, { model: m.id, effort: fitEffort(value.effort, effortsOf(value.provider, m.id)) }); }}>
          <span>{m.name}</span>{m.id === value.model && <span className="sub2"><I.check /></span>}
        </button>
      ))}
      {efforts.length > 0 && <>
        <div className="lbl">思考强度</div>
        <div className="effs">
          {efforts.map((e) => (
            <button key={e} className={e === value.effort ? "on" : ""} onClick={() => { if (e !== value.effort) act.patch(k, { model: value.model, effort: e }); }}>{e}</button>
          ))}
        </div>
      </>}
      {others.length > 0 && <>
        <hr />
        <div className="lbl">换一家（会开一个新会话，先问你要不要交接）</div>
        {others.map(([id, p]) => {
          const m = p.models[0];
          return (
            <button key={id} className="mrow" onClick={() => onSwitch({ provider: id, model: m?.id ?? "", effort: fitEffort(value.effort, effortsOf(id, m?.id ?? "")) })}>
              <Tile provider={id} /><span>{p.name}</span><span className="sub2">{m?.name ?? ""}</span>
            </button>
          );
        })}
      </>}
    </>
  );
}

let ruler: CanvasRenderingContext2D | null = null;
/** How wide a text would be on one line, without laying it out. */
function textWidth(text: string, font: string): number {
  ruler ??= document.createElement("canvas").getContext("2d");
  if (!ruler) return 0;
  ruler.font = font || "14px sans-serif";
  return ruler.measureText(text).width;
}

const isCommand = (t: string) => /^\/[A-Za-z][\w:.-]*$/.test(t.split(/\s/)[0]); // not a path like /home/...

function Dock({ k, viewing, text, files, termTab, input, ctl, onText, onFiles, onRemove, onSent, onSwitch, onTerm }: {
  k: string; viewing: boolean; text: string; files: Pending[]; termTab: boolean;
  input: RefObject<HTMLTextAreaElement>; ctl: MutableRefObject<Scroll>;
  onText: (key: string, text: string) => void; onFiles: (list: FileList | File[]) => void; onRemove: (id: string) => void;
  onSent: (key: string, ids: string[]) => void; onSwitch: (b: Brain) => void; onTerm: () => void;
}) {
  const s = useStore((st) => {
    const x = st.sessions[k];
    return { provider: x?.provider ?? "", model: x?.model ?? "", effort: x?.effort ?? "", working: x?.state === "working", con: x?.console?.state ?? "" };
  }, shallow);
  const catalog = useStore((st) => st.catalog);
  const [sending, setSending] = useState(false);
  const [cmds, setCmds] = useState<Command[]>([]);   // slash commands this role offers
  const [pick, setPick] = useState(0);
  const [menuOff, setMenuOff] = useState(false);     // Esc closed the menu until the text changes
  const [focus, setFocus] = useState(false);
  const [picking, setPicking] = useState(false);     // the model menu is open
  const [multi, setMulti] = useState(false);         // the text has the whole width, the buttons are under it
  const [width, setWidth] = useState(0);
  const [note, setNote] = useState<"" | "ij" | "queued">("");  // what just happened to a message sent while it works
  const [error, setError] = useState("");
  const [pulse, setPulse] = useState(false);
  const picker = useRef<HTMLInputElement>(null), chip = useRef<HTMLButtonElement>(null), box = useRef<HTMLDivElement>(null);
  const slash = useRef<HTMLDivElement>(null);
  const fading = useRef<ReturnType<typeof setTimeout>>();
  const sentAt = useRef(0);
  useEffect(() => () => clearTimeout(fading.current), []);
  const setText = (v: string) => onText(k, v);
  const working = s.working && !viewing;
  const termUp = s.con === "ready" || s.con === "busy";  // then a message sent while it works goes into the turn
  const uploading = files.some((f) => !f.path && !f.error), failed = files.some((f) => f.error);
  const ready = files.filter((f) => f.path);
  const has = !!text.trim() || ready.length > 0;
  const can = has && !sending && !uploading && !failed && !viewing;

  // one line beside the buttons while the text fits there; a longer one gets the whole width (measured, not laid
  // out, so the two arrangements cannot flip back and forth), and the box grows with it
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setWidth(el.clientWidth));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  useLayoutEffect(() => {
    const el = input.current, comp = box.current;
    if (!el || !comp) return;
    let wide = text.includes("\n") || text.length > 160;
    if (!wide && text) {
      let room = comp.clientWidth - 30;  // the box's own padding and the text's
      for (const c of Array.from(comp.children) as HTMLElement[]) if (c !== el && !c.classList.contains("atts-row")) room -= c.offsetWidth + 4;
      wide = textWidth(text, getComputedStyle(el).font) > room;
    }
    if (wide !== multi) return setMulti(wide);  // measured again in the other arrangement
    el.style.height = "0px";
    el.style.height = `${Math.min(el.scrollHeight, 180)}px`;
  }, [text, multi, width, files.length, s.model, s.effort, working, input]);

  // slash commands, as in a CLI: a menu while typing "/", run without asking the model
  useEffect(() => {
    let alive = true;
    api.commands(k).then((c) => alive && setCmds(c)).catch(() => alive && setCmds([]));
    return () => { alive = false; };
  }, [k, s.provider, termUp]);
  const q = text.toLowerCase();
  const menuOpen = !viewing && !menuOff && /^\/\S*$/.test(text);
  const matches = menuOpen ? [
    ...cmds.filter((c) => c.name.toLowerCase().startsWith(q)),
    ...cmds.filter((c) => !c.name.toLowerCase().startsWith(q) && q.length > 1 && c.name.toLowerCase().includes(q.slice(1))),
  ] : [];
  useEffect(() => setPick(0), [text]);
  const at = Math.min(pick, matches.length - 1);
  // the picked command stays in sight: the menu itself is scrolled, never the column around it
  useLayoutEffect(() => {
    const menu = slash.current, el = menu?.children[at] as HTMLElement | undefined;
    if (!menu || !el) return;
    if (el.offsetTop < menu.scrollTop) menu.scrollTop = el.offsetTop;
    else if (el.offsetTop + el.offsetHeight > menu.scrollTop + menu.clientHeight) menu.scrollTop = el.offsetTop + el.offsetHeight - menu.clientHeight;
  }, [at, matches.length]);
  const tell = (what: "" | "ij" | "queued", problem = "") => {
    setNote(what);
    setError(problem);
    clearTimeout(fading.current);
    if (what || problem) fading.current = setTimeout(() => { setNote(""); setError(""); }, problem ? 8000 : 4000);
  };
  const runCommand = async (t: string) => {
    if (sending) return;
    setSending(true);
    try {
      const r = await api.command(k, t);
      onText(k, "");
      if (r.switch === "term") onTerm();
      ctl.current.toBottom();
    } catch { /* the error shows as a row */ } finally {
      setSending(false);
    }
  };
  const send = async () => {
    const t = text.trim();
    if (!has || sending || viewing) return;
    if (uploading) return tell("", "等附件上传完再发");
    if (failed) return tell("", "有附件没传上去：点它右上角的 × 移除后再发");
    if (!ready.length && isCommand(t)) return runCommand(t);
    setSending(true);
    setPulse(true);
    sentAt.current = Date.now();
    setTimeout(() => setPulse(false), 160);
    try {
      await act.send(k, t, ready.map((f) => f.path!));
      onSent(k, ready.map((f) => f.id));
      tell(working ? (termUp ? "ij" : "queued") : "");
      ctl.current.toBottom();
    } catch (e) {
      tell("", `没发出去：${errorText(e)}`);
    } finally {
      setSending(false);
    }
  };

  // the send button turns into stop the moment the box is empty and it works: the second click of a double
  // click on send must not land on that
  const stop = () => { if (Date.now() - sentAt.current > 600) act.cancel(k); };
  const lab = k.startsWith("lab:");
  const placeholder = viewing ? "这是前任的记录，只能查看"
    : working ? (termUp ? "可以直接插话…" : "这条会先排队…")   // short: the line below already says it is at work
    : lab ? (k.endsWith(":pi") ? `给${k.startsWith("lab:robot") ? "负责人" : " PI "}下指示…` : "直接下指示…")
    : "给秘书发消息…";
  const model = catalog[s.provider]?.models.find((m) => m.id === s.model)?.name ?? modelName(s.model);
  return (
    <div className="dock">
      {matches.length > 0 && (
        <div className="menu slash" ref={slash}>
          {matches.map((c, i) => (
            <button key={c.name} className={i === at ? "on" : ""}
                    onMouseDown={(e) => { e.preventDefault(); runCommand(c.name); }} onMouseEnter={() => setPick(i)}>
              <b>{c.name}</b><span>{c.desc}</span>{c.kind === "terminal" && <small>终端</small>}
            </button>
          ))}
        </div>
      )}
      <input ref={picker} type="file" multiple hidden onChange={(e) => { if (e.target.files) onFiles(e.target.files); e.target.value = ""; }} />
      <div ref={box} className={cls("composer", focus && "focus", working && "busy", multi && "multi", viewing && "ro")}>
        {files.length > 0 && (
          <div className="atts-row">
            {files.map((f) => (
              <div key={f.id} className={cls("pchip", f.error && "bad")} data-tip={f.error ?? f.name}>
                {f.preview ? <img src={f.preview} className={f.path ? "" : "up"} alt="" />
                  : <span className="nm"><I.file /><span>{f.name}</span>{!f.path && <small>{f.error ? "没传上去" : "上传中…"}</small>}</span>}
                {f.preview && !f.path && <span className="st">{f.error ? "没传上去" : "上传中…"}</span>}
                <button className="rm" data-tip="移除" aria-label="移除" onClick={() => onRemove(f.id)}><I.x /></button>
              </div>
            ))}
          </div>
        )}
        <button className="ib" disabled={viewing} data-tip="添加图片或文件（也可以粘贴截图、拖进来）" aria-label="添加附件" onClick={() => picker.current?.click()}><I.clip /></button>
        <textarea ref={input} value={text} rows={1} placeholder={placeholder} disabled={viewing}
                  onFocus={() => setFocus(true)} onBlur={() => setFocus(false)}
                  onPaste={(e) => {
                    const pasted = Array.from(e.clipboardData.files);
                    if (pasted.length) { e.preventDefault(); onFiles(pasted); }  // screenshots arrive as files
                  }}
                  onChange={(e) => { setText(e.target.value); setMenuOff(false); if (error) setError(""); }}
                  onKeyDown={(e) => {
                    if (e.nativeEvent.isComposing) return;
                    if (matches.length) {
                      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
                        e.preventDefault();
                        setPick((at + (e.key === "ArrowDown" ? 1 : matches.length - 1)) % matches.length);
                        return;
                      }
                      if (e.key === "Tab") { e.preventDefault(); setText(matches[at].name + " "); return; }
                      if (e.key === "Escape") { e.preventDefault(); setMenuOff(true); return; }
                      if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); runCommand(matches[at].name); return; }
                    }
                    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); }
                  }} />
        <button ref={chip} className="model" disabled={viewing || !s.provider} data-tip="换模型、思考强度或厂商" onClick={() => setPicking(true)}>
          <Tile provider={s.provider} /><span className="mn">{model}</span>{s.effort && <span className="eff">· {s.effort}</span>}<I.chev />
        </button>
        {/* while it works: stop, and with something written, send it in (stop stays one click away) */}
        {working && has && <button className="ib stop" data-tip="叫停这一轮" aria-label="叫停这一轮" onClick={stop}><I.stop /></button>}
        {working && !has
          ? <button className="send stop" data-tip="叫停这一轮" aria-label="叫停这一轮" onClick={stop}><I.stop /></button>
          : <button className={cls("send", !can && "dim", pulse && "pulse")} disabled={!can} aria-label="发送" onClick={send}
                    data-tip={uploading ? "等附件上传完" : failed ? "有附件没传上去" : working ? (termUp ? "插话 (Enter)" : "发送，排到这一轮之后 (Enter)") : "发送 (Enter)"}><I.send /></button>}
      </div>
      <Status k={k} focus={focus} canInject={termUp} note={note} error={error} termTab={termTab} />
      {picking && (
        <Pop anchor={chip.current} onClose={() => setPicking(false)} className="menu c-menu">
          <BrainMenu k={k} catalog={catalog} value={{ provider: s.provider, model: s.model, effort: s.effort }}
                     onSwitch={(b) => { setPicking(false); onSwitch(b); }} />
        </Pop>
      )}
    </div>
  );
}

// ---------------------------------------------------------------- head
/** The secretary's face, in the state she is in. */
function SecFace() {
  const sec = useStore((s) => s.sessions[SECRETARY]);
  const phase = useStore((s) => s.turns[SECRETARY]?.phase ?? null);
  const approvals = useStore((s) => s.approvals);
  const end = useStore((s) => s.turnEnd[SECRETARY]);
  return <SecHead lg state={useSecretaryState(sec, phase, approvals, end)} />;
}

/** Everyone you can talk to: the secretary, then each lab's people (robots' keepers last). */
function People({ cur, onPick }: { cur: string; onPick: (key: string) => void }) {
  const labs = useStore((s) => s.labs);
  const moods = useStore((s) => {
    const all: Record<string, string> = { [SECRETARY]: moodOf(s, SECRETARY, s.sessions[SECRETARY]?.state) };
    for (const l of s.labs) for (const r of l.roles) all[r.key] = moodOf(s, r.key, r.state);
    return all;
  }, shallow);
  const tail = (key: string) => <span className="sub2"><StateTail mood={moods[key] as "work" | "wait" | "idle"} />{key === cur && <I.check />}</span>;
  return (
    <>
      <button className={cls("mrow", cur === SECRETARY && "on")} onClick={() => onPick(SECRETARY)}><SecHead /><span>秘书</span>{tail(SECRETARY)}</button>
      {[...labs.filter((l) => l.kind !== "robot"), ...labs.filter((l) => l.kind === "robot")].map((l) => (
        <div key={l.id}>
          <div className="lbl">{l.name}</div>
          {l.roles.map((r) => (
            <button key={r.key} className={cls("mrow", cur === r.key && "on")} onClick={() => onPick(r.key)}>
              <Tile provider={r.provider} /><span>{r.title}</span>{tail(r.key)}
            </button>
          ))}
        </div>
      ))}
    </>
  );
}

/** Who you are talking to, and the way back to where they belong: their lab's page, or headquarters for the
 *  secretary. `children`: the tabs (对话 | 终端 | 直连), which sit in the same line. */
const Head = memo(function Head({ k, canAdopt, onRotate, onAdopt, children }: {
  k: string; canAdopt: boolean; onRotate: () => void; onAdopt: () => void; children?: ReactNode;
}) {
  const s = useStore((st) => st.sessions[k]);
  const viewing = useStore((st) => st.viewing);
  const catalog = useStore((st) => st.catalog);
  const lab = labOfKey(k);
  const place = useStore((st) => (lab ? st.labs.find((l) => l.id === lab)?.name ?? "实验室" : "总部"));
  const title = useStore((st) => (lab ? st.labs.find((l) => l.id === lab)?.roles.find((r) => r.key === k)?.title : undefined));
  const [menu, setMenu] = useState<"" | "who" | "more">("");
  const who = useRef<HTMLDivElement>(null), more = useRef<HTMLButtonElement>(null);
  const close = useCallback(() => setMenu(""), []);
  const sec = k === SECRETARY, con = s?.console;
  const past = [...(s?.past_sessions ?? [])].reverse();
  let line = "";
  if (s && viewing) line = `第 ${(s.past_sessions ?? []).findIndex((x) => x.id === viewing) + 1} 任的记录 · 只读`;
  else if (s) {
    // "Claude Opus 5.5", "Codex GPT-6-Astra", and only "Gemini 4 Neon" where the model's name says whose it is
    const p = catalog[s.provider], names = (p?.name ?? s.provider).split(" · "), on = tenure(s);
    const model = p?.models.find((m) => m.id === s.model)?.name ?? modelName(s.model);
    const named = names.some((n) => model.toLowerCase().startsWith(n.toLowerCase()));
    line = [named ? model : `${names[names.length - 1]} ${model}`, s.effort, `第 ${on.n} 任`,
            on.since ? `在岗 ${span(Date.now() / 1000 - on.since)}` : ""].filter(Boolean).join(" · ");
  }
  return (
    <>
      <div className="r-head">
        <button className="r-back" onClick={() => (lab ? act.openLab(lab) : act.home())} data-tip={`回到${place}`}><I.back /><span>{place}</span></button>
        <span className="r-sep">/</span>
        <div className="r-who" ref={who} role="button" tabIndex={0} data-tip="切换对话对象" onClick={() => setMenu("who")}
             onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); setMenu("who"); } }}>
          {sec ? <SecFace /> : <Tile provider={s?.provider ?? ""} lg />}
          <span className="two">
            <b><span>{sec ? "秘书" : title ?? s?.label ?? k}</span><I.chev /></b>
            <small data-tip="一个会话就是坐在这个岗位上的一个人">{line}</small>
          </span>
        </div>
        <span className="spacer" />
        {children}
        <button className="ib" ref={more} data-tip="会话" aria-label="会话" onClick={() => setMenu("more")}><I.more /></button>
      </div>
      {menu === "who" && (
        <Pop anchor={who.current} onClose={close} className="menu c-menu" align="left">
          <People cur={k} onPick={(key) => { close(); if (key !== k) act.pick(key); }} />
        </Pop>
      )}
      {menu === "more" && (
        <Pop anchor={more.current} onClose={close} className="menu c-menu">
          {con?.capable && (
            <button onClick={() => { close(); api.console(k, !con.enabled).catch(() => {}); }}>
              {con.enabled ? "终端改成按需打开" : "终端一直开着"}
              <small>{con.enabled ? "没事做、也没人看时自动关掉，有消息或你打开终端时再开" : "定时任务、后台监控要它一直开着"}</small>
            </button>
          )}
          {con?.capable && <hr />}
          <button onClick={() => { close(); onRotate(); }}>换一位新人<small>现在这位先写交接再离岗，记录保留</small></button>
          {canAdopt && <button onClick={() => { close(); onAdopt(); }}>接续已有会话…<small>接着你在终端里开过的会话</small></button>}
          {viewing && <button onClick={() => { close(); act.viewSession(null); }}>回到当前会话<small>现在看的是前任的记录</small></button>}
          {past.length > 0 && <hr />}
          {past.length > 0 && <div className="lbl">前任</div>}
          {past.map((x, i) => (
            <button key={x.id} className={x.id === viewing ? "on" : ""} onClick={() => { close(); act.viewSession(x.id); }}>
              第 {past.length - i} 任<small>{clock(x.ended)} 离岗 · {x.id.slice(0, 8)}</small>
            </button>
          ))}
        </Pop>
      )}
    </>
  );
});

// ---------------------------------------------------------------- terminal
/** What runs in a role's terminal, by the vendor it is on. */
const TOOL: Record<string, string> = { claude: "Claude Code", codex: "Codex", agy: "Antigravity", kimi: "Kimi Code", deepseek: "Claude Code · DeepSeek" };

/** The role's always-on CLI, live: what core runs in a pseudo-terminal (core/console.py), in the column's frame.
 *  One that is not running starts when you ask for it here; watching it is what keeps an on-demand one open. */
const TermPane = memo(function TermPane({ k, con, name, provider, auto }: { k: string; con: ConsoleInfo; name: string; provider: string; auto: boolean }) {
  const [asked, setAsked] = useState(auto);  // 现在打开 (or a command that needs the terminal brought you here)
  const [focus, setFocus] = useState(false);
  const [busy, setBusy] = useState(false);
  const up = con.state === "ready" || con.state === "busy";
  const shown = up || con.state === "starting" || (con.state === "off" && asked);
  const turnOn = async () => {
    setBusy(true);
    try { await api.console(k, true); } catch { /* its state says why */ } finally { setBusy(false); }
  };
  // why there is no terminal to show, and the button that starts one
  const why = con.state === "held" ? { title: "这个会话正开在你自己的终端里", body: `${con.error ?? ""}\n这期间发给它的消息会照旧一条一条处理。`.trim(), action: "" }
    : con.state === "failed" ? { title: "终端没能启动", body: con.error ?? "", action: "重试" }
    : con.state === "stopped" ? { title: "终端已退出", body: con.error ?? "", action: "重新打开" } : null;
  return (
    <div className="termwrap">
      <div className="termneed"><NeedList only={k} /></div>
      <div className={cls("term real", focus && shown && "focus")} onFocus={() => setFocus(true)} onBlur={() => setFocus(false)}>
        <div className="term-bar">
          <I.term /><b>{shown ? TOOL[provider] ?? "终端" : `${name} 的终端`}</b>
          <span>{shown ? name : con.state === "held" ? "开在你自己的终端里" : "没在运行"}</span>
          <span className="sw" data-tip={con.enabled ? "终端一直开着。关掉就改成按需：没事做、也没人看时自动关，有消息或你打开时再开" : "按需打开。打开就一直开着：定时任务、后台监控需要"}>
            常开<button className={cls("toggle", !con.enabled && "off")} role="switch" aria-checked={con.enabled} aria-label="终端常开"
                        onClick={() => api.console(k, !con.enabled).catch(() => {})} />
          </span>
        </div>
        {shown ? (
          <div className="term-x">
            <XTerm url={consoleUrl(k)} />
            {!up && <span className="term-pill"><i className="dot on" />终端启动中…</span>}
          </div>
        ) : why ? (
          <div className="term-card"><div>
            <b className={con.state === "held" ? "yours" : undefined}>{why.title}</b>
            {why.body && <p>{why.body}</p>}
            {why.action && <button className="btn" disabled={busy} onClick={turnOn}>{busy ? "启动中…" : why.action}</button>}
          </div></div>
        ) : (
          <div className="term-card"><div>
            {con.enabled ? "这个岗位的终端设成了常开，现在还没起来。" : <>这个岗位的终端按需开：<br />派任务或你发消息时拉起来，没事做也没人看时自动关掉，<br />下次接着同一个会话。</>}
            <br /><button className="btn" onClick={() => setAsked(true)}><I.term />现在打开</button>
          </div></div>
        )}
      </div>
      <div className="term-hint">
        <I.desk /><span>直接打字就是在它的终端里说话，对话页会同步记下</span>
        <span className="kb"><kbd>Ctrl</kbd><kbd>`</kbd>&nbsp;回对话</span>
      </div>
    </div>
  );
});

// ---------------------------------------------------------------- the column
const TABS: Record<Tab, { label: string; Icon: (p: { className?: string }) => JSX.Element }> = {
  chat: { label: "对话", Icon: I.msg }, term: { label: "终端", Icon: I.term }, dev: { label: "直连", Icon: I.plug },
};

export const ChatPanel = forwardRef<ChatHandle, {
  shown: boolean;                    // a page is in its place when not: nothing is drawn, what you were writing is kept
  onRotate: () => void;              // a new person (session) in this role
  onAdopt?: () => void;              // lab roles only: continue an existing CLI session
  onSwitch: (to: Brain) => void;     // another vendor: needs a new session, the window confirms
  device?: ReactNode;                // a robot's keeper: your own terminal on the robot (直连)
}>(function ChatPanel(p, ref) {
  const k = useStore((s) => s.target);
  const viewing = useStore((s) => s.viewing);
  const con = useStore((s) => s.sessions[s.target]?.console);
  const who = useStore((s) => { const x = s.sessions[s.target]; return { name: x?.label ?? (s.target === SECRETARY ? "秘书" : s.target), provider: x?.provider ?? "" }; }, shallow);
  const pastIndex = useStore((s) => (s.viewing ? (s.sessions[s.target]?.past_sessions ?? []).findIndex((x) => x.id === s.viewing) + 1 : 0));
  const [tabs, setTabs] = useState<Record<string, Tab>>({});        // which tab each conversation shows
  const [drafts, setDrafts] = useState<Record<string, string>>({}); // what you were writing to each
  const [atts, setAtts] = useState<Record<string, Pending[]>>({});  // and the files waiting to go with it
  const [dragging, setDragging] = useState(false);
  const [lightbox, setLightbox] = useState<string | null>(null);
  const [termFor, setTermFor] = useState("");                      // a command asked for this role's terminal: open it at once
  const input = useRef<HTMLTextAreaElement>(null);
  const ctl = useRef<Scroll>({ toBottom: () => {} });
  const wantFocus = useRef(false);

  const offered: Tab[] = viewing ? ["chat"] : ["chat", ...(con?.capable ? ["term" as const] : []), ...(p.device ? ["dev" as const] : [])];
  const tab = offered.includes(tabs[k] ?? "chat") ? tabs[k] ?? "chat" : "chat";
  const show = useCallback((key: string, t: Tab) => setTabs((cur) => (cur[key] === t ? cur : { ...cur, [key]: t })), []);
  const termUp = con?.state === "ready" || con?.state === "busy";

  // what the window does for this column, always the latest, behind functions that never change
  const now = useRef({ p, k, tab, viewing, term: offered.includes("term") });
  now.current = { p, k, tab, viewing, term: offered.includes("term") };
  const rotate = useCallback(() => now.current.p.onRotate(), []);
  const adopt = useCallback(() => now.current.p.onAdopt?.(), []);
  const switchTo = useCallback((b: Brain) => now.current.p.onSwitch(b), []);
  const closeLightbox = useCallback(() => setLightbox(null), []);

  useImperativeHandle(ref, () => ({
    focus: () => input.current?.focus(),
    show: (t, key) => show(key ?? getState().target, t),
  }), [show]);

  // Ctrl+` : between the conversation and the terminal (before the terminal itself gets the key)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const c = now.current;
      if (e.code !== "Backquote" || !e.ctrlKey || e.altKey || e.metaKey || e.shiftKey || !c.term || !c.p.shown) return;
      e.preventDefault();
      e.stopPropagation();
      wantFocus.current = c.tab === "term";
      show(c.k, c.tab === "term" ? "chat" : "term");
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [show]);
  useEffect(() => {
    if (tab === "chat" && wantFocus.current) input.current?.focus();
    wantFocus.current = false;
    if (tab !== "term") setTermFor("");
  }, [tab, k]);
  // a conversation that has just been opened is ready to be written in
  useEffect(() => { if (p.shown && now.current.tab === "chat") input.current?.focus(); }, [p.shown, k]);

  const addFiles = useCallback((list: FileList | File[]) => {
    const key = now.current.k;
    for (const file of Array.from(list)) {
      const id = Math.random().toString(36).slice(2);
      const name = file.name || `截图_${new Date().toTimeString().slice(0, 8).replace(/:/g, "")}.png`;
      const preview = file.type.startsWith("image/") ? URL.createObjectURL(file) : undefined;
      const patch = (x: Partial<Pending>) => setAtts((all) => ({ ...all, [key]: (all[key] ?? []).map((f) => (f.id === id ? { ...f, ...x } : f)) }));
      setAtts((all) => ({ ...all, [key]: [...(all[key] ?? []), { id, name, preview }] }));
      upload(file, name).then((r) => patch({ path: r.path })).catch((e) => patch({ error: String(e.message || e) }));
    }
  }, []);
  const files = atts[k] ?? NO_FILES;
  const dropFiles = (key: string, gone: (f: Pending) => boolean) => {
    (atts[key] ?? []).filter(gone).forEach((f) => f.preview && URL.revokeObjectURL(f.preview));
    setAtts((all) => ({ ...all, [key]: (all[key] ?? []).filter((f) => !gone(f)) }));
  };
  const setDraft = (key: string, text: string) => setDrafts((d) => ((d[key] ?? "") === text ? d : { ...d, [key]: text }));

  if (!p.shown) return null;
  const tabsBar = !viewing && offered.length > 1 && (
    <div className="rtabs">
      <TabMark className="pillbg" dep={`${tab}|${offered.join()}|${termUp}`} />
      {offered.map((t) => {
        const { label, Icon } = TABS[t];
        const tip = t === "dev" ? "你自己直接连到机器人上操作，不经过 AI" : t === "term" && con
          ? `${termUp ? (con.enabled ? "终端一直开着" : "终端开着（没事做时自动关）") : con.state === "held" ? "这个会话正开在你自己的终端里"
              : con.enabled ? "终端没开" : "终端按需打开：现在关着"} · Ctrl+\` 在对话和终端之间切换` : undefined;
        return (
          <button key={t} className={tab === t ? "on" : ""} data-tip={tip} onClick={() => show(k, t)}>
            <Icon />{label}{t === "term" && termUp && <i className="dot on" />}
          </button>
        );
      })}
    </div>
  );
  return (
    <div id="convo"
         onDragOver={(e) => { if (!viewing && e.dataTransfer.types.includes("Files")) { e.preventDefault(); setDragging(true); } }}
         onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setDragging(false); }}
         onDrop={(e) => {
           e.preventDefault();
           setDragging(false);
           if (viewing || !e.dataTransfer.files.length) return;
           addFiles(e.dataTransfer.files);
           show(k, "chat");  // where what was dropped shows
         }}>
      {dragging && <div className="dropzone"><span>松开即可添加附件</span></div>}
      {lightbox && createPortal(<Lightbox src={lightbox} onClose={closeLightbox} />, document.body)}
      <Head k={k} canAdopt={!!p.onAdopt} onRotate={rotate} onAdopt={adopt}>{tabsBar}</Head>
      {viewing && (
        <div className="viewing">
          <span>正在看第 {pastIndex} 任的记录（只读）</span>
          <button onClick={() => act.viewSession(null)}>回到当前会话</button>
        </div>
      )}
      <div className="r-body">
        {tab === "chat" && (
          <div className="pane swap" key={`chat|${k}|${viewing ?? ""}`}>
            <Thread onOpen={setLightbox} ctl={ctl} />
            <Dock k={k} viewing={!!viewing} text={drafts[k] ?? ""} files={files} termTab={offered.includes("term")} input={input} ctl={ctl}
                  onText={setDraft} onFiles={addFiles} onRemove={(id) => { dropFiles(k, (f) => f.id === id); input.current?.focus(); }}
                  onSent={(key, ids) => { setDraft(key, ""); dropFiles(key, (f) => ids.includes(f.id)); }}
                  onSwitch={switchTo} onTerm={() => { setTermFor(k); show(k, "term"); }} />
          </div>
        )}
        {tab === "term" && con && (
          <div className="pane swap" key={`term|${k}`}><TermPane k={k} con={con} name={who.name} provider={who.provider} auto={termFor === k} /></div>
        )}
        {tab === "dev" && <div className="pane swap" key={`dev|${k}`}>{p.device}</div>}
      </div>
    </div>
  );
});
