/** A lab: its people as an org chart, and below it what they said to each other, the task board and the long jobs.
 *  The look is src/j.css (.lab-title, .org, .node, .tabs, .ev, .tk, .run) plus lab.css for what a real lab needs
 *  beyond the design's example: several reviewers, any number of workers, rows that unfold.
 *  Everything is read from the store; a role's state has three looks only (working, waiting for you, nothing). */
import { memo, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { api, errorText } from "../api";
import { act, moodOf, shallow, useStore, type State, type TaskFocus } from "../store";
import type { Catalog, Lab, LabRow, Resource, Role, Run, Task } from "../types";
import { clock, externalBy, placed } from "../util";
import { Glyph, I, Pop, TabMark, Tile, Timer } from "./atoms";
import { boardStatus, flagged, issues, isOpen, daysSince, statusLabel as STATUS } from "../taskReview";
import { ManageTask, SuspensionDialog } from "./TaskManagement";
import { MemberRemoval, PendingHeader, pendingFor } from "./MemberRemoval";
import { NewPersonModal } from "./NewPerson";
import { DevicePanel } from "./Robots";
import { BrainPicker, Button, Field, inputCls, Modal, type Brain } from "./ui";
import "./lab.css";

const KIND: Record<string, string> = { pi: "PI", worker: "执行", reviewer: "复核" };
const NONE: never[] = [];

function modelLabel(catalog: Catalog, r: { provider: string; model: string }) {
  return catalog[r.provider]?.models.find((m) => m.id === r.model)?.name ?? r.model;
}

const short = (p: string) => p.replace(/^\/home\/[^/]+/, "~");
const CLI_NAME: Record<string, string> = { claude: "Claude Code", deepseek: "Claude Code", codex: "Codex", kimi: "Kimi", agy: "Antigravity" };

/** Why a role waits for you, or "" when it does not (core/approvals.py, core/attention.py). */
function waitReason(s: Pick<State, "approvals" | "attention">, key: string): string {
  if (s.approvals.some((a) => a.info.session_key === key)) return "等你批准";
  const item = s.attention.find((a) => a.key === key);
  return item ? (item.kind === "failed" ? "出错了，等你处理" : "等你答复") : "";
}

const ErrorBox = ({ text }: { text: string }) =>
  text ? <div className="rounded-lg bg-critical/10 px-3 py-2 text-[12px] text-critical">{text}</div> : null;

// ------------------------------------------------------------------ a new lab, a session carried on

const TEMPLATES = [
  { id: "solo", name: "只有 PI", desc: "先让 PI 一个人干，之后随时加人" },
  { id: "lead_review", name: "主导 + 复核", desc: "PI 干活，复核员只读、只给意见（SmolVLA 的做法）" },
  { id: "lead_split", name: "主导 + 分工", desc: "PI 拆任务，两位执行员各做一块（DOA 的做法）" },
];

/** Vendors by name, for one that is not installed (the catalog lists only those that are). */
const VENDOR: Record<string, string> = { claude: "Claude", codex: "Codex", kimi: "Kimi", agy: "Gemini", deepseek: "DeepSeek" };

export function CreateLabModal({ catalog, onClose, onCreated }: { catalog: Catalog; onClose: () => void; onCreated: (l: Lab) => void }) {
  const [mode, setMode] = useState<"new" | "import">("new");
  const [name, setName] = useState("");
  const [path, setPath] = useState("");
  const [template, setTemplate] = useState("lead_review");
  const [pi, setPi] = useState<Brain>(() => placed(catalog, { provider: "claude", model: "claude-opus-5-5", effort: "max" }));
  useEffect(() => setPi((b) => placed(catalog, b)), [catalog]);  // (the catalog may come after the dialog opened)
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [root, setRoot] = useState<string | null>(null);  // where new folders go: the setting core uses
  useEffect(() => { api.settings().then((v) => setRoot(v.labs_root.replace(/(.)\/+$/, "$1"))).catch(() => {}); }, []);
  // who each template starts with on this computer: a vendor whose CLI is not installed is replaced before the lab is made
  const [teams, setTeams] = useState<Awaited<ReturnType<typeof api.labTemplates>> | null>(null);
  useEffect(() => { api.labTemplates(pi.provider, pi.model).then(setTeams).catch(() => {}); }, [pi.provider, pi.model]);
  const vendor = (p: string) => catalog[p]?.name ?? VENDOR[p] ?? p;

  const pick = async () => {
    const p = await window.principal.pickFolder();
    if (p) {
      setPath(p);
      if (!name) setName(p.split("/").pop() ?? "");
    }
  };
  const submit = async () => {
    setBusy(true);
    setErr("");
    try {
      onCreated(await api.createLab({ name, mode, path: mode === "import" ? path : undefined, template, pi }));
    } catch (e) {
      setErr(errorText(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal title="新建实验室" onClose={onClose}
           footer={<><Button onClick={onClose}>取消</Button>
             <Button kind="primary" disabled={busy || !name.trim() || (mode === "import" && !path)} onClick={submit}>
               {busy ? "创建中…" : "创建"}</Button></>}>
      <div className="flex rounded-lg bg-sunken p-0.5 text-[12.5px]">
        {(["new", "import"] as const).map((m) => (
          <button key={m} onClick={() => setMode(m)}
                  className={`flex-1 rounded-md py-1.5 ${mode === m ? "bg-panel font-medium shadow-sm" : "text-muted"}`}>
            {m === "new" ? "新建文件夹" : "导入已有项目"}
          </button>
        ))}
      </div>
      {mode === "import" && (
        <Field label="项目文件夹" hint="以前就是实验室的文件夹（或它的副本）带着原来的成员导入，下面的岗位和 PI 不用选">
          <div className="flex gap-2">
            <input className={inputCls} value={path} onChange={(e) => setPath(e.target.value)} placeholder="~/projects/my-robot-project" />
            <Button onClick={pick}>选择…</Button>
          </div>
        </Field>
      )}
      <Field label="名字" hint={mode === "new" && root !== null ? `会在 ${root === "/" ? "" : root}/${name.trim() || "名字"} 新建文件夹` : undefined}>
        <input className={inputCls} value={name} onChange={(e) => setName(e.target.value)} placeholder="SmolVLA" autoFocus />
      </Field>
      <Field label="一开始的岗位">
        <div className="space-y-1.5">
          {TEMPLATES.map((t) => (
            <button key={t.id} onClick={() => setTemplate(t.id)}
                    className={`block w-full rounded-lg px-3 py-2 text-left ring-1 ${template === t.id ? "bg-accent-soft ring-accent/50" : "ring-line hover:bg-sunken"}`}>
              <div className="text-[13px] font-medium">{t.name}</div>
              <div className="text-[11.5px] text-muted">{t.desc}</div>
              {!!teams?.[t.id]?.length && (
                <div className="mt-0.5 text-[11.5px] text-ink2">
                  {teams[t.id].map((r) => `${r.title}：${vendor(r.provider)}${r.was ? `（本机没有 ${vendor(r.was)}）` : ""}`).join(" · ")}
                </div>
              )}
            </button>
          ))}
        </div>
      </Field>
      <Field label="PI 用谁" hint="之后可以随时换">
        <BrainPicker catalog={catalog} value={pi} onChange={setPi} />
      </Field>
      <ErrorBox text={err} />
    </Modal>
  );
}

export function AdoptModal({ lab, role, onClose }: { lab: string; role: Role; onClose: () => void }) {
  const [rows, setRows] = useState<{ id: string; title: string; updated: number; in_use: boolean }[] | null>(null);
  const [err, setErr] = useState("");
  useEffect(() => { api.candidates(lab, role.id).then(setRows).catch((e) => setErr(errorText(e))); }, [lab, role.id]);
  const adopt = async (id: string, title: string) => {
    try {
      await api.adopt(lab, role.id, id, title);
      onClose();
    } catch (e) {
      setErr(errorText(e));
    }
  };
  return (
    <Modal title={`「${role.title}」接续已有会话`} onClose={onClose} footer={<Button onClick={onClose}>关闭</Button>}>
      <p className="text-[12.5px] leading-6 text-ink2">
        选一个你在这个文件夹里用 {CLI_NAME[role.provider] ?? role.provider} 开过的会话，岗位就接着它干，原来的上下文都还在。
        下一轮会先附上岗位说明。<b className="font-medium text-ink">接续后别在终端里同时用这个会话。</b>
      </p>
      <ErrorBox text={err} />
      {!rows && !err && <div className="py-6 text-center text-[12.5px] text-muted">读取中…</div>}
      {rows && rows.length === 0 && <div className="py-6 text-center text-[12.5px] text-muted">这个文件夹里没有找到会话。</div>}
      <div className="space-y-1.5">
        {rows?.map((r) => (
          <div key={r.id} className="flex items-center gap-3 rounded-lg px-3 py-2 ring-1 ring-line">
            <div className="min-w-0 flex-1">
              <div className="truncate text-[12.5px]" title={r.title}>{r.title}</div>
              <div className="text-[10.5px] text-muted">{clock(r.updated)} · {r.id.slice(0, 8)}</div>
            </div>
            {r.in_use ? <span className="text-[11px] text-muted">使用中</span>
              : <Button onClick={() => adopt(r.id, r.title)}>接续</Button>}
          </div>
        ))}
      </div>
    </Modal>
  );
}

// ------------------------------------------------------------------ people: editing, adding

function EditRoleModal({ lab, role, onClose }: { lab: Lab; role: Role; onClose: () => void }) {
  const [title, setTitle] = useState(role.title);
  const [duty, setDuty] = useState(role.duty);
  const [err, setErr] = useState("");
  const save = async () => {
    try {
      await api.patchRole(lab.id, role.id, { title, duty });
      onClose();
    } catch (e) {
      setErr(errorText(e));
    }
  };
  return (
    <Modal title={`「${role.title}」的名称和职责`} onClose={onClose}
           footer={<><Button onClick={onClose}>取消</Button><Button kind="primary" onClick={save} disabled={!title.trim()}>保存</Button></>}>
      <Field label="岗位名称"><input className={inputCls} value={title} onChange={(e) => setTitle(e.target.value)} /></Field>
      <Field label="职责" hint={role.kind === "pi" ? "写进它的岗位说明，下一轮开始照新的做" : "写进它的岗位说明，下一轮开始照新的做；PI 也会收到通知"}>
        <textarea className={`${inputCls} min-h-[96px] resize-y`} value={duty} onChange={(e) => setDuty(e.target.value)} autoFocus
                  placeholder={role.kind === "reviewer" ? "审查 PI 的实验设计和结论，只给建议" : "负责数据处理部分"} />
      </Field>
      <ErrorBox text={err} />
    </Modal>
  );
}

type Candidate = { id: string; title: string; updated: number; in_use: boolean };

/** For a new member: start fresh, or carry on a session you already had with this CLI in the lab's folder. */
function SessionPicker({ lab, provider, value, onChange }: { lab: Lab; provider: string; value: Candidate | null; onChange: (c: Candidate | null) => void }) {
  const [rows, setRows] = useState<Candidate[] | null>(null);
  useEffect(() => {
    setRows(null);
    onChange(null);
    api.labSessions(lab.id, provider).then(setRows).catch(() => setRows([]));
  }, [lab.id, provider]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!rows?.length) return null;
  const opt = (c: Candidate | null) => {
    const on = value?.id === c?.id || (!value && !c);
    return (
      <button key={c?.id ?? "new"} disabled={c?.in_use} onClick={() => onChange(c)}
              className={`flex w-full items-center gap-2 rounded-lg px-3 py-1.5 text-left ring-1 disabled:opacity-50 ${on ? "bg-accent-soft ring-accent/50" : "ring-line hover:bg-sunken"}`}>
        <span className="min-w-0 flex-1 truncate text-[12.5px]" title={c?.title}>{c ? c.title : "新开一个会话（全新的人）"}</span>
        {c && <span className="shrink-0 text-[10.5px] text-muted">{c.in_use ? "已在别的岗位" : clock(c.updated)}</span>}
      </button>
    );
  };
  return (
    <Field label={`接续你在这个文件夹里的 ${CLI_NAME[provider] ?? provider} 会话（可选）`}
           hint="接续后它带着原来的上下文上岗，下一轮先收到岗位说明。之后别在终端里同时用这个会话。">
      <div className="max-h-48 space-y-1 overflow-y-auto">{opt(null)}{rows.map(opt)}</div>
    </Field>
  );
}

function AddRoleModal({ lab, catalog, initialKind, onClose }: { lab: Lab; catalog: Catalog; initialKind: "worker" | "reviewer"; onClose: () => void }) {
  const [title, setTitle] = useState("");
  const [kind, setKind] = useState<"worker" | "reviewer">(initialKind);
  const [duty, setDuty] = useState("");
  // a reviewer is best a different vendor from the PI; an engineer, whatever does the work well
  const [brain, setBrain] = useState<Brain>(() => placed(catalog,
    initialKind === "reviewer" && catalog.codex ? { provider: "codex", model: catalog.codex.models[0]?.id ?? "", effort: "high" }
      : { provider: "claude", model: "claude-sonnet-5-5", effort: "high" }));
  useEffect(() => setBrain((b) => placed(catalog, b)), [catalog]);
  const [err, setErr] = useState("");
  const [carry, setCarry] = useState<Candidate | null>(null);
  const submit = async () => {
    try {
      await api.addRole(lab.id, { title: title || KIND[kind], kind, duty, ...brain,
                                  ...(carry ? { session_id: carry.id, session_title: carry.title } : {}) });
      onClose();
    } catch (e) {
      setErr(errorText(e));
    }
  };
  return (
    <Modal title={`给「${lab.name}」加岗位`} onClose={onClose}
           footer={<><Button onClick={onClose}>取消</Button><Button kind="primary" onClick={submit}>添加</Button></>}>
      <div className="flex rounded-lg bg-sunken p-0.5 text-[12.5px]">
        {(["reviewer", "worker"] as const).map((k) => (
          <button key={k} onClick={() => setKind(k)}
                  className={`flex-1 rounded-md py-1.5 ${kind === k ? "bg-panel font-medium shadow-sm" : "text-muted"}`}>
            {k === "reviewer" ? "复核（和 PI 平级，只读，只给意见）" : "执行（PI 派活，可以改文件）"}
          </button>
        ))}
      </div>
      <Field label="岗位名称"><input className={inputCls} value={title} onChange={(e) => setTitle(e.target.value)} placeholder={kind === "reviewer" ? "复核" : "执行 P1"} autoFocus /></Field>
      <Field label="职责" hint="会写进这个岗位的说明里，PI 也会收到通知">
        <textarea className={`${inputCls} min-h-[72px] resize-y`} value={duty} onChange={(e) => setDuty(e.target.value)}
                  placeholder={kind === "reviewer" ? "审查 PI 的实验设计和结论，只给建议" : "负责数据处理部分"} />
      </Field>
      <Field label="由谁来做"><BrainPicker catalog={catalog} value={brain} onChange={setBrain} /></Field>
      <SessionPicker lab={lab} provider={brain.provider} value={carry} onChange={setCarry} />
      <ErrorBox text={err} />
    </Modal>
  );
}

/** Read-only folders: deleting or overwriting fails for any program, whatever an agent tries (core/protect.py). */
function ProtectModal({ lab, onClose }: { lab: Lab; onClose: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true); setError("");
    try { await fn(); } catch (e) { setError(errorText(e)); } finally { setBusy(false); }
  };
  const add = () => run(async () => {
    const p = await window.principal.pickFolder();
    if (p) await api.protect(lab.id, p, true);
  });
  return (
    <Modal title="受保护的文件夹" onClose={onClose}
           footer={<><Button onClick={onClose}>完成</Button><Button kind="primary" disabled={busy} onClick={add}>{busy ? "处理中…" : "添加文件夹…"}</Button></>}>
      <p className="text-[12.5px] leading-5 text-ink2">
        设成只读后，里面的东西对任何程序都改不了、删不掉、也加不进新文件（包括 AI 自己写的脚本）。适合原始数据、标定结果、已发表的实验记录。
        你自己要往里写时，先在这里取消保护。
      </p>
      <div className="mt-3 divide-y divide-line rounded-xl ring-1 ring-line">
        {(lab.protected ?? []).length === 0 && <div className="px-3 py-3 text-[12px] text-muted">还没有受保护的文件夹。</div>}
        {(lab.protected ?? []).map((p) => (
          <div key={p} className="flex items-center gap-2 px-3 py-2 text-[12.5px]">
            <I.lock className="text-muted" />
            <span className="min-w-0 flex-1 truncate font-mono text-[12px]" title={p}>{p}</span>
            <button disabled={busy} onClick={() => { if (confirm(`取消 ${p} 的保护，恢复可写？`)) run(() => api.protect(lab.id, p, false)); }}
                    className="shrink-0 text-[11.5px] text-muted hover:text-critical">取消保护</button>
          </div>
        ))}
      </div>
      {error && <div className="mt-2 text-[12px] text-critical">{error}</div>}
    </Modal>
  );
}

// ------------------------------------------------------------------ org chart

type NodeAct = "edit" | "rotate" | "remove" | "suspend";

/** One person: who (name, kind), and what they are doing right now; at rest, its duty, or the model it runs on
 *  (five roles all called 复核 differ in that alone). `dense`: one line, for a lab of many (the duty is in the hint). */
const Node = memo(function Node({ role, kind, model, tip, ext, left, top, selected, dense, onAct }: {
  role: Role; kind: string; model: string; tip: string; ext: string; left: string; top: number; selected: boolean; dense: boolean;
  onAct: (what: NodeAct, role: Role) => void;
}) {
  const activity = useStore((s) => s.turns[role.key]?.activity ?? null);
  const started = useStore((s) => s.turns[role.key]?.started ?? null);
  const mood = useStore((s) => moodOf(s, role.key, role.state));
  const waits = useStore((s) => (mood === "wait" ? waitReason(s, role.key) : ""));
  const line = ext ? (activity ? `${ext} · ${activity}` : ext) : activity ?? "工作中…";
  const pick = () => act.pick(role.key);
  const now = mood === "work" ? <><Glyph /><span className="what">{line}</span><Timer since={started} /></>
    : mood === "wait" ? <><i className="dot wait" /><span className="what">{waits || "等你"}</span></>
    : role.suspended ? <span className="what paused-label">已停用 · {role.id}</span> : null;
  return (
    <div className={`node${dense ? " dense" : ""}${mood === "idle" ? "" : ` ${mood}`}${selected ? " on" : ""}`} style={{ left, top }}
         role="button" tabIndex={0} data-tip={tip} onClick={pick}
         onKeyDown={(e) => { if (e.key === "Enter" && e.target === e.currentTarget) pick(); }}>
      <div className="tools" onClick={(e) => e.stopPropagation()}>
        <button className="ib" data-tip="改名称和职责" onClick={() => onAct("edit", role)}><I.pen /></button>
        <button className="ib" data-tip="换一位新人（现在这位先写交接，记录保留）" onClick={() => onAct("rotate", role)}><I.swap /></button>
        {role.kind !== "pi" && <button className="ib" data-tip={role.suspended ? "恢复接单" : "暂停接单"} aria-haspopup="dialog"
          aria-label={`${role.suspended ? "恢复" : "停用"}成员 ${role.id}`} onClick={() => onAct("suspend", role)}>
          {role.suspended ? <I.play /> : <I.pause />}</button>}
        {role.kind !== "pi" && <button className="ib danger" data-tip="移出实验室" aria-haspopup="dialog"
          aria-label={`移出${role.title}（${model}，${role.id}）`} onClick={() => onAct("remove", role)}><I.x /></button>}
      </div>
      {dense ? (
        <><Tile provider={role.provider} /><b>{role.title}</b>{now ?? <span className="what idle">{model}</span>}</>
      ) : (
        <>
          <div className="n1"><Tile provider={role.provider} /><b>{role.title}</b>{kind && <span className="k">{kind}</span>}</div>
          <div className={`n2${now ? "" : " idle"}`}>{now ?? <span className="what">{role.duty || model}</span>}</div>
        </>
      )}
    </div>
  );
});

// The chart's grid: three columns. With room (a small lab, the design's own example) a node has two lines and the PI
// sits in the middle, reviewers one under another beside it. A lab of many would fill the screen that way and push
// what its people said below it, so there a node is one line, the PI is at the left and reviewers go two to a row.
const COL = 34.25, NODE_W = 31.5, SMALL = 28, PER_ROW = 3;
const n1 = (v: number) => Math.round(v * 10) / 10;
type Spot = { col: number; top: number };

function layout(dense: boolean, reviewers: number, workers: number) {
  const H = dense ? 40 : 68, PITCH = dense ? 46 : 78;
  const pi: Spot = { col: dense ? 0 : 1, top: 0 };
  const rev = (i: number): Spot => (dense ? { col: 1 + (i % 2), top: Math.floor(i / 2) * PITCH } : { col: 2, top: i * PITCH });
  const addRev = rev(reviewers);
  const addRevH = reviewers && (!dense || addRev.col === 1) ? SMALL : H;  // alone on a new row, "add" is a small one
  const sideBottom = addRev.top + addRevH;
  const row2 = dense ? Math.max(H, sideBottom) + 24 : Math.max(138, sideBottom + 32);
  const work = (k: number): Spot => ({ col: k % PER_ROW, top: row2 + Math.floor(k / PER_ROW) * PITCH });
  const addWork = work(workers);
  const addWorkH = workers && addWork.col === 0 ? SMALL : H;
  return { H, PITCH, pi, rev, addRev, addRevH, sideBottom, row2, work, addWork, addWorkH, height: addWork.top + addWorkH + 6 };
}

/** The PI; reviewers beside it (independent and read-only: a dashed line); workers below it (the PI hands them
 *  work: a solid line, alive while one works), three to a row. */
const Org = memo(function Org({ lab, catalog, onAct, onAdd }: {
  lab: Lab; catalog: Catalog; onAct: (what: NodeAct, role: Role) => void; onAdd: (kind: "worker" | "reviewer") => void;
}) {
  const box = useRef<HTMLDivElement>(null);
  const [w, setW] = useState(0);
  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    setW(el.clientWidth);
    const watch = new ResizeObserver(() => setW(el.clientWidth));
    watch.observe(el);
    return () => watch.disconnect();
  }, []);
  const robot = lab.kind === "robot";
  const pi = lab.roles.find((r) => r.kind === "pi");
  const reviewers = lab.roles.filter((r) => r.kind === "reviewer");
  const workers = lab.roles.filter((r) => r.kind === "worker");
  const flowing = useStore((s) => workers.filter((r) => moodOf(s, r.key, r.state) === "work").map((r) => r.id).join(","));
  const titleOf = (k: string) => lab.roles.find((r) => r.key === k)?.title ?? (k === "secretary" ? "秘书" : k.split(":").pop() ?? k);

  const dense = lab.roles.length > 5 || reviewers.length > 2;
  const g = layout(dense, reviewers.length, workers.length);

  const node = (r: Role, at: Spot) => {
    const kind = r.kind === "pi" ? (robot ? "负责人" : "") : KIND[r.kind];
    const model = `${modelLabel(catalog, r)} · ${r.effort}`;
    const tip = `${r.id} · ${catalog[r.provider]?.name ?? r.provider} ${model}${r.kind === "reviewer" ? " · 只读" : ""}${r.duty ? `\n${r.duty}` : ""}`;
    return <Node key={r.id} role={r} kind={kind === r.title ? "" : kind} model={model} tip={tip} left={`${at.col * COL}%`} top={at.top}
                 selected={false} dense={dense} ext={r.state === "external" ? externalBy(r.by, titleOf).text : ""} onAct={onAct} />;
  };

  // the wires, in px of the chart's own width
  const wires: { d: string; cls: string }[] = [];
  if (pi && w) {
    const px = (pct: number) => (pct / 100) * w, x = (col: number) => px(col * COL);
    const nw = px(NODE_W), gap = px(COL - NODE_W), mid = g.H / 2;
    const piCx = n1(x(g.pi.col) + nw / 2), piRight = x(g.pi.col) + nw, trunk = n1(piRight + gap / 2);
    reviewers.forEach((_, i) => {
      const at = g.rev(i), y = at.top + mid;
      wires.push({ cls: "dash", d: at.col > g.pi.col + 1 ? `M${n1(x(at.col) - gap)} ${y}H${n1(x(at.col))}`  // from its neighbour in the row
        : at.top === 0 ? `M${n1(piRight)} ${mid}H${n1(x(at.col))}` : `M${trunk} ${mid}V${y}H${n1(x(at.col))}` });
    });
    const above = Math.max(g.H, reviewers.length ? g.sideBottom : 0), bus = n1(above + (g.row2 - above) / 2);
    const live = new Set(flowing.split(","));
    for (let k = 0; k <= workers.length; k++) {
      const { col, top } = g.work(k), cx = n1(x(col) + nw / 2);
      // a second row is reached through the gap beside its column, so no wire runs over a node
      const side = n1(col === 0 ? nw + gap / 2 : x(col) - gap / 2);
      const d = top === g.row2 ? `M${piCx} ${g.H}V${bus}H${cx}V${top}` : `M${piCx} ${g.H}V${bus}H${side}V${top - (g.PITCH - g.H) / 2}H${cx}V${top}`;
      const ghost = k === workers.length;
      wires.push({ cls: ghost ? "dash" : "", d });
      if (!ghost && live.has(workers[k].id)) wires.push({ cls: "flow", d });
    }
  }

  return (
    <div className={`org${dense ? " dense" : ""}`} ref={box} style={{ height: g.height }}>
      <svg className="wires" aria-hidden="true">{wires.map((p, i) => <path key={i} className={p.cls || undefined} d={p.d} />)}</svg>
      {pi && node(pi, g.pi)}
      {reviewers.map((r, i) => node(r, g.rev(i)))}
      <button className="node ghost" style={{ left: `${g.addRev.col * COL}%`, top: g.addRev.top, height: g.addRevH }} onClick={() => onAdd("reviewer")}
              data-tip="复核和 PI 平级：独立核对方案、代码和结论，只读">
        <div><I.plus />加复核</div>
      </button>
      {workers.map((r, k) => node(r, g.work(k)))}
      <button className="node ghost" style={{ left: `${g.addWork.col * COL}%`, top: g.addWork.top, height: g.addWorkH }} onClick={() => onAdd("worker")}
              data-tip="执行岗位由 PI 派活、做完交回验收">
        <div><I.plus />加执行</div>
      </button>
    </div>
  );
});

// ------------------------------------------------------------------ feed

const VERB: Record<string, string> = {
  ask: "问", reply: "答", assign: "派任务", task_done: "交回任务", tell: "留言", report: "上报", note: "记下决定", user: "你的指示",
  run: "开始后台运行", run_done: "后台运行结束", run_stop: "停止后台运行", accept: "验收通过", reject: "验收退回",
  direct: "直接调用（没经过 lab）", direct_reply: "答（直接调用）",
};
/** The everyday back-and-forth, folded away unless you ask for all of it: what is left is what concerns you
 *  (your instructions, reports to you, results handed back, verdicts, finished runs, decisions). */
const DAILY = new Set<string>(["ask", "reply", "assign", "tell", "run", "run_stop", "direct", "direct_reply"]);
const FEED_MAX = 150;

const FeedRow = memo(function FeedRow({ r, fresh }: { r: LabRow; fresh: boolean }) {
  const [open, setOpen] = useState(false);
  const [long, setLong] = useState(false);
  const txt = useRef<HTMLSpanElement>(null);
  useLayoutEffect(() => { // folded to three lines: is there more?
    const el = txt.current;
    if (el && !open) setLong(el.scrollHeight > el.clientHeight + 1);
  }, [r.text, open]);
  if (r.kind === "system") return <div className={`ev-sys${fresh ? " in" : ""}`}>{r.text} · <span className="num">{clock(r.ts)}</span></div>;
  const who = r.kind === "user" ? "你" : r.from;
  const you = who === "你" || r.via === "terminal";  // an instruction of yours, or a verdict you gave (core/labs.py accept, reject)
  const verb = `${r.via === "terminal" ? "你在终端里的指示" : VERB[r.kind] ?? r.kind}${r.task ? ` #${r.task}` : ""}${r.run ? ` #${r.run}` : ""}`;
  const to = r.to && <> <span className="tgt">→ {r.to}</span></>;
  return (
    <div className={`ev${you ? " you" : ""}${r.kind === "report" ? " up" : ""}${fresh ? " in" : ""}`}>
      <div className="ev-h">
        <span className="b">⏺</span>
        {/* a run that ended has nobody behind it: what happened is the headline */}
        <span>{who ? <><b>{who}</b>{to} <span className="vb">· {verb}</span></> : <><b>{verb}</b>{to}</>}</span>
        <span className="t num">{clock(r.ts)}</span>
      </div>
      <div className="out">
        <span className="elbow">⎿</span>
        <span ref={txt} className={`txt${open ? " open" : ""}${long ? " more" : ""}`} data-tip={long ? (open ? "点一下收起" : "点一下看全文") : undefined}
              onClick={() => { if (!window.getSelection()?.toString()) setOpen(!open); /* selecting text to copy is not a click */ }}>
          {r.text}
        </span>
      </div>
    </div>
  );
});

/** Every exchange between the roles, newest first. */
function Feed({ rows, all, onAll }: { rows: LabRow[]; all: boolean; onAll: () => void }) {
  const since = useRef(Date.now() / 1000);  // what arrives while you look comes in with a little motion
  const list = useMemo(() => {
    const seen = new Map<string, number>();
    return rows.map((r) => {
      const base = `${r.ts}:${r.kind}:${r.from ?? ""}:${r.task ?? r.run ?? ""}`, n = seen.get(base) ?? 0;
      seen.set(base, n + 1);
      return { r, key: n ? `${base}:${n}` : base, daily: DAILY.has(r.kind) };
    }).reverse();
  }, [rows]);
  if (!rows.length) return <div className="lab-empty">岗位之间的每一次沟通都会记在这里。</div>;
  const mine = all ? list : list.filter((x) => !x.daily), hidden = list.length - mine.length;
  return (
    <>
      {mine.slice(0, FEED_MAX).map(({ r, key }) => <FeedRow key={key} r={r} fresh={r.ts > since.current} />)}
      {!mine.length && <div className="lab-empty">还没有需要你留意的动态。</div>}
      {mine.length > FEED_MAX && <div className="ev-sys">更早的 {mine.length - FEED_MAX} 条没有显示</div>}
      {hidden > 0 && <button className="evmore" onClick={onAll}>还有 {hidden} 条日常动态（派任务、问答、开始运行）</button>}
    </>
  );
}

// ------------------------------------------------------------------ task board

/** Let the user compare evidence without losing the member or issue filter. */
function TaskNotes({ t }: { t: Task }) {
  const link = t.transferred_to ?? t.transferred_from ?? t.possible_successor ?? t.similar_receipt;
  const other = useStore((s) => link ? s.labTasks[s.view]?.find((row) => row.id === link) : undefined);
  const history = t.archived ?? t.transferred ?? t.paused;
  const reason = t.archive_reason || t.transfer_reason || t.pause_reason;
  const label = t.transferred_to ? "已转派至" : t.transferred_from ? "转派自" : t.possible_successor ? "可能的接手任务" : "相同回执";
  return (
    <>
      {t.stale_since && <div className="task-advice">本机没有查到当前活动。请先核实远程实验是否仍在运行，再决定暂停、转派或归档。</div>}
      {t.dispatch_block && <div className="task-advice">{t.dispatch_block}，暂停向该成员派发新任务。</div>}
      {t.receipt_checked && <div>已与 #{t.receipt_peer} 核对回执 · {clock(t.receipt_checked)} {t.receipt_note}</div>}
      {t.similar_receipt && <div className="task-advice">同一成员几乎同时交回了相同内容，请对照实际成果核实回执归属。</div>}
      {history && <div>{clock(history)} · {STATUS[t.status]}{reason && ` · ${reason}`}</div>}
      {t.handed_over && <div>原派发人 · {t.original_by_label}，{clock(t.handed_over)} 起由 PI 跟进</div>}
      {t.handoff && <div>交接说明 · {t.handoff}</div>}
      {other && <details className="task-related">
        <summary>{label} #{other.id} · {other.owner} · {other.unverified ? "未核实回执" : STATUS[other.status]} · {other.title}</summary>
        <div className="pre">{other.detail || other.title}</div>
        {t.possible_successor && other.similar_receipt && <div className="task-advice">接手任务与 #{other.similar_receipt} 的回执相同，请核对后再归档。</div>}
        {other.result && <div className="card res pre">{other.result}</div>}
        <button onClick={() => act.focusTasks({ id: other.id })}>打开任务 #{other.id} →</button>
      </details>}
    </>
  );
}

type TaskRowProps = { lab: string; t: Task; owner: Role | undefined; open: boolean; onToggle: (id: number) => void; onManage: (t: Task) => void };

/** One task. The board is fetched anew whenever a role's state moves, so a row is compared by what its task says,
 *  not by the object: a row that reads the same is left alone. */
const TaskRow = memo(function TaskRow({ lab, t, owner, open, onToggle, onManage }: TaskRowProps) {
  const [rejecting, setRejecting] = useState(false);
  const [why, setWhy] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const who = owner?.title ?? (t.owner_title ? `${t.owner_title}（已移出）` : t.owner);
  const review = t.status === "review";
  const verdict = async (v: "accept" | "reject" | "resend") => {
    if (busy || (v === "reject" && !why.trim())) return;  // sending something back needs a reason (core/labs.py reject)
    setBusy(true);
    setErr("");
    try {
      await api.taskVerdict(lab, t.id, v, v === "reject" ? why.trim() : "");
      setRejecting(false);
      setWhy("");
    } catch (e) {
      setErr(errorText(e));
    } finally {
      setBusy(false);
    }
  };
  const done = boardStatus(t) === "done";
  const kind = t.unverified ? "rev" : done ? "done" : t.status === "doing" ? "doing" : review ? "rev"
    : t.status === "failed" || t.status === "cancelled" ? `bad ${t.status}` : "";
  // an open task says what it waits for (core/labs.py tasks_view); the box already says where it stands
  const note = t.unverified ? "未核实回执" : t.stale_since ? `疑似停滞 · 已派出 ${daysSince(t.stale_since)}`
    : t.review_due ? `待验收 ${daysSince(t.finished ?? t.created)}`
    : t.status === "paused" ? t.pause_reason === "额度不足" ? "已暂停 · 额度不足" : "已暂停"
    : t.interrupted ? "已中断" : (t.status === "doing" || review ? t.waiting : undefined) ?? STATUS[t.status] ?? t.status;
  return (
    <div className={`task-card${open ? " expanded" : ""}`} id={`task-${t.id}`}>
      <div className={`tk${done ? " isdone" : ""}`} onClick={() => onToggle(t.id)}>
        <span className={`box ${kind}`} data-tip={t.unverified ? note : STATUS[t.status] ?? t.status}>{done ? <I.check /> : kind.startsWith("bad") ? <I.x /> : null}</span>
        <span className="id num">#{t.id}</span><button className="tt" aria-expanded={open} title={t.title}>{t.title}</button>
        <span className="rr">
          <span className="who">{owner && <Tile provider={owner.provider} />}<span className="nm" title={who}>{who}</span>{owner && owner.kind !== "pi" && <span className="member-id mono">{owner.id}</span>}</span>
          <span className={t.waiting === "等你批准" || flagged(t) ? "amber" : t.status === "failed" ? "bad" : undefined}>{note}</span>
          {t.dispatch_block && !review && !t.activity && <span className="task-clue">{t.dispatch_block}</span>}
          {t.possible_successor && <span className="task-clue">可能已由 #{t.possible_successor} 接手</span>}
          {t.similar_receipt && <span className="task-clue">回执待核对</span>}
          {t.reminded && review && <span className="task-clue">已提醒 PI</span>}
          {t.revision && (!t.activity || review || open) && <button className="btn manage" disabled={busy} aria-haspopup="dialog"
            onClick={(e) => { e.stopPropagation(); onManage(t); }}>{t.similar_receipt ? "核对回执" : "整理任务"}</button>}
          {t.interrupted && owner && (
            <button className="btn pri" disabled={busy} onClick={(e) => { e.stopPropagation(); verdict("resend"); }}>重新派发</button>
          )}
          {review && (
            <span className="verdicts" onClick={(e) => e.stopPropagation()}>
              <button className="btn" disabled={busy} onClick={() => setRejecting(true)}>退回</button>
              {!t.unverified && <button className="btn pri" disabled={busy} onClick={() => verdict("accept")}><I.check />验收通过</button>}
            </span>
          )}
        </span>
      </div>
      {(open || (review && rejecting) || err) && (
        <div className="tk-d">
          {review && rejecting && (
            <div className="why">
              <input autoFocus value={why} onChange={(e) => setWhy(e.target.value)} placeholder={`退回的原因（会转给 ${who}）`}
                     onKeyDown={(e) => { if (e.key === "Enter" && !e.nativeEvent.isComposing) verdict("reject"); else if (e.key === "Escape") setRejecting(false); }} />
              <button className="btn" onClick={() => setRejecting(false)}>取消</button>
              <button className="btn pri" disabled={busy || !why.trim()} onClick={() => verdict("reject")}>退回重做</button>
            </div>
          )}
          {err && <div className="err">{err}</div>}
          {open && (
            <>
              <TaskNotes t={t} />
              {t.unverified && <div className="card receipt-warning">
                <b>无法核实 {t.owner} 的交付记录</b>
                <div>任务板和岗位回执未能对应。下方保留原记录，可能来自手工登记、记录缺失或后续修改。请查看成员对话和实际文件。</div>
              </div>}
              {t.detail && t.detail !== t.title && <div className="pre">{t.detail}</div>}
              {t.criteria && <div className="card"><small>验收标准</small><div className="pre">{t.criteria}</div></div>}
              {t.result && <div className="card res pre">{t.result}</div>}
              {t.verdict && <div>{t.unverified ? "原记录意见" : done ? `验收意见（${t.accepted_by}）` : "上次退回的原因"}：{t.verdict}</div>}
              {t.unverified ? <div className="meta">登记时间 · {clock(t.created)} · 登记岗位 {t.owner}</div> : <div className="meta">
                {t.original_by_label ?? t.by_label} 派的 · {clock(t.created)}{t.finished ? ` · ${clock(t.finished)} 交回` : ""}{t.rejected ? ` · 退回过 ${t.rejected} 次` : ""}{t.accepted_by ? ` · ${t.accepted_by}验收通过` : ""}
              </div>}
              {owner && <button className="open-assignee" onClick={() => act.pick(owner.key)}>查看 {owner.id} 的对话 →</button>}
            </>
          )}
        </div>
      )}
    </div>
  );
}, (a: TaskRowProps, b: TaskRowProps) => a.lab === b.lab && a.open === b.open && a.owner === b.owner && a.onToggle === b.onToggle && shallow(a.t, b.t));

function TaskList({ lab, tasks, focus, onRemove }: {
  lab: Lab; tasks: Task[]; focus: TaskFocus | null; onRemove: (id: string) => void;
}) {
  const member = lab.roles.find((r) => r.id === focus?.pendingFor);
  const [managing, manage] = useState<Task | null>(null);
  const [result, setResult] = useState<{ text: string; id?: number } | null>(null);
  const [open, setOpen] = useState<number | null>(focus?.id ?? null);
  const [filter, setFilter] = useState<ReturnType<typeof boardStatus> | "all">(focus?.review ? "review" : "all");
  const toggle = useCallback((id: number) => setOpen((cur) => cur === id ? null : id), []);
  // A search can land on this very board, even on the same task a second time.
  const found = focus?.id != null && tasks.some((t) => t.id === focus.id);
  useEffect(() => {
    if (!focus) return;
    setResult(null);
    setFilter(focus.review ? "review" : "all");
    setOpen(focus.id ?? null);
    if (!found && !focus.pendingFor) return;
    const frame = requestAnimationFrame(() => {
      const target = document.querySelector<HTMLElement>(found ? `#task-${focus.id} .tt` : ".pending-header");
      target?.focus({ preventScroll: true });
      target?.scrollIntoView({ block: "center" });
    });
    return () => cancelAnimationFrame(frame);
  }, [focus, found]);
  if (!tasks.length) return <div className="lab-empty">{member ? "正在读取任务…" : "还没有任务。PI 或秘书正式派单后，任务和回执会出现在这里。"}</div>;
  const issue = focus?.issue;
  const shown = member ? pendingFor(tasks, member) : tasks.filter((t) => issue ? flagged(t, issue) : filter === "all" || boardStatus(t) === filter);
  const filters: (typeof filter)[] = ["all", "review", "doing", "paused", "unverified", "done", "failed", "todo", "cancelled", "transferred", "archived"];
  return (
    <>
      {managing && <ManageTask lab={lab} task={managing} tasks={tasks} onClose={() => manage(null)}
                               onDone={(text, id) => setResult({ text, id })} />}
      {issue ? <div className="pending-header">
        <b>秘书简报 · {issues[issue]}</b><span>共 {shown.length} 项</span>
        <button className="clear-scope" onClick={() => act.focusTasks({})}>查看全部任务<I.x /></button>
      </div> : member ? <PendingHeader role={member} count={shown.length} onContinue={() => onRemove(member.id)} /> : (
        <div className="task-filters" role="group" aria-label="筛选任务">
          {filters.map((f) => {
            const n = f === "all" ? tasks.length : tasks.filter((t) => boardStatus(t) === f).length;
            if (!n && filter !== f) return null;
            return <button key={f} aria-pressed={filter === f} onClick={() => setFilter(f)}>
              {f === "all" ? "全部" : f === "unverified" ? "未核实" : f === "done" ? "已完成" : f === "failed" ? "中断或失败" : STATUS[f]} {n}
            </button>;
          })}
          <span>点击标题查看结果与验收标准</span>
        </div>
      )}
      {result && <div className="manage-result" role="status"><I.check />{result.text}
        {result.id && <button onClick={() => act.focusTasks({ id: result.id })}>查看新任务</button>}
        <button className="ib" aria-label="关闭提示" onClick={() => setResult(null)}><I.x /></button>
      </div>}
      {!member && !shown.length && <div className="lab-empty">这里没有更多任务了。<button onClick={() => issue ? act.focusTasks({}) : setFilter("all")}>查看全部</button></div>}
      {shown.reverse().map((t) => (
        <TaskRow key={t.id} lab={lab.id} t={t} owner={lab.roles.find((r) => r.id === t.owner)} open={open === t.id} onToggle={toggle} onManage={manage} />
      ))}
    </>
  );
}

// ------------------------------------------------------------------ background runs

const RUN_STATUS: Record<string, string> = { running: "运行中", done: "完成", failed: "失败", stopped: "已停止", lost: "状态不明" };

function took(r: Run): string {
  const s = Math.max(0, (r.finished ?? Date.now() / 1000) - r.started);
  const m = Math.floor(s / 60);
  return m >= 60 ? `${Math.floor(m / 60)} 小时 ${m % 60} 分` : m ? `${m} 分` : `${Math.floor(s)} 秒`;
}

/** Long jobs started with `lab run`: they outlive the turn that started them, and the APP. One that is running is
 *  open when you come, with the end of its log following along. */
function RunList({ lab, runs }: { lab: string; runs: Run[] }) {
  const [open, setOpen] = useState<number | null>(null);
  const [log, setLog] = useState("");
  const touched = useRef(false);
  const logBox = useRef<HTMLPreElement>(null);
  const shown = runs.find((r) => r.id === open);
  const live = shown?.status === "running";
  useEffect(() => {
    if (touched.current || open !== null) return;
    const running = runs.find((r) => r.status === "running");
    if (running) setOpen(running.id);
  }, [runs, open]);
  useEffect(() => { // newest output in view, like `tail -f`
    const el = logBox.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [log]);
  useEffect(() => setLog(""), [lab, open]);
  useEffect(() => {
    if (open === null) return;
    let gone = false;  // another run was opened meanwhile: this answer is not its log
    const load = () => api.runLog(lab, open, 200).then((r) => { if (!gone) setLog(r.text); }).catch(() => {});
    load();
    const t = live ? setInterval(load, 3000) : undefined;
    return () => { gone = true; clearInterval(t); };
  }, [lab, open, live]);
  if (!runs.length) {
    return <div className="lab-empty">还没有后台运行。<br />岗位用 lab run 启动的训练、评测会出现在这里，关掉 APP 也会继续跑。</div>;
  }
  const toggle = (id: number) => { touched.current = true; setOpen(open === id ? null : id); };
  return (
    <>
      {runs.map((r) => (
        <div key={r.id} className="run">
          <div className="run-h" onClick={() => toggle(r.id)}>
            {r.status === "running" ? <Glyph /> : <span className="mark">⏺</span>}
            <b>#{r.id}</b>{r.name !== r.command.split(/\s+/)[0] && <span className="rn">{r.name}</span>}<code>{r.command}</code>
            <span className="st">{r.by_label.split(" · ").pop()}</span>
            {r.status === "running" ? <Timer since={r.started} />
              : <span className={`st ${r.status}`}>{RUN_STATUS[r.status] ?? r.status}{r.status === "failed" && r.exit_code != null ? `（退出码 ${r.exit_code}）` : ""} · {took(r)}</span>}
          </div>
          {open === r.id && (
            <>
              <div className="run-m">
                <code>{r.command}</code>
                {r.by_label} 启动 · {clock(r.started)}{r.finished ? ` · ${clock(r.finished)} 结束` : ""} · 进程 {r.pid} · {short(r.cwd)}
              </div>
              <pre ref={logBox} className="log full">{log || "（还没有输出）"}</pre>
              {r.status === "running" && (
                <div className="run-b">
                  <button className="btn danger" onClick={() => { if (confirm(`停止运行 #${r.id}（${r.name}）？`)) api.stopRun(lab, r.id).catch((e) => alert(errorText(e))); }}>
                    <I.stop />停止运行
                  </button>
                </div>
              )}
            </>
          )}
        </div>
      ))}
    </>
  );
}

// ------------------------------------------------------------------ the page

type Tab = "feed" | "tasks" | "runs";

/** The page of one lab (or of a robot's keeper). The column, its top bar and the scrolling are the caller's.
 *  Another lab is another page: its tab, its open rows and its dialogs start afresh. */
export function LabView({ labId, onDeviceTerminal }: { labId: string; onDeviceTerminal?: () => void }) {
  return <LabPage key={labId} labId={labId} onDeviceTerminal={onDeviceTerminal} />;
}

function LabPage({ labId, onDeviceTerminal }: { labId: string; onDeviceTerminal?: () => void }) {
  const lab = useStore((s) => s.labs.find((l) => l.id === labId));
  const catalog = useStore((s) => s.catalog);
  const rows: LabRow[] = useStore((s) => s.labRows[labId] ?? NONE);
  const tasks: Task[] = useStore((s) => s.labTasks[labId] ?? NONE);
  const runs: Run[] = useStore((s) => s.labRuns[labId] ?? NONE);
  const robotId = lab?.kind === "robot" ? lab.robot ?? null : null;
  const device = useStore((s) => (robotId ? s.resources.find((r) => r.id === robotId) : undefined));
  const resources: Resource[] = useStore((s) => (robotId ? s.resources : NONE));
  const working = useStore((s) => !!lab && lab.roles.some((r) => moodOf(s, r.key, r.state) === "work"));
  const [adding, setAdding] = useState<"worker" | "reviewer" | null>(null);
  const [protecting, setProtecting] = useState(false);
  const focus = useStore((s) => s.taskFocus);
  const [tab, setTab] = useState<Tab>(focus ? "tasks" : "feed");
  const [chart, setChart] = useState(false);
  useEffect(() => { if (focus) { setTab("tasks"); setChart(false); } }, [focus]);
  const [feedAll, setFeedAll] = useState(false);
  const [replacing, setReplacing] = useState<Role | null>(null);
  const [editing, setEditing] = useState<Role | null>(null);
  const [removing, setRemoving] = useState<string | null>(null);
  const member = lab?.roles.find((r) => r.id === removing);
  const [suspending, setSuspending] = useState<string | null>(null);
  const changing = lab?.roles.find((r) => r.id === suspending);
  const [menu, setMenu] = useState<HTMLElement | null>(null);

  const onAct = useCallback((what: NodeAct, r: Role) => {
    if (what === "edit") return setEditing(r);
    if (what === "rotate") return setReplacing(r);
    if (what === "suspend") return setSuspending(r.id);
    setRemoving(r.id);
  }, []);

  if (!lab) return null;
  const pi = lab.roles.find((r) => r.kind === "pi");
  const robot = lab.kind === "robot";
  const running = runs.filter((r) => r.status === "running").length;
  const pending = tasks.filter(isOpen).length;
  const tabs: [Tab, string][] = [
    ["feed", "动态"],
    ["tasks", `任务${pending ? ` · ${pending} 未结` : ""}`],
    ["runs", `后台运行${running ? ` · ${running} 个进行中` : runs.length ? ` · ${runs.length}` : ""}`],
  ];
  const pickMenu = (fn: () => void) => () => { setMenu(null); fn(); };

  return (
    <>
      <div className="lab-title">
        <h2>{lab.name}</h2>
        {robot && <span className="tag">机器人</span>}
        {(working || running > 0) && <span className="pill"><Glyph />{working ? "在干活" : "后台运行中"}</span>}
        <span className="spacer" />
        <button className="btn" onClick={() => setProtecting(true)} data-tip="设成只读的文件夹（原始数据等），任何程序都改不了、删不掉">
          <I.lock />{lab.protected?.length ? `${lab.protected.length} 个受保护的文件夹` : "保护文件夹"}
        </button>
        <button className="ib" data-tip="更多" onClick={(e) => setMenu(menu ? null : e.currentTarget)}><I.more /></button>
      </div>
      <div className="lab-sub">
        <span className="mono" data-tip={lab.path}>{robot ? "开发目录 " : ""}{short(lab.path)}</span><span>·</span>
        <span style={{ whiteSpace: "nowrap" }}>{lab.roles.length} 位成员</span>
        {tab === "tasks" && <button className="org-toggle" aria-expanded={chart} onClick={() => setChart(!chart)}>
          {chart ? "收起组织图" : "展开组织图"}<I.chev />
        </button>}
      </div>

      {device && <div className="lab-device"><DevicePanel r={device} all={resources} catalog={catalog} onTerminal={onDeviceTerminal} /></div>}

      {(tab !== "tasks" || chart) && <Org lab={lab} catalog={catalog} onAct={onAct} onAdd={setAdding} />}

      <div className="tabs" id="ltabs">
        {tabs.map(([id, label]) => <button key={id} className={tab === id ? "on" : ""} onClick={() => setTab(id)}>{label}</button>)}
        <TabMark className="ind" dep={`${tab}|${tabs.map((t) => t[1]).join("|")}`} />
        <div className="fseg" style={tab === "feed" ? undefined : { visibility: "hidden" }}>
          <button className={feedAll ? "" : "on"} onClick={() => setFeedAll(false)} data-tip="和你有关的：你的指示、上报、交回的结果、验收、跑完的任务">重要</button>
          <button className={feedAll ? "on" : ""} onClick={() => setFeedAll(true)}>全部</button>
        </div>
      </div>
      <div id="ltab" className="view-in" key={tab}>
        {tab === "tasks" ? <TaskList lab={lab} tasks={tasks} focus={focus} onRemove={setRemoving} />
          : tab === "runs" ? <RunList lab={lab.id} runs={runs} />
          : <Feed rows={rows} all={feedAll} onAll={() => setFeedAll(true)} />}
      </div>

      {menu && (
        <Pop anchor={menu} onClose={() => setMenu(null)} className="menu">
          {pi && <button onClick={pickMenu(() => setEditing(pi))}>改 {robot ? "负责人" : "PI"} 的名称和职责<small>写进它的岗位说明，下一轮开始照新的做</small></button>}
          {pi && <button onClick={pickMenu(() => setReplacing(pi))}>给 {robot ? "负责人" : "PI"} 换一位新人<small>现在这位先写交接，记录保留</small></button>}
          {pi && <hr />}
          <button onClick={pickMenu(() => setAdding("reviewer"))}>加复核<small>和 PI 平级，只读，只给意见</small></button>
          <button onClick={pickMenu(() => setAdding("worker"))}>加执行<small>PI 派活，做完交回验收</small></button>
          <hr />
          <button onClick={pickMenu(() => setProtecting(true))}>保护文件夹…<small>原始数据设成只读，谁也改不了</small></button>
        </Pop>
      )}
      {adding && <AddRoleModal lab={lab} catalog={catalog} initialKind={adding} onClose={() => setAdding(null)} />}
      {protecting && <ProtectModal lab={lab} onClose={() => setProtecting(false)} />}
      {editing && <EditRoleModal lab={lab} role={editing} onClose={() => setEditing(null)} />}
      {member && <MemberRemoval lab={lab} role={member} tasks={tasks} onClose={() => setRemoving(null)}
                                onSuspend={() => { setRemoving(null); setSuspending(member.id); }} />}
      {changing && <SuspensionDialog lab={lab} role={changing} onClose={() => setSuspending(null)} />}
      {replacing && <NewPersonModal sessionKey={replacing.key} who={`${lab.name} · ${replacing.title}`}
                                    n={(replacing.past_sessions?.length ?? 0) + 1} onClose={() => setReplacing(null)} />}
    </>
  );
}
