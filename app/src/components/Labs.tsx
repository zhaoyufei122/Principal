import { useEffect, useRef, useState } from "react";
import { api, errorText } from "../api";
import type { Catalog, Lab, LabRow, Resource, Role, Run, Task } from "../types";
import { clock, externalBy, VENDOR_ICON } from "../util";
import { LockIcon, PencilIcon, PlusIcon, RefreshIcon, XIcon } from "./icons";
import { ProviderIcon } from "./Sidebar";
import { NewPersonModal } from "./NewPerson";
import { DevicePanel } from "./Robots";
import { BrainPicker, Button, Field, inputCls, Modal, type Brain } from "./ui";

const KIND: Record<string, string> = { pi: "PI", worker: "执行", reviewer: "复核" };

function modelLabel(catalog: Catalog, r: { provider: string; model: string }) {
  return catalog[r.provider]?.models.find((m) => m.id === r.model)?.name ?? r.model;
}

const short = (p: string) => p.replace(/^\/home\/[^/]+/, "~");
const CLI_NAME: Record<string, string> = { claude: "Claude Code", deepseek: "Claude Code", codex: "Codex", kimi: "Kimi", agy: "Antigravity" };

// ------------------------------------------------------------------ HQ grid

export function LabCard({ lab, catalog, onOpen }: { lab: Lab; catalog: Catalog; onOpen: () => void }) {
  const pi = lab.roles.find((r) => r.kind === "pi");
  const working = lab.roles.filter((r) => r.state === "working" || r.state === "external").length;
  return (
    <button onClick={onOpen}
            className="flex h-32 w-full min-w-0 flex-col justify-between rounded-2xl border border-line bg-panel p-4 text-left shadow-card transition hover:-translate-y-0.5 hover:border-accent/40">
      <div className="w-full min-w-0">
        <div className="flex items-center justify-between gap-2">
          <span className="truncate text-[14.5px] font-semibold">{lab.name}</span>
          {working > 0 && <span className="h-2 w-2 shrink-0 animate-pulse rounded-full bg-accent" title={`${working} 位在工作`} />}
        </div>
        <div className="mt-0.5 truncate text-[11px] text-muted">{short(lab.path)}</div>
      </div>
      <div className="flex items-end justify-between">
        <div className="flex -space-x-1.5">
          {lab.roles.map((r) => (
            <div key={r.id} title={`${r.title} · ${modelLabel(catalog, r)}`} className="rounded-[10px] ring-2 ring-panel">
              <ProviderIcon provider={VENDOR_ICON[r.provider] ?? r.provider} size="sm" />
            </div>
          ))}
        </div>
        <div className="text-right text-[11px] leading-4 text-muted">
          {pi && <div>PI · {modelLabel(catalog, pi)}</div>}
          <div>{lab.open_tasks > 0 ? `${lab.open_tasks} 个任务进行中` : `${lab.roles.length} 个岗位`}</div>
        </div>
      </div>
    </button>
  );
}

const TEMPLATES = [
  { id: "solo", name: "只有 PI", desc: "先让 PI 一个人干，之后随时加人" },
  { id: "lead_review", name: "主导 + 复核", desc: "PI 干活，复核员只读、只给意见（SmolVLA 的做法）" },
  { id: "lead_split", name: "主导 + 分工", desc: "PI 拆任务，两位执行员各做一块（DOA 的做法）" },
];

export function CreateLabModal({ catalog, onClose, onCreated }: { catalog: Catalog; onClose: () => void; onCreated: (l: Lab) => void }) {
  const [mode, setMode] = useState<"new" | "import">("new");
  const [name, setName] = useState("");
  const [path, setPath] = useState("");
  const [template, setTemplate] = useState("lead_review");
  const [pi, setPi] = useState<Brain>({ provider: "claude", model: "claude-opus-5-5", effort: "max" });
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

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
        <Field label="项目文件夹" hint="以前就是实验室的文件夹会原样恢复，成员都在，下面的岗位和 PI 不用选">
          <div className="flex gap-2">
            <input className={inputCls} value={path} onChange={(e) => setPath(e.target.value)} placeholder="~/projects/my-robot-project" />
            <Button onClick={pick}>选择…</Button>
          </div>
        </Field>
      )}
      <Field label="名字" hint={mode === "new" ? `会在 ~/Desktop/${name || "名字"} 新建文件夹` : undefined}>
        <input className={inputCls} value={name} onChange={(e) => setName(e.target.value)} placeholder="SmolVLA" autoFocus />
      </Field>
      <Field label="一开始的岗位">
        <div className="space-y-1.5">
          {TEMPLATES.map((t) => (
            <button key={t.id} onClick={() => setTemplate(t.id)}
                    className={`block w-full rounded-lg px-3 py-2 text-left ring-1 ${template === t.id ? "bg-accent-soft ring-accent/50" : "ring-line hover:bg-sunken"}`}>
              <div className="text-[13px] font-medium">{t.name}</div>
              <div className="text-[11.5px] text-muted">{t.desc}</div>
            </button>
          ))}
        </div>
      </Field>
      <Field label="PI 用谁" hint="之后可以随时换">
        <BrainPicker catalog={catalog} value={pi} onChange={setPi} />
      </Field>
      {err && <div className="rounded-lg bg-critical/10 px-3 py-2 text-[12px] text-critical">{err}</div>}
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
      {err && <div className="rounded-lg bg-critical/10 px-3 py-2 text-[12px] text-critical">{err}</div>}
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

// ------------------------------------------------------------------ lab view

function RoleCard({ role, catalog, selected, activity, titleOf, onSelect, onEdit, onRotate, onRemove }: {
  role: Role; catalog: Catalog; selected: boolean; activity: string | null; titleOf: (key: string) => string;
  onSelect: () => void; onEdit: () => void; onRotate: () => void; onRemove?: () => void;
}) {
  const working = role.state === "working";
  const external = role.state === "external";
  const by = externalBy(role.by, titleOf);
  const yours = external && by.yours; // amber only when it is you at the terminal
  return (
    <div onClick={onSelect}
         className={`group relative w-[210px] cursor-pointer rounded-2xl border bg-panel p-3.5 shadow-card transition ${selected ? "border-accent ring-2 ring-accent/30" : "border-line hover:border-accent/40"}`}>
      <div className="flex items-center gap-2.5">
        <div className="relative">
          <ProviderIcon provider={VENDOR_ICON[role.provider] ?? role.provider} />
          {(working || external) && <span className={`absolute -right-0.5 -top-0.5 h-2.5 w-2.5 animate-pulse rounded-full ring-2 ring-panel ${yours ? "bg-human" : "bg-accent"}`} />}
        </div>
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-1.5">
            <span className="truncate text-[13.5px] font-semibold">{role.title}</span>
            {role.kind !== "pi" && <span className="shrink-0 rounded bg-sunken px-1 text-[10px] text-ink2">{KIND[role.kind]}</span>}
          </div>
          <div className="truncate text-[11px] text-muted">{modelLabel(catalog, role)} · {role.effort}</div>
        </div>
      </div>
      <div className="mt-2 truncate text-[11.5px] text-ink2" title={role.duty}>
        {working ? <span className="text-accent">{activity ?? "工作中…"}</span>
          : external ? <span className={yours ? "text-human" : "text-accent"}>{by.text}</span>
          : role.duty || <button onClick={(e) => { e.stopPropagation(); onEdit(); }} className="text-muted hover:text-accent">还没写职责 · 点这里写</button>}
      </div>
      <div className="absolute right-2 top-2 hidden gap-0.5 rounded-lg bg-panel p-0.5 shadow-sm ring-1 ring-line group-hover:flex">
        <button title="改名称和职责" onClick={(e) => { e.stopPropagation(); onEdit(); }}
                className="rounded-md p-1 text-muted hover:bg-sunken hover:text-ink"><PencilIcon className="h-3.5 w-3.5" /></button>
        <button title="换一位新人（现在这位先写交接，记录保留）" onClick={(e) => { e.stopPropagation(); onRotate(); }}
                className="rounded-md p-1 text-muted hover:bg-sunken hover:text-ink"><RefreshIcon className="h-3.5 w-3.5" /></button>
        {onRemove && (
          <button title="移出实验室" onClick={(e) => { e.stopPropagation(); onRemove(); }}
                  className="rounded-md p-1 text-muted hover:bg-critical/10 hover:text-critical"><XIcon className="h-3.5 w-3.5" /></button>
        )}
      </div>
    </div>
  );
}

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
      {err && <div className="rounded-lg bg-critical/10 px-3 py-2 text-[12px] text-critical">{err}</div>}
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
  const first = (p: string) => catalog[p]?.models[0]?.id;
  const [brain, setBrain] = useState<Brain>(
    initialKind === "reviewer" && first("codex") ? { provider: "codex", model: first("codex")!, effort: "high" }
      : first("claude") ? { provider: "claude", model: "claude-sonnet-5-5", effort: "high" }
      : { provider: Object.keys(catalog)[0] ?? "claude", model: first(Object.keys(catalog)[0] ?? "claude") ?? "", effort: "high" });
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
      {err && <div className="rounded-lg bg-critical/10 px-3 py-2 text-[12px] text-critical">{err}</div>}
    </Modal>
  );
}

const STATUS: Record<string, [string, string]> = {
  todo: ["待办", "bg-sunken text-ink2"], doing: ["进行中", "bg-accent-soft text-accent"], review: ["待验收", "bg-serious/15 text-serious"],
  done: ["完成", "bg-good/15 text-good"], failed: ["失败", "bg-critical/10 text-critical"], cancelled: ["叫停", "bg-sunken text-muted"],
};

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
            <LockIcon className="h-3.5 w-3.5 shrink-0 text-muted" />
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

function TaskList({ lab, tasks }: { lab: string; tasks: Task[] }) {
  const [open, setOpen] = useState<number | null>(null);
  const verdict = async (t: Task, v: "accept" | "reject") => {
    const text = v === "reject" ? prompt(`退回任务 #${t.id} 的原因（会转给 ${t.owner}）：`) : "";
    if (text === null || (v === "reject" && !text.trim())) return;
    try { await api.taskVerdict(lab, t.id, v, text); } catch (e) { alert(errorText(e)); }
  };
  if (!tasks.length) return <div className="py-8 text-center text-[12.5px] text-muted">还没有任务。PI 用 lab assign 派任务后会出现在这里。</div>;
  return (
    <div className="divide-y divide-line">
      {[...tasks].reverse().map((t) => (
        <div key={t.id} className="cursor-pointer py-2.5" onClick={() => setOpen(open === t.id ? null : t.id)}>
          <div className="flex items-center gap-2 text-[12.5px]">
            <span className="w-7 shrink-0 text-muted">#{t.id}</span>
            <span className="min-w-0 flex-1 truncate">{t.title}</span>
            {t.waiting && <span className={`shrink-0 text-[11px] ${t.waiting === "等你批准" ? "text-human" : "text-muted"}`}>{t.waiting}</span>}
            <span className="shrink-0 text-[11px] text-muted">{t.owner}</span>
            <span className={`shrink-0 rounded px-1.5 py-px text-[10.5px] ${STATUS[t.status]?.[1]}`}>{STATUS[t.status]?.[0] ?? t.status}</span>
          </div>
          {open === t.id && (
            <div className="ml-9 mt-1.5 space-y-1.5 text-[12px] leading-5 text-ink2">
              <div className="whitespace-pre-wrap">{t.detail}</div>
              {t.criteria && (
                <div className="rounded-lg px-2.5 py-1.5 ring-1 ring-line">
                  <div className="text-[10.5px] text-muted">验收标准</div>
                  <div className="whitespace-pre-wrap">{t.criteria}</div>
                </div>
              )}
              {t.result && <div className="max-h-60 overflow-auto whitespace-pre-wrap rounded-lg bg-sunken px-2.5 py-1.5">{t.result}</div>}
              {t.verdict && <div className="text-[11.5px]">{t.status === "done" ? `验收意见（${t.accepted_by}）` : "上次退回的原因"}：{t.verdict}</div>}
              <div className="flex items-center gap-2 text-[10.5px] text-muted">
                <span>{t.by_label} 派的 · {clock(t.created)}{t.finished ? ` · ${clock(t.finished)} 交回` : ""}{t.rejected ? ` · 退回过 ${t.rejected} 次` : ""}{t.accepted_by ? ` · ${t.accepted_by}验收通过` : ""}</span>
                {t.status === "review" && (
                  <span className="ml-auto flex gap-1.5" onClick={(e) => e.stopPropagation()}>
                    <button onClick={() => verdict(t, "accept")} className="rounded-full bg-good/15 px-2.5 py-0.5 text-[11px] text-good hover:bg-good/25">通过</button>
                    <button onClick={() => verdict(t, "reject")} className="rounded-full px-2.5 py-0.5 text-[11px] text-critical ring-1 ring-critical/40 hover:bg-critical/10">退回</button>
                  </span>
                )}
              </div>
            </div>
          )}
        </div>
      ))}
    </div>
  );
}

const RUN_STATUS: Record<string, [string, string]> = {
  running: ["运行中", "bg-accent-soft text-accent"], done: ["完成", "bg-good/15 text-good"],
  failed: ["失败", "bg-critical/10 text-critical"], stopped: ["已停止", "bg-sunken text-muted"],
  lost: ["状态不明", "bg-serious/15 text-serious"],
};

function took(r: Run): string {
  const s = Math.max(0, (r.finished ?? Date.now() / 1000) - r.started);
  const m = Math.floor(s / 60);
  return m >= 60 ? `${Math.floor(m / 60)} 小时 ${m % 60} 分` : m ? `${m} 分` : `${Math.floor(s)} 秒`;
}

/** Long jobs started with `lab run`: they outlive the turn that started them, and the APP. */
function RunList({ lab, runs }: { lab: string; runs: Run[] }) {
  const [open, setOpen] = useState<number | null>(null);
  const [log, setLog] = useState("");
  const [, tick] = useState(0);
  const logBox = useRef<HTMLPreElement>(null);
  const shown = runs.find((r) => r.id === open);
  useEffect(() => { // newest output in view, like `tail -f`
    const el = logBox.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [log]);
  const live = shown?.status === "running";
  useEffect(() => { // durations of running jobs move on
    if (!runs.some((r) => r.status === "running")) return;
    const t = setInterval(() => tick((n) => n + 1), 10_000);
    return () => clearInterval(t);
  }, [runs]);
  useEffect(() => {
    if (open === null) return;
    const load = () => api.runLog(lab, open, 200).then((r) => setLog(r.text)).catch(() => setLog(""));
    load();
    if (!live) return;
    const t = setInterval(load, 3000);
    return () => clearInterval(t);
  }, [lab, open, live]);
  if (!runs.length) {
    return <div className="py-8 text-center text-[12.5px] leading-5 text-muted">还没有后台运行。<br />岗位用 lab run 启动的训练、评测会出现在这里，关掉 APP 也会继续跑。</div>;
  }
  return (
    <div className="divide-y divide-line">
      {runs.map((r) => (
        <div key={r.id} className="py-2.5">
          <div className="flex cursor-pointer items-center gap-2 text-[12.5px]" onClick={() => setOpen(open === r.id ? null : r.id)}>
            <span className="w-7 shrink-0 text-muted">#{r.id}</span>
            <span className="min-w-0 flex-1 truncate" title={r.command}>{r.name}</span>
            <span className="shrink-0 text-[11px] text-muted">{r.by_label.split(" · ").pop()} · {took(r)}</span>
            <span className={`flex shrink-0 items-center gap-1 rounded px-1.5 py-px text-[10.5px] ${RUN_STATUS[r.status]?.[1]}`}>
              {r.status === "running" && <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-accent" />}
              {RUN_STATUS[r.status]?.[0] ?? r.status}{r.status === "failed" && r.exit_code != null ? ` · ${r.exit_code}` : ""}
            </span>
          </div>
          {open === r.id && (
            <div className="ml-9 mt-1.5 space-y-1.5 text-[12px] leading-5 text-ink2">
              <div className="break-all font-mono text-[11.5px] text-ink">{r.command}</div>
              <div className="text-[10.5px] text-muted">
                {r.by_label} 启动 · {clock(r.started)}{r.finished ? ` · ${clock(r.finished)} 结束` : ""} · 进程 {r.pid} · {short(r.cwd)}
              </div>
              <pre ref={logBox} className="max-h-72 overflow-auto whitespace-pre-wrap rounded-lg bg-[#111318] px-2.5 py-2 font-mono text-[11px] leading-[1.5] text-[#e3e6eb]">{log || "（还没有输出）"}</pre>
              {r.status === "running" && (
                <button onClick={() => { if (confirm(`停止运行 #${r.id}（${r.name}）？`)) api.stopRun(lab, r.id).catch(() => {}); }}
                        className="rounded-full px-3 py-1 text-[11.5px] text-critical ring-1 ring-critical/40 hover:bg-critical/10">
                  停止
                </button>
              )}
            </div>
          )}
        </div>
      ))}
    </div>
  );
}

function Feed({ rows }: { rows: LabRow[] }) {
  const verb: Record<string, string> = { ask: "问", reply: "答", assign: "派任务", task_done: "交回任务", tell: "留言", report: "上报", note: "记下决定", user: "你的指示",
                                         run: "开始后台运行", run_done: "后台运行结束", run_stop: "停止后台运行", accept: "验收通过", reject: "验收退回",
                                         direct: "直接调用（没经过 lab）", direct_reply: "答（直接调用）" };
  if (!rows.length) return <div className="py-8 text-center text-[12.5px] text-muted">岗位之间的每一次沟通都会记在这里。</div>;
  return (
    <div className="space-y-2.5">
      {[...rows].reverse().slice(0, 150).map((r, i) => {
        const mine = r.kind === "user" || r.kind === "report"; // amber: things about you
        if (r.kind === "system") return <div key={i} className="text-center text-[11px] text-muted">{r.text} · {clock(r.ts)}</div>;
        return (
          <div key={i} className={`rounded-xl px-3 py-2 text-[12px] leading-5 ${mine ? "bg-human-soft ring-1 ring-human/25" : "bg-sunken/70"}`}>
            <div className="mb-0.5 flex items-center justify-between gap-2 text-[11px] text-muted">
              <span className="truncate">
                <b className="font-medium text-ink2">{r.kind === "user" ? "你" : r.from}</b>
                {r.to && <> → <b className="font-medium text-ink2">{r.to}</b></>} · {r.via === "terminal" ? "你在终端里的指示" : verb[r.kind] ?? r.kind}{r.task ? ` #${r.task}` : ""}{r.run ? ` #${r.run}` : ""}
              </span>
              <span className="shrink-0">{clock(r.ts)}</span>
            </div>
            <div className="line-clamp-3 whitespace-pre-wrap text-ink" title={r.text}>{r.text}</div>
          </div>
        );
      })}
    </div>
  );
}

export function LabView({ lab, catalog, target, activity, resources, rows, tasks, runs, onBack, onSelect, onDeviceTerminal }: {
  lab: Lab; catalog: Catalog; target: string; activity: Record<string, string | null>; resources: Resource[];
  rows: LabRow[]; tasks: Task[]; runs: Run[]; onBack: () => void; onSelect: (key: string) => void;
  onDeviceTerminal?: () => void;
}) {
  const device = lab.kind === "robot" ? resources.find((r) => r.id === lab.robot) : undefined;
  const [adding, setAdding] = useState<"worker" | "reviewer" | null>(null);
  const [protecting, setProtecting] = useState(false);
  const [tab, setTab] = useState<"tasks" | "feed" | "runs">("feed");
  const running = runs.filter((r) => r.status === "running").length;
  const pi = lab.roles.find((r) => r.kind === "pi")!;
  const titleOf = (k: string) => lab.roles.find((r) => r.key === k)?.title ?? (k === "secretary" ? "秘书" : k.split(":").pop() ?? k);
  const reviewers = lab.roles.filter((r) => r.kind === "reviewer");
  const workers = lab.roles.filter((r) => r.kind === "worker");
  const [replacing, setReplacing] = useState<Role | null>(null);
  const [editing, setEditing] = useState<Role | null>(null);
  const rotate = (r: Role) => setReplacing(r);
  const remove = (r: Role) => {
    if (confirm(`把「${r.title}」移出实验室？\n它的对话记录会保留在 data/ 里。`)) api.removeRole(lab.id, r.id);
  };
  const card = (r: Role) => (
    <RoleCard titleOf={titleOf} key={r.id} role={r} catalog={catalog} selected={target === r.key} activity={activity[r.key] ?? null}
              onSelect={() => onSelect(r.key)} onEdit={() => setEditing(r)} onRotate={() => rotate(r)}
              onRemove={r.kind === "pi" ? undefined : () => remove(r)} />
  );

  return (
    <main className="min-h-0 flex-1 overflow-y-auto">
      <div className="mx-auto max-w-[900px] px-8 py-7">
        <button onClick={onBack} className="text-[12px] text-muted hover:text-ink">← 总部</button>
        <header className="mt-1 flex items-end justify-between gap-3">
          <div className="min-w-0">
            <h1 className="flex items-center gap-2 text-[22px] font-semibold tracking-tight">
              {lab.name}
              {lab.kind === "robot" && <span className="rounded-md bg-sunken px-1.5 py-0.5 text-[11px] font-medium tracking-normal text-ink2">机器人</span>}
            </h1>
            <div className="mt-0.5 truncate text-[12px] text-muted">{lab.kind === "robot" ? "开发目录 " : ""}{short(lab.path)}</div>
          </div>
          <button onClick={() => setProtecting(true)} title="设成只读的文件夹（原始数据等），任何程序都改不了、删不掉"
                  className="flex shrink-0 items-center gap-1.5 rounded-full px-3 py-1 text-[12px] text-ink2 ring-1 ring-line hover:bg-sunken">
            <LockIcon className="h-3.5 w-3.5" /> {lab.protected?.length ? `${lab.protected.length} 个受保护的文件夹` : "保护文件夹"}
          </button>
        </header>

        {device && <DevicePanel r={device} all={resources} catalog={catalog} onTerminal={onDeviceTerminal} />}

        {/* org chart: the PI in the middle; reviewers beside it (independent, read-only, dashed line);
            engineers below it (the PI hands them work, solid line). The PI may also do the work itself. */}
        <section className="mt-7">
          <div className="grid grid-cols-[1fr_auto_1fr]">
            <div />
            <div className="flex flex-col items-center">
              {card(pi)}
              <div className="min-h-6 w-px flex-1 bg-line" />{/* down to the engineers, however tall the reviewers get */}
            </div>
            <div className="flex min-w-0 items-start self-start">
              <div className="mt-[49px] w-7 shrink-0 border-t-2 border-dashed border-line" />
              <div className={`flex flex-col gap-2.5 ${reviewers.length > 1 ? "border-l-2 border-dashed border-line pl-3" : ""}`}>
                {reviewers.map(card)}
                <button onClick={() => setAdding("reviewer")} title="复核和 PI 平级：独立核对方案、代码和结论，只读"
                        className={`flex items-center justify-center gap-1.5 rounded-2xl border-2 border-dashed border-line text-muted hover:border-accent/40 hover:text-ink ${
                          reviewers.length ? "h-9 w-[210px] text-[11.5px]" : "h-[98px] w-[210px] flex-col text-[12px]"}`}>
                  <PlusIcon className={reviewers.length ? "h-3.5 w-3.5" : "h-4 w-4"} />加复核
                </button>
              </div>
            </div>
          </div>
          <div className="relative flex flex-wrap justify-center gap-3 pt-3 before:absolute before:left-[105px] before:right-[105px] before:top-0 before:h-px before:bg-line">
            {workers.map(card)}
            <button onClick={() => setAdding("worker")} title="执行岗位由 PI 派活、做完交回验收"
                    className="flex h-[98px] w-[210px] flex-col items-center justify-center gap-1.5 rounded-2xl border-2 border-dashed border-line text-muted hover:border-accent/40 hover:text-ink">
              <PlusIcon /><span className="text-[12px]">加执行</span>
            </button>
          </div>
        </section>

        <section className="mt-9">
          <div className="flex gap-4 border-b border-line text-[13px]">
            {([["feed", "动态"], ["tasks", `任务${tasks.length ? ` · ${tasks.length}` : ""}`],
               ["runs", `后台运行${running ? ` · ${running} 个进行中` : runs.length ? ` · ${runs.length}` : ""}`]] as const).map(([id, label]) => (
              <button key={id} onClick={() => setTab(id)}
                      className={`-mb-px border-b-2 pb-2 ${tab === id ? "border-accent font-medium text-ink" : "border-transparent text-muted hover:text-ink"}`}>
                {label}
              </button>
            ))}
          </div>
          <div className="pt-3">
            {tab === "tasks" ? <TaskList lab={lab.id} tasks={tasks} /> : tab === "runs" ? <RunList lab={lab.id} runs={runs} /> : <Feed rows={rows} />}
          </div>
        </section>
      </div>
      {adding && <AddRoleModal lab={lab} catalog={catalog} initialKind={adding} onClose={() => setAdding(null)} />}
      {protecting && <ProtectModal lab={lab} onClose={() => setProtecting(false)} />}
      {editing && <EditRoleModal lab={lab} role={editing} onClose={() => setEditing(null)} />}
      {replacing && <NewPersonModal sessionKey={replacing.key} who={`${lab.name} · ${replacing.title}`}
                                    n={(replacing.past_sessions?.length ?? 0) + 1} onClose={() => setReplacing(null)} />}
    </main>
  );
}
